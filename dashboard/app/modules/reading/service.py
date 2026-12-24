"""Reading logic: everything that touches the database lives here."""

from datetime import date
from urllib.parse import urlparse

from sqlmodel import Session, col, delete, func, select

from app.contract import DaySummary
from app.modules.reading.models import (
    ReadingItem,
    ReadingItemFormat,
    ReadingItemTag,
    ReadingSession,
    ReadingTag,
)

STATUSES = ("want", "reading", "done")

# Page equivalence for things that aren't counted in pages (mostly articles).
# Stored per session at log time, so changing these only affects new entries.
WORDS_PER_PAGE = 300
MINUTES_PER_PAGE = 2.0


# ---------- small helpers ----------


def pages_equivalent(
    pages: int | None, words: int | None, minutes: int | None
) -> float:
    """Pages win, then words, then minutes."""
    if pages:
        return float(pages)
    if words:
        return round(words / WORDS_PER_PAGE, 1)
    if minutes:
        return round(minutes / MINUTES_PER_PAGE, 1)
    return 0.0


def to_int(value: str | None) -> int | None:
    """Parse a form field to a positive int; blank or invalid gives None."""
    try:
        n = int((value or "").strip())
    except ValueError:
        return None
    return n if n > 0 else None


def clean_url(value: str | None) -> str | None:
    """Only http(s) links are kept (we render this as an href)."""
    value = (value or "").strip()
    if not value:
        return None
    return value if urlparse(value).scheme in ("http", "https") else None


def clean_tag(name: str) -> str:
    """'  #Sci-Fi ' -> 'sci-fi' (single tag, commas are not special here)."""
    return " ".join(name.replace("#", " ").split()).lower()[:40]


def normalize_tags(raw: str) -> list[str]:
    """'Sci-Fi, #history,  sci-fi' -> ['sci-fi', 'history']"""
    out: list[str] = []
    for part in raw.split(","):
        tag = clean_tag(part)
        if tag and tag not in out:
            out.append(tag)
    return out


# ---------- audiobooks ----------


def to_minutes(hours: str | None, minutes: str | None) -> int | None:
    """Form fields 'hours' and 'minutes' -> total minutes (None when both are blank)."""

    def num(v: str | None) -> int:
        try:
            return max(0, int((v or "").strip()))
        except ValueError:
            return 0

    total = num(hours) * 60 + num(minutes)
    return total or None


def fmt_duration(minutes: float | None) -> str:
    """135 -> '2h 15m', 45 -> '45m'."""
    m = round(minutes or 0)
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def get_formats(session: Session, item_ids: list[int]) -> dict[int, ReadingItemFormat]:
    if not item_ids:
        return {}
    rows = session.exec(
        select(ReadingItemFormat).where(col(ReadingItemFormat.item_id).in_(item_ids))
    ).all()
    return {r.item_id: r for r in rows}


def set_format(
    session: Session, item_id: int, *, audio: bool, total_minutes: int | None
) -> None:
    row = session.get(ReadingItemFormat, item_id)
    if not audio:
        if row:
            session.delete(row)
            session.commit()
        return
    row = row or ReadingItemFormat(item_id=item_id)
    row.audio, row.total_minutes = True, total_minutes
    session.add(row)
    session.commit()


# ---------- tags ----------


def set_tags(session: Session, item_id: int, names: list[str]) -> None:
    session.exec(delete(ReadingItemTag).where(col(ReadingItemTag.item_id) == item_id))
    for name in names:
        tag = session.exec(select(ReadingTag).where(ReadingTag.name == name)).first()
        if tag is None:
            tag = ReadingTag(name=name)
            session.add(tag)
            session.flush()
        session.add(ReadingItemTag(item_id=item_id, tag_id=tag.id))
    session.commit()


def tags_for(session: Session, item_ids: list[int]) -> dict[int, list[str]]:
    if not item_ids:
        return {}
    rows = session.exec(
        select(ReadingItemTag.item_id, ReadingTag.name)
        .join(ReadingTag, ReadingTag.id == ReadingItemTag.tag_id)
        .where(col(ReadingItemTag.item_id).in_(item_ids))
        .order_by(ReadingTag.name)
    ).all()
    out: dict[int, list[str]] = {i: [] for i in item_ids}
    for item_id, name in rows:
        out[item_id].append(name)
    return out


def tag_counts(session: Session, kind: str) -> list[tuple[str, int]]:
    rows = session.exec(
        select(ReadingTag.name, func.count())
        .join(ReadingItemTag, ReadingItemTag.tag_id == ReadingTag.id)
        .join(ReadingItem, ReadingItem.id == ReadingItemTag.item_id)
        .where(ReadingItem.kind == kind)
        .group_by(ReadingTag.name)
        .order_by(ReadingTag.name)
    ).all()
    return [(n, c) for n, c in rows]


# ---------- items ----------


def add_item(
    session: Session,
    *,
    kind: str,
    title: str,
    day: date,
    author: str | None = None,
    url: str | None = None,
    total_pages: int | None = None,
    status: str = "want",
    tags: list[str] | None = None,
) -> ReadingItem:
    item = ReadingItem(
        kind=kind, title=title, author=author, url=url,
        total_pages=total_pages, status=status,
    )  # fmt: skip
    if status in ("reading", "done"):
        item.started_day = day.isoformat()
    if status == "done":
        item.finished_day = day.isoformat()
    session.add(item)
    session.commit()
    session.refresh(item)
    set_tags(session, item.id, tags or [])
    return item


def set_status(session: Session, item: ReadingItem, status: str, day: date) -> None:
    d = day.isoformat()
    item.status = status
    if status == "want":
        item.started_day = item.finished_day = None
    elif status == "reading":
        item.started_day = item.started_day or d
        item.finished_day = None
    else:  # done
        item.started_day = item.started_day or d
        item.finished_day = d
    session.add(item)
    session.commit()


def delete_item(session: Session, item: ReadingItem) -> None:
    session.exec(delete(ReadingSession).where(col(ReadingSession.item_id) == item.id))
    session.exec(delete(ReadingItemTag).where(col(ReadingItemTag.item_id) == item.id))
    session.delete(item)
    session.commit()


def list_items(
    session: Session, *, kind: str, status: str | None = None, tag: str | None = None
) -> list[ReadingItem]:
    q = select(ReadingItem).where(ReadingItem.kind == kind)
    if status:
        q = q.where(ReadingItem.status == status)
    if tag:
        q = (
            q.join(ReadingItemTag, ReadingItemTag.item_id == ReadingItem.id)
            .join(ReadingTag, ReadingTag.id == ReadingItemTag.tag_id)
            .where(ReadingTag.name == tag)
        )
    if status == "want":
        q = q.order_by(col(ReadingItem.id))  # reading list: oldest first
    else:
        q = q.order_by(col(ReadingItem.finished_day).desc(), col(ReadingItem.id).desc())
    return list(session.exec(q).all())


def view_counts(session: Session) -> dict[str, int]:
    """Counts for the tabs: want / reading / done (books) and articles."""
    rows = session.exec(
        select(ReadingItem.kind, ReadingItem.status, func.count()).group_by(
            ReadingItem.kind, ReadingItem.status
        )
    ).all()
    counts = {"want": 0, "reading": 0, "done": 0, "articles": 0}
    for kind, status, n in rows:
        if kind == "article":
            counts["articles"] += n
        else:
            counts[status] += n
    return counts


def item_stats(session: Session, item_ids: list[int]) -> dict[int, dict]:
    """{item_id: {"pages": page-equivalents, "minutes": minutes logged, "sessions": n, "last": day}}"""
    if not item_ids:
        return {}
    rows = session.exec(
        select(
            ReadingSession.item_id,
            func.sum(ReadingSession.pages_equiv),
            func.count(),
            func.max(ReadingSession.day),
            func.sum(ReadingSession.minutes),
        )
        .where(col(ReadingSession.item_id).in_(item_ids))
        .group_by(ReadingSession.item_id)
    ).all()
    return {
        i: {"pages": p or 0.0, "sessions": n, "last": last, "minutes": m or 0}
        for i, p, n, last, m in rows
    }


# ---------- sessions ----------


def log_session(
    session: Session,
    item: ReadingItem,
    *,
    day: date,
    pages: int | None = None,
    words: int | None = None,
    minutes: int | None = None,
    note: str | None = None,
) -> ReadingSession:
    if not (pages or words or minutes):
        raise ValueError("Enter pages, words or minutes.")
    entry = ReadingSession(
        item_id=item.id, day=day.isoformat(), pages=pages, words=words,
        minutes=minutes, pages_equiv=pages_equivalent(pages, words, minutes),
        note=(note or "").strip() or None,
    )  # fmt: skip
    session.add(entry)
    if item.kind == "article":
        set_status(session, item, "done", day)
    elif item.status == "want":
        set_status(session, item, "reading", day)
    session.commit()
    session.refresh(entry)
    return entry


def sessions_for(session: Session, item_id: int) -> list[ReadingSession]:
    return list(
        session.exec(
            select(ReadingSession)
            .where(ReadingSession.item_id == item_id)
            .order_by(col(ReadingSession.day).desc(), col(ReadingSession.id).desc())
        ).all()
    )


# ---------- module contract hooks ----------


def summary(session: Session, day: date) -> DaySummary:
    d = day.isoformat()
    rows = session.exec(
        select(ReadingSession, ReadingItem)
        .join(ReadingItem, ReadingItem.id == ReadingSession.item_id)
        .where(ReadingSession.day == d)
        .order_by(col(ReadingSession.created_at))
    ).all()
    formats = get_formats(session, list({i.id for _, i in rows}))

    def is_audio(item: ReadingItem) -> bool:
        return item.id in formats and formats[item.id].audio

    pages = sum(s.pages_equiv for s, _ in rows)
    minutes = sum(s.minutes or 0 for s, _ in rows)
    audio_minutes = sum(s.minutes or 0 for s, i in rows if is_audio(i))
    articles = len({i.id for _, i in rows if i.kind == "article"})
    finished = session.exec(
        select(func.count())
        .select_from(ReadingItem)
        .where(
            ReadingItem.kind == "book",
            ReadingItem.status == "done",
            ReadingItem.finished_day == d,
        )
    ).one()

    parts = []
    if pages:
        text = f"{pages:g} pages"
        if audio_minutes:
            text += f" (incl. {fmt_duration(audio_minutes)} listened)"
        parts.append(text)
    if articles:
        parts.append(f"{articles} article{'s' if articles != 1 else ''}")
    if finished:
        parts.append(f"{finished} finished")

    notes = []
    for s, i in rows[-5:]:
        if is_audio(i):
            label = fmt_duration(s.minutes or 0)
        else:
            label = f"{s.pages_equiv:g} pp" + (" equiv." if i.kind == "article" else "")
        notes.append(f"{i.title}: {label}")

    return DaySummary(
        headline=", ".join(parts) or "Nothing logged",
        values={
            "pages": float(pages),
            "minutes": float(minutes),
            "audio_minutes": float(audio_minutes),
            "sessions": float(len(rows)),
            "articles": float(articles),
            "books_finished": float(finished),
        },
        notes=notes,
    )


def export_rows(session: Session) -> list[dict]:
    rows = session.exec(
        select(ReadingSession, ReadingItem)
        .join(ReadingItem, ReadingItem.id == ReadingSession.item_id)
        .order_by(ReadingSession.day, col(ReadingSession.id))
    ).all()
    tags = tags_for(session, list({i.id for _, i in rows}))
    return [
        {
            "day": s.day, "kind": i.kind, "title": i.title, "author": i.author,
            "url": i.url, "status": i.status, "pages": s.pages, "words": s.words,
            "minutes": s.minutes, "pages_equiv": s.pages_equiv, "note": s.note,
            "tags": ";".join(tags.get(i.id, [])),
        }
        for s, i in rows
    ]  # fmt: skip
