import json
import re
from datetime import date

import httpx
import pytest
from sqlmodel import select

from app.config import Settings
from app.modules.reading import hardcover as hc
from app.modules.reading import hc_sync
from app.modules.reading import service as svc
from app.modules.reading.models import ReadingHcLink, ReadingItem, ReadingSession

TODAY = date(2026, 1, 10)


def ub(
    id_, status, title="Dune", progress=None, finished=None, book_id=None, pages=400
):
    reads = []
    if status in (2, 4):
        reads = [
            {
                "id": id_,
                "started_at": "2026-01-02",
                "finished_at": None,
                "progress_pages": progress,
            }
        ]
    elif status in (3, 5):
        reads = [
            {
                "id": id_,
                "started_at": "2026-01-02",
                "finished_at": finished,
                "progress_pages": None,
            }
        ]
    return {
        "id": id_, "status_id": status,
        "book": {"id": book_id or id_ + 100, "title": title, "pages": pages,
                 "contributions": [{"author": {"name": "Frank Herbert"}}]},
        "edition": None, "user_book_reads": reads,
    }  # fmt: skip


class Fake:
    """Stands in for api.hardcover.app."""

    def __init__(self):
        self.library, self.lists, self.status, self.error = [], {}, 200, None
        self.journal = []  # progress_updated entries
        self.push_book = None  # what the push query returns (a user_books row)
        self.mutations = []
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        q = json.loads(request.content)["query"]
        self.requests.append(q)
        if self.status != 200:
            return httpx.Response(self.status, json=self.error or {})
        if "mutation" in q:
            self.mutations.append(q)
            if "update_user_book_read(" in q:
                field = (
                    "progress_seconds" if "progress_seconds:" in q else "progress_pages"
                )
                new = int(re.search(field + r": (\d+)", q).group(1))
                self.push_book["user_book_reads"][0][field] = new
                return httpx.Response(
                    200, json={"data": {"update_user_book_read": {"error": None}}}
                )
            if "update_user_book(" in q:
                self.push_book["status_id"] = 2
                self.push_book["user_book_reads"] = [
                    {
                        "id": 77,
                        "progress_pages": None,
                        "progress_seconds": None,
                        "edition": None,
                    }
                ]
                return httpx.Response(
                    200, json={"data": {"update_user_book": {"error": None}}}
                )
        if "user_books(where: {id:" in q:
            return httpx.Response(200, json={"data": {"user_books": [self.push_book]}})
        if "reading_journals(" in q:
            off = int(re.search(r"offset: (\d+)", q).group(1))
            rows = sorted(self.journal, key=lambda e: -e["id"])
            return httpx.Response(
                200, json={"data": {"reading_journals": rows[off : off + 100]}}
            )
        if "me {" in q:
            return httpx.Response(
                200, json={"data": {"me": [{"id": 7, "username": "lev"}]}}
            )
        if "user_books(" in q:
            off = int(re.search(r"offset: (\d+)", q).group(1))
            return httpx.Response(
                200, json={"data": {"user_books": self.library[off : off + 200]}}
            )
        if "list_books(" in q:
            lid = int(re.search(r"list_id: \{_eq: (\d+)", q).group(1))
            return httpx.Response(
                200,
                json={
                    "data": {"list_books": [{"book_id": b} for b in self.lists[lid][1]]}
                },
            )
        if "lists(" in q:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "lists": [
                            {"id": k, "name": v[0]} for k, v in self.lists.items()
                        ]
                    }
                },
            )
        return httpx.Response(400, json={"errors": [{"message": "unexpected"}]})

    def client(self):
        return hc.HardcoverClient(
            "tok", transport=httpx.MockTransport(self.handler), sleep=lambda s: None
        )


@pytest.fixture
def fake():
    return Fake()


SETTINGS = Settings(db_path=":memory:", hardcover_token="tok", timezone="UTC")


def jr(id_, book_id, pages=None, at="2026-01-09T15:00:00+00:00", **meta):
    m = {"pages_delta": pages} if pages is not None else {}
    m.update(meta)
    return {
        "id": id_,
        "event": "progress_updated",
        "action_at": at,
        "book_id": book_id,
        "metadata": m,
    }


def sync(db, fake, today=TODAY):
    return hc_sync.run_sync(db, SETTINGS, client=fake.client(), today=today)


def test_first_sync_creates_books_tags_and_no_sessions(db, fake):
    fake.library = [
        ub(1, 2, "Dune", progress=150),
        ub(2, 1, "Emma"),
        ub(3, 3, "Ulysses", finished="2026-01-05"),
        ub(4, 4, "Paused Book", progress=10),
        ub(5, 5, "Quit Book"),
        ub(6, 6, "Ignored Book"),
    ]
    fake.lists = {10: ("Sci-Fi", [101]), 11: ("Classics", [101, 103])}
    r = sync(db, fake)
    assert r.ok and "5 books" in r.message
    items = {i.title: i for i in db.exec(select(ReadingItem)).all()}
    assert "Ignored Book" not in items
    assert items["Dune"].status == "reading" and items["Dune"].total_pages == 400
    assert (
        items["Dune"].author == "Frank Herbert"
        and items["Dune"].started_day == "2026-01-02"
    )
    assert items["Emma"].status == "want"
    assert (
        items["Ulysses"].status == "done"
        and items["Ulysses"].finished_day == "2026-01-05"
    )
    assert (
        items["Paused Book"].status == "reading" and items["Quit Book"].status == "done"
    )
    tags = svc.tags_for(db, [i.id for i in items.values()])
    assert tags[items["Dune"].id] == ["classics", "sci-fi"]
    assert tags[items["Paused Book"].id] == ["paused"] and tags[
        items["Quit Book"].id
    ] == ["dnf"]
    assert db.exec(select(ReadingSession)).all() == []  # first sight = baseline only


def test_journal_entries_become_sessions_on_local_day(db, fake):
    fake.library = [ub(1, 2, progress=30)]
    # 04:03 UTC on the 21st is still the 20th in New York
    fake.journal = [
        jr(11, 101, 10, at="2026-12-21T04:03:08.972133+00:00"),
        jr(12, 101, 20, at="2026-12-19T15:00:00+00:00"),
    ]
    settings = Settings(
        db_path=":memory:", hardcover_token="tok", timezone="America/New_York"
    )
    r = hc_sync.run_sync(db, settings, client=fake.client(), today=TODAY)
    assert r.ok and "2 new sessions (30 page-equivalents)" in r.message
    days = {s.day: s.pages for s in db.exec(select(ReadingSession)).all()}
    assert days == {"2026-12-20": 10, "2026-12-19": 20}
    assert svc.summary(db, date(2026, 12, 20)).values["pages"] == 10.0


def test_resync_does_not_duplicate_and_pages_only_until_known(db, fake):
    fake.library = [ub(1, 2, progress=30)]
    fake.journal = [jr(i, 101, 1) for i in range(1, 251)]  # 250 entries = 3 pages
    sync(db, fake)
    assert len(db.exec(select(ReadingSession)).all()) == 250
    fake.requests.clear()
    fake.journal.append(jr(251, 101, 5))
    sync(db, fake)
    assert len(db.exec(select(ReadingSession)).all()) == 251
    # page 1 holds the new entry; page 2 is entirely known, so paging stops there
    assert sum("reading_journals(" in q for q in fake.requests) == 2
    fake.requests.clear()
    sync(db, fake)
    assert sum("reading_journals(" in q for q in fake.requests) == 1
    sync(db, fake)
    assert len(db.exec(select(ReadingSession)).all()) == 251


def test_journal_skips_unknown_books_and_non_increases_and_handles_audio(db, fake):
    fake.library = [ub(1, 2, progress=5)]
    fake.journal = [
        jr(1, 999, 10),  # book not in the library
        jr(2, 101, -4),  # correction downwards
        jr(3, 101, 0),
        jr(4, 101, seconds_delta=1800),  # audiobook: 30 minutes
        jr(
            5, 101, progress_pages=15, progress_pages_was=5
        ),  # no pages_delta: derive it
    ]
    sync(db, fake)
    got = {(s.pages, s.minutes) for s in db.exec(select(ReadingSession)).all()}
    assert got == {(10, None), (None, 30)}
    sync(db, fake)  # skipped entries are remembered too
    assert len(db.exec(select(ReadingSession)).all()) == 2


def test_legacy_delta_sessions_are_replaced(db, fake):
    fake.library = [ub(1, 2, progress=30)]
    sync(db, fake)
    item = db.get(ReadingItem, 1)
    svc.log_session(
        db, item, day=TODAY, pages=30, note="Hardcover sync"
    )  # old behaviour
    svc.log_session(db, item, day=TODAY, pages=7, note="mine")  # hand-logged: kept
    fake.journal = [jr(1, 101, 30)]
    sync(db, fake)
    notes = sorted(s.note for s in db.exec(select(ReadingSession)).all())
    assert notes == ["Hardcover", "mine"]


def test_finishing_sets_status_and_finish_day(db, fake):
    fake.library = [ub(1, 2, progress=100)]
    sync(db, fake)
    fake.library = [ub(1, 3, finished="2026-01-08")]
    sync(db, fake)
    item = db.get(ReadingItem, 1)
    assert item.status == "done" and item.finished_day == "2026-01-08"
    assert svc.summary(db, date(2026, 1, 8)).values["books_finished"] == 1.0


def test_paused_tag_clears_when_reading_again(db, fake):
    fake.library = [ub(1, 4, progress=12)]
    sync(db, fake)
    assert svc.tags_for(db, [1])[1] == ["paused"]
    fake.library = [ub(1, 2, progress=12)]
    sync(db, fake)
    assert svc.tags_for(db, [1])[1] == []


def test_missing_journal_scope_still_syncs_books(db, fake):
    fake.library = [ub(1, 2, progress=3)]
    real = fake.handler

    def handler(request):
        if "reading_journals(" in json.loads(request.content)["query"]:
            return httpx.Response(
                403, json={"error": "insufficient_scope", "scope": "read:journal"}
            )
        return real(request)

    client = hc.HardcoverClient(
        "tok", transport=httpx.MockTransport(handler), sleep=lambda s: None
    )
    r = hc_sync.run_sync(db, SETTINGS, client=client, today=TODAY)
    assert (
        r.ok
        and "read:journal" in r.message
        and len(db.exec(select(ReadingItem)).all()) == 1
    )


def test_existing_manual_book_is_linked_not_duplicated_and_manual_tags_kept(db, fake):
    svc.add_item(
        db, kind="book", title="  dune ", day=TODAY, status="want", tags=["mine"]
    )
    fake.library = [ub(1, 2, "Dune", progress=5)]
    fake.lists = {10: ("Sci-Fi", [101])}
    r = sync(db, fake)
    assert "1 linked" in r.message
    assert len(db.exec(select(ReadingItem)).all()) == 1
    assert db.get(ReadingItem, 1).status == "reading"
    assert svc.tags_for(db, [1])[1] == ["mine", "sci-fi"]
    assert len(db.exec(select(ReadingHcLink)).all()) == 1


def test_errors_are_friendly_and_recorded(db, fake):
    fake.status = 401
    r = sync(db, fake)
    assert not r.ok and "token" in r.message
    assert hc_sync.get_state(db).ok is False
    fake.status, fake.error = 429, {}
    assert "rate limit" in sync(db, fake).message


def test_missing_scope_for_lists_still_syncs_books(db, fake):
    fake.library = [ub(1, 1, "Emma")]
    real = fake.handler

    def handler(request):
        if "lists(" in json.loads(request.content)["query"]:
            return httpx.Response(
                403, json={"error": "insufficient_scope", "scope": "read:lists"}
            )
        return real(request)

    client = hc.HardcoverClient(
        "tok", transport=httpx.MockTransport(handler), sleep=lambda s: None
    )
    r = hc_sync.run_sync(db, SETTINGS, client=client, today=TODAY)
    assert (
        r.ok
        and "read:lists" in r.message
        and len(db.exec(select(ReadingItem)).all()) == 1
    )


def test_graphql_errors_surface(db, fake):
    def handler(request):
        return httpx.Response(
            200, json={"errors": [{"message": "field 'x' not found"}]}
        )

    client = hc.HardcoverClient(
        "tok", transport=httpx.MockTransport(handler), sleep=lambda s: None
    )
    r = hc_sync.run_sync(db, SETTINGS, client=client, today=TODAY)
    assert not r.ok and "field 'x' not found" in r.message


def test_no_token_and_route(client, monkeypatch, fake):
    r = client.post("/m/reading/hardcover/sync")  # default test settings: no token
    assert "No Hardcover token" in r.text and "No token found" in r.text
    client.app.state.settings.hardcover_token = "tok"
    fake.library = [ub(1, 1, "Emma")]
    monkeypatch.setattr(hc, "build_client", lambda settings: fake.client())
    r = client.post("/m/reading/hardcover/sync")
    assert "Synced 1 books" in r.text and "Sync now" in r.text
    assert "Emma" in client.get("/m/reading/?view=want").text


def test_token_with_bearer_prefix_is_cleaned():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={"data": {"me": {"id": 1}}})

    c = hc.HardcoverClient("Bearer abc123 ", transport=httpx.MockTransport(handler))
    assert hc.fetch_user_id(c) == 1 and seen["auth"] == "Bearer abc123"


# ---------- audiobooks ----------


def audio_ub(id_, status, title="Audio", secs=36000, progress=None):
    row = ub(id_, status, title, progress=None, pages=None)
    row["edition"] = {"pages": None, "audio_seconds": secs}
    row["book"]["pages"] = 320  # the print page count must not win
    return row


def test_audio_edition_is_detected_and_summarised(db, fake):
    fake.library = [audio_ub(1, 2)]
    fake.journal = [jr(5, 101, seconds_delta=2700, pages_delta=0)]
    settings = Settings(db_path=":memory:", hardcover_token="tok", timezone="UTC")
    hc_sync.run_sync(db, settings, client=fake.client(), today=TODAY)
    item = db.get(ReadingItem, 1)
    fmt = svc.get_formats(db, [1])[1]
    assert fmt.audio and fmt.total_minutes == 600 and item.total_pages is None
    s = svc.summary(db, date(2026, 1, 9))
    assert s.values["audio_minutes"] == 45.0 and "45m listened" in s.headline


def test_add_audiobook_by_hand_and_log_minutes(client, db):
    client.post(
        "/m/reading/items",
        data={
            "title": "Dune (audio)",
            "status": "reading",
            "audio": "1",
            "hours": "21",
            "length_minutes": "5",
        },
    )
    fmt = svc.get_formats(db, [1])[1]
    assert fmt.audio and fmt.total_minutes == 21 * 60 + 5
    page = client.get("/m/reading/item/1")
    assert (
        "Minutes listened" in page.text
        and 'name="pages"'
        not in page.text.split("Log a session")[1].split("</form>")[0]
    )
    client.post(
        "/m/reading/item/1/sessions", data={"minutes": "90", "day": "2026-01-05"}
    )
    s = svc.summary(db, date(2026, 1, 5))
    assert s.values["audio_minutes"] == 90.0 and s.values["pages"] == 45.0  # 90 min / 2
    assert "1h 30m / 21h 05m listened" in client.get("/m/reading/?view=reading").text
    client.post(
        "/m/reading/item/1/edit", data={"title": "Dune (audio)"}
    )  # box unticked
    assert svc.get_formats(db, [1]) == {}


# ---------- pushing hand-logged sessions to Hardcover ----------


def linked_book(db, fake, status=2, progress=30):
    fake.library = [ub(1, status, progress=progress)]
    sync(db, fake)
    fake.push_book = {
        "id": 1, "status_id": status, "book": {"pages": 400}, "edition": None,
        "user_book_reads": [{"id": 1, "progress_pages": progress, "progress_seconds": None, "edition": None}]
        if status == 2 else [],
    }  # fmt: skip
    return db.get(ReadingItem, 1)


def log(db, item, pages=None, minutes=None, day=TODAY):
    entry = svc.log_session(db, item, day=day, pages=pages, minutes=minutes)
    hc_sync.queue_push(db, item, entry)
    return entry


def test_hand_logged_session_is_pushed_and_not_reimported(db, fake):
    item = linked_book(db, fake)
    entry = log(db, item, pages=10)
    r = hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert r.sent == 1 and r.message == "Sent to Hardcover."
    assert "progress_pages: 40" in fake.mutations[-1]
    # Hardcover now reports the journal entry it wrote for us
    fake.journal = [jr(9, 101, 10, user_book_read_id=1)]
    sync(db, fake)
    assert [s.id for s in db.exec(select(ReadingSession)).all()] == [
        entry.id
    ]  # no duplicate
    sync(db, fake)
    assert len(db.exec(select(ReadingSession)).all()) == 1


def test_push_clamps_to_book_length_and_skips_read_books(db, fake):
    item = linked_book(db, fake, progress=395)
    log(db, item, pages=50)
    hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert "progress_pages: 400" in fake.mutations[-1]

    fake.push_book["status_id"] = 3
    log(db, item, pages=5)
    r = hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert r.skipped == 1 and "marked Read" in r.message


def test_push_to_want_to_read_book_starts_a_read(db, fake):
    item = linked_book(db, fake, status=1)
    log(db, item, pages=12)
    hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert (
        "update_user_book(" in fake.mutations[0] and "status_id: 2" in fake.mutations[0]
    )
    assert "progress_pages: 12" in fake.mutations[1]


def test_audiobook_minutes_are_pushed_as_seconds(db, fake):
    fake.library = [audio_ub(1, 2)]
    sync(db, fake)
    fake.push_book = {
        "id": 1, "status_id": 2, "book": {"pages": None}, "edition": {"audio_seconds": 36000},
        "user_book_reads": [{"id": 1, "progress_pages": None, "progress_seconds": 600, "edition": None}],
    }  # fmt: skip
    log(db, db.get(ReadingItem, 1), minutes=30)
    hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert "progress_seconds: 2400" in fake.mutations[-1]


def test_failed_push_is_kept_and_retried_on_next_sync(db, fake):
    item = linked_book(db, fake)
    log(db, item, pages=10)
    fake.status = 500
    r = hc_sync.flush_pushes(db, SETTINGS, client=fake.client(), today=TODAY)
    assert r.failed == 1 and "Saved locally" in r.message
    fake.status = 200
    sync(db, fake)
    assert "progress_pages: 40" in fake.mutations[-1]


def test_nothing_is_queued_for_unlinked_books_or_when_token_missing(client, db):
    client.post("/m/reading/items", data={"title": "Local only", "status": "reading"})
    client.post("/m/reading/item/1/sessions", data={"pages": "5", "day": "2026-01-05"})
    from app.modules.reading.models import ReadingHcPush

    assert db.exec(select(ReadingHcPush)).all() == []


def test_sync_button_always_visible(client, monkeypatch, fake):
    assert "Sync now" in client.get("/m/reading/").text  # even with no token
    page = client.get("/")
    assert "Sync Hardcover" in page.text
    client.app.state.settings.hardcover_token = "tok"
    fake.library = [ub(1, 1, "Emma")]
    monkeypatch.setattr(hc, "build_client", lambda settings: fake.client())
    r = client.post("/m/reading/hardcover/sync-widget", data={"day": "2026-01-05"})
    assert "Synced 1 books" in r.text and "Sync Hardcover" in r.text
