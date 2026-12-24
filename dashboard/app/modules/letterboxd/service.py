import logging
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import httpx
from sqlmodel import Session, select

from app.contract import DaySummary, SyncResult
from app.modules.letterboxd import feed
from app.modules.letterboxd.models import Film, SyncState, Tag

log = logging.getLogger(__name__)


def store(session: Session, rows: list[dict], from_csv: bool = False) -> int:
    """Insert or update entries; return how many were new."""
    incoming = {r["guid"] for r in rows}
    added = 0
    for row in rows:
        data = dict(row)
        tags = data.pop("tags", [])
        film = session.exec(select(Film).where(Film.guid == data["guid"])).first()
        if not film:
            # Same film and day under another id: CSV vs RSS, or a review added later
            same = session.exec(
                select(Film).where(
                    Film.day == data["day"],
                    Film.title == data["title"],
                    Film.year == data["year"],
                )
            ).all()
            film = next((f for f in same if f.guid not in incoming), None)
            if film and from_csv:  # RSS stays authoritative; CSV only fills gaps
                data = {k: v for k, v in data.items() if not getattr(film, k)}
                data.pop("guid", None)
        if film:
            film.sqlmodel_update(data)
        else:
            film = Film(**data)
            added += 1
        session.add(film)
        session.flush()
        for t in tags:
            session.merge(Tag(film_id=film.id, tag=t, day=film.day))
    session.commit()
    return added


def run_sync(
    session: Session, username: str, today: date, transport=None
) -> SyncResult:
    if not username:
        result = SyncResult(
            False, "Set DASHBOARD_LETTERBOXD_USERNAME in .env, then restart."
        )
    else:
        try:
            rows = feed.parse_rss(feed.fetch(username, transport))
            added = store(session, rows)
            result = SyncResult(True, f"Synced: {added} new, {len(rows)} in feed.")
        except (httpx.HTTPError, ET.ParseError, ValueError) as e:
            log.warning("Letterboxd sync failed: %s", e)
            session.rollback()
            result = SyncResult(False, f"Sync failed: {e}"[:200])
    session.merge(
        SyncState(day=today.isoformat(), ok=result.ok, message=result.message)
    )
    session.commit()
    return result


def films(session: Session) -> list[Film]:
    return session.exec(select(Film).order_by(Film.day.desc(), Film.id.desc())).all()


def tags_by_film(session: Session) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for t in session.exec(select(Tag)).all():
        out.setdefault(t.film_id, []).append(t.tag)
    return out


def panel(session: Session, day: date) -> dict:
    seen = [f for f in films(session) if f.day <= day.isoformat()]
    week = (day - timedelta(days=6)).isoformat()
    return {
        "week": sum(f.day >= week for f in seen),
        "month": sum(f.day[:7] == day.isoformat()[:7] for f in seen),
        "latest": seen[:3],
        "state": session.get(SyncState, 1),
    }


def summary(session: Session, day: date) -> DaySummary:
    found = session.exec(select(Film).where(Film.day == day.isoformat())).all()
    rated = [f.rating for f in found if f.rating is not None]
    n = len(found)
    return DaySummary(
        headline=f"{n} film{'s' if n != 1 else ''}",
        values={
            "films": float(n),
            "avg_rating": sum(rated) / len(rated) if rated else 0.0,
        },
        notes=[f.title + (f" ({f.rating:g}/5)" if f.rating else "") for f in found[:5]],
    )


def export_rows(session: Session) -> list[dict]:
    tags = tags_by_film(session)
    return [{**f.model_dump(), "tags": tags.get(f.id, [])} for f in films(session)]
