"""Apply a Hardcover library to the local reading tables.

Rules (Hardcover is the source of truth for books it knows about):
- Hardcover status -> local status. Paused -> reading + tag "paused";
  Did Not Finish -> read + tag "dnf"; Ignored -> skipped.
- Hardcover lists -> tags (added, never removed; manual tags are kept).
- A book already on your list with the same title is linked, not duplicated.
- Sessions come from Hardcover's reading journal ("progress_updated" entries):
  each has the pages read (pages_delta) and when it happened (action_at, UTC),
  so per-day numbers are exact, including history from before the first sync.
  Entries are remembered by id, so syncing again never duplicates anything.
  Audiobook progress (seconds) becomes minutes.
- Marking a book "Read" without logging progress counts as a finished book but
  adds no pages. Don't also hand-log sessions for books you track in Hardcover.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from sqlmodel import Session, col, delete, select

from app.contract import SyncResult
from app.modules.reading import hardcover as hc
from app.modules.reading import service as svc
from app.modules.reading.models import (
    ReadingHcJournal,
    ReadingHcLink,
    ReadingHcPush,
    ReadingItem,
    ReadingSession,
    ReadingSyncState,
)
from app.timeutil import today_local

# Hardcover status id -> (local status, extra tag)
STATUS_MAP = {
    1: ("want", None),
    2: ("reading", None),
    3: ("done", None),
    4: ("reading", "paused"),
    5: ("done", "dnf"),
}  # 6 = Ignored: skipped
MANAGED_TAGS = {"paused", "dnf"}  # tags the sync owns and may remove


@dataclass
class Stats:
    created: int = 0
    linked: int = 0
    updated: int = 0
    skipped: int = 0
    sessions: int = 0
    pages: float = 0.0


def _norm(title: str) -> str:
    return " ".join(title.lower().split())


def _apply_status(
    item: ReadingItem,
    status: str,
    started: str | None,
    finished: str | None,
    today: date,
):
    t = today.isoformat()
    if status == "want":
        item.started_day = item.finished_day = None
    elif status == "reading":
        item.started_day = started or item.started_day or t
        item.finished_day = None
    else:
        item.finished_day = finished or item.finished_day or t
        item.started_day = started or item.started_day or item.finished_day
    item.status = status


def _sync_tags(
    session: Session, item: ReadingItem, names: list[str], extra: str | None
) -> None:
    current = svc.tags_for(session, [item.id])[item.id]
    new = [
        t for t in (svc.clean_tag(n) for n in names + ([extra] if extra else [])) if t
    ]
    wanted = [t for t in current if t not in MANAGED_TAGS or t == extra]
    wanted += [t for t in dict.fromkeys(new) if t not in wanted]
    if sorted(wanted) != sorted(current):
        svc.set_tags(session, item.id, wanted)


def apply_library(
    session: Session, library: list[dict], lists: dict[int, list[str]], today: date
) -> Stats:
    stats = Stats()
    links = {
        link.hc_user_book_id: link for link in session.exec(select(ReadingHcLink)).all()
    }
    linked_ids = {link.item_id for link in links.values()}
    free: dict[str, ReadingItem] = {}
    for it in session.exec(select(ReadingItem).where(ReadingItem.kind == "book")).all():
        if it.id not in linked_ids:
            free.setdefault(_norm(it.title), it)

    for ub in library:
        status_id = ub.get("status_id")
        book = ub.get("book") or {}
        title = (book.get("title") or "").strip()
        if status_id not in STATUS_MAP or not title:
            stats.skipped += 1
            continue
        status, extra_tag = STATUS_MAP[status_id]
        edition = ub.get("edition") or {}
        total = edition.get("pages") or book.get("pages") or None
        authors = [
            c["author"]["name"]
            for c in (book.get("contributions") or [])
            if c.get("author") and c["author"].get("name")
        ]
        author = ", ".join(dict.fromkeys(authors)) or None

        reads = ub.get("user_book_reads") or []
        active = next((r for r in reads if not r.get("finished_at")), None)
        done_read = next((r for r in reads if r.get("finished_at")), None)
        read_edition = (active or done_read or {}).get("edition") or {}
        audio_seconds = edition.get("audio_seconds") or read_edition.get(
            "audio_seconds"
        )
        is_audio = bool(audio_seconds) and not (
            edition.get("pages") or read_edition.get("pages")
        )
        started = hc.parse_day((active or done_read or {}).get("started_at"))
        finished = (
            hc.parse_day((done_read or {}).get("finished_at"))
            if status in ("done",)
            else None
        )

        link = links.get(ub["id"])
        item = session.get(ReadingItem, link.item_id) if link else None
        if item is None:
            if link:  # item was deleted locally; drop the stale link
                session.delete(link)
                session.commit()
            item = free.pop(_norm(title), None)
            if item:
                stats.linked += 1
            else:
                item = svc.add_item(
                    session, kind="book", title=title, day=today, author=author,
                    total_pages=total, status=status,
                )  # fmt: skip
                stats.created += 1
            link = ReadingHcLink(
                item_id=item.id, hc_user_book_id=ub["id"], hc_book_id=book.get("id")
            )
        else:
            stats.updated += 1

        # status, dates and basic details
        _apply_status(item, status, started, finished, today)
        if is_audio:
            svc.set_format(
                session, item.id, audio=True, total_minutes=int(audio_seconds) // 60
            )
            item.total_pages = None
        elif total:
            item.total_pages = int(total)
        if author and not item.author:
            item.author = author
        session.add(item)
        session.commit()

        link.status_id = status_id
        link.hc_book_id = book.get("id")
        link.synced_at = datetime.now(UTC)
        session.add(link)
        session.commit()

        _sync_tags(session, item, lists.get(book.get("id"), []), extra_tag)

    return stats


LEGACY_NOTE = (
    "Hardcover sync"  # sessions made by the old "pages since last sync" approach
)
JOURNAL_NOTE = "Hardcover"


def _meta(entry: dict) -> dict:
    meta = entry.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    return meta if isinstance(meta, dict) else {}


def _local_day(action_at: str, timezone_name: str) -> date | None:
    try:
        moment = datetime.fromisoformat(action_at)
    except (ValueError, AttributeError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    zone = ZoneInfo(timezone_name) if timezone_name else None
    return moment.astimezone(zone).date()  # zone=None -> this machine's local time


def _amounts(meta: dict) -> tuple[int | None, int | None]:
    """(pages, minutes) read in one progress entry; only increases count."""
    delta = meta.get("pages_delta")
    if delta is None and meta.get("progress_pages") is not None:
        delta = meta["progress_pages"] - (meta.get("progress_pages_was") or 0)
    if delta and delta > 0:
        return int(delta), None
    seconds = meta.get("seconds_delta") or 0
    if seconds > 0:
        return None, max(1, round(seconds / 60))
    return None, None


def known_journal_ids(session: Session) -> set[int]:
    return set(session.exec(select(ReadingHcJournal.journal_id)).all())


def remove_legacy_sessions(session: Session) -> None:
    session.exec(delete(ReadingSession).where(col(ReadingSession.note) == LEGACY_NOTE))
    session.commit()


def apply_journal(
    session: Session, entries: list[dict], timezone_name: str, stats: Stats
) -> None:
    """Turn new progress entries into dated reading sessions."""
    known = known_journal_ids(session)
    items = {
        link.hc_book_id: link.item_id
        for link in session.exec(select(ReadingHcLink)).all()
        if link.hc_book_id is not None
    }
    # oldest first, so sessions are created in the order the reading happened
    for entry in sorted(entries, key=lambda e: int(e["id"])):
        jid = int(entry["id"])
        if jid in known:
            continue
        known.add(jid)
        book_id = entry.get("book_id")
        session_id = None
        item = session.get(ReadingItem, items[book_id]) if book_id in items else None
        meta = _meta(entry)
        pages, minutes = _amounts(meta)
        day = _local_day(entry.get("action_at") or "", timezone_name)
        pushed = _match_push(session, item, meta) if item is not None else None
        if (
            pushed is not None
        ):  # we sent this ourselves; the local session already exists
            session_id = pushed.session_id
        elif item is not None and day is not None and (pages or minutes):
            made = svc.log_session(
                session, item, day=day, pages=pages, minutes=minutes, note=JOURNAL_NOTE
            )
            session_id = made.id
            stats.sessions += 1
            stats.pages += made.pages_equiv
        session.add(
            ReadingHcJournal(journal_id=jid, session_id=session_id, book_id=book_id)
        )
        session.commit()


def _match_push(
    session: Session, item: ReadingItem, meta: dict
) -> ReadingHcPush | None:
    """Is this journal entry the one Hardcover wrote for a session we pushed?"""
    pushes = session.exec(
        select(ReadingHcPush)
        .where(ReadingHcPush.item_id == item.id, ReadingHcPush.status == "sent")
        .order_by(col(ReadingHcPush.session_id))
    ).all()
    for push in pushes:
        if push.read_id is not None and meta.get("user_book_read_id") not in (
            None,
            push.read_id,
        ):
            continue
        if (push.pages and push.pages == meta.get("pages_delta")) or (
            push.seconds and push.seconds == meta.get("seconds_delta")
        ):
            push.status = "matched"
            session.add(push)
            return push
    return None


@dataclass
class PushResult:
    sent: int = 0
    skipped: int = 0
    failed: int = 0
    message: str = ""


def queue_push(session: Session, item: ReadingItem, entry: ReadingSession) -> None:
    """Remember that a hand-logged session should be sent to Hardcover.

    Only books linked to Hardcover, and only amounts Hardcover can store: pages for
    normal books, minutes (sent as seconds) for audiobooks."""
    link = session.exec(
        select(ReadingHcLink).where(ReadingHcLink.item_id == item.id)
    ).first()
    if item.kind != "book" or link is None or entry.note == JOURNAL_NOTE:
        return
    fmt = svc.get_formats(session, [item.id]).get(item.id)
    if fmt and fmt.audio:
        pages, seconds = None, (entry.minutes or 0) * 60 or None
    else:
        pages, seconds = entry.pages or None, None
    if pages or seconds:
        session.add(
            ReadingHcPush(
                session_id=entry.id, item_id=item.id, pages=pages, seconds=seconds
            )
        )
        session.commit()


def _action_at(day_iso: str, timezone_name: str, today: date) -> str:
    zone = (
        ZoneInfo(timezone_name) if timezone_name else datetime.now().astimezone().tzinfo
    )
    if day_iso == today.isoformat():
        return datetime.now(zone).isoformat()
    return datetime.combine(
        date.fromisoformat(day_iso), time(12, 0), tzinfo=zone
    ).isoformat()


def flush_pushes(
    session: Session, settings, *, client=None, today: date | None = None
) -> PushResult:
    """Send pending/failed sessions to Hardcover (oldest first). Stops at the first failure."""
    todo = session.exec(
        select(ReadingHcPush)
        .where(col(ReadingHcPush.status).in_(["pending", "failed"]))
        .order_by(col(ReadingHcPush.session_id))
    ).all()
    result = PushResult()
    if not todo:
        return result
    owns_client = client is None
    if client is None:
        if not settings.hardcover_token.strip():
            result.message = (
                "Saved locally; it will go to Hardcover once a token is set."
            )
            return result
        client = hc.build_client(settings)
    today = today or today_local(settings.timezone)
    try:
        for push in todo:
            entry = session.get(ReadingSession, push.session_id)
            link = session.exec(
                select(ReadingHcLink).where(ReadingHcLink.item_id == push.item_id)
            ).first()
            if entry is None or link is None:
                session.delete(push)
                session.commit()
                continue
            try:
                read_id, added = hc.push_progress(
                    client, link.hc_user_book_id, pages=push.pages, seconds=push.seconds,
                    action_at=_action_at(entry.day, settings.timezone, today),
                )  # fmt: skip
            except hc.HardcoverSkip as e:
                push.status, push.error = "skipped", str(e)
                result.skipped += 1
                result.message = f"Not sent to Hardcover: {e}."
            except hc.HardcoverScopeError:
                push.status, push.error = (
                    "failed",
                    "token needs the write:library scope",
                )
                result.failed += 1
                result.message = "Saved locally; not sent to Hardcover (the token needs the write:library scope)."
                session.add(push)
                session.commit()
                break
            except hc.HardcoverError as e:
                push.status, push.error = "failed", str(e)
                result.failed += 1
                result.message = f"Saved locally; Hardcover push failed: {e}"
                session.add(push)
                session.commit()
                break
            else:
                push.status, push.read_id, push.error = "sent", read_id, None
                if push.seconds is not None:
                    push.seconds = added
                else:
                    push.pages = added
                result.sent += 1
                result.message = "Sent to Hardcover."
            session.add(push)
            session.commit()
    finally:
        if owns_client:
            client.close()
    return result


def get_state(session: Session) -> ReadingSyncState | None:
    return session.get(ReadingSyncState, 1)


def _record(session: Session, result: SyncResult) -> SyncResult:
    state = session.get(ReadingSyncState, 1) or ReadingSyncState(id=1)
    state.attempted_at = datetime.now(UTC)
    state.ok = result.ok
    state.message = result.message[:500]
    session.add(state)
    session.commit()
    return result


def run_sync(
    session: Session, settings, *, client=None, today: date | None = None
) -> SyncResult:
    """Fetch from Hardcover and apply. Never raises for expected failures."""
    owns_client = client is None
    if client is None:
        if not settings.hardcover_token.strip():
            return _record(
                session,
                SyncResult(
                    False,
                    "No Hardcover token. Add DASHBOARD_HARDCOVER_TOKEN to .env and restart.",
                ),
            )
        client = hc.build_client(settings)
    today = today or today_local(settings.timezone)
    try:
        user_id = hc.fetch_user_id(client)
        library = hc.fetch_library(client, user_id)
        note = ""
        try:
            lists = hc.fetch_list_memberships(client, user_id)
        except hc.HardcoverScopeError:
            lists, note = {}, " Lists skipped: the token needs the read:lists scope."
        stats = apply_library(session, library, lists, today)
        remove_legacy_sessions(session)
        pushed = flush_pushes(session, settings, client=client, today=today)
        if pushed.failed:
            note += " " + pushed.message
        try:
            entries = hc.fetch_progress_journal(
                client, user_id, known_journal_ids(session)
            )
            apply_journal(session, entries, settings.timezone, stats)
        except hc.HardcoverScopeError:
            note += " Progress skipped: the token needs the read:journal scope."
    except hc.HardcoverError as e:
        return _record(session, SyncResult(False, f"Hardcover sync failed: {e}"))
    finally:
        if owns_client:
            client.close()
    msg = (
        f"Synced {len(library) - stats.skipped} books "
        f"({stats.created} new, {stats.linked} linked, {stats.updated} updated); "
        f"{stats.sessions} new session{'s' if stats.sessions != 1 else ''} "
        f"({stats.pages:g} page-equivalents)."
        + (f" Sent {pushed.sent} to Hardcover." if pushed.sent else "")
        + note
    )
    return _record(session, SyncResult(True, msg))
