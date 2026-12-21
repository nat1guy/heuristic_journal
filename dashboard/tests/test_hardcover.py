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
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        q = json.loads(request.content)["query"]
        self.requests.append(q)
        if self.status != 200:
            return httpx.Response(self.status, json=self.error or {})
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
    assert "No Hardcover token" in r.text and "Not connected" in r.text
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
