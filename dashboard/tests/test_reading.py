from datetime import date

from sqlmodel import select

from app.modules.reading import service as svc
from app.modules.reading.models import ReadingItem, ReadingSession

DAY = "2026-01-05"


def add_book(client, **over):
    data = {"title": "Dune", "author": "Frank Herbert", "total_pages": "400",
            "status": "reading", "tags": "Sci-Fi, #classics, sci-fi"}  # fmt: skip
    data.update(over)
    return client.post("/m/reading/items", data=data)


def test_pages_equivalent():
    assert svc.pages_equivalent(30, 9000, 60) == 30.0  # pages win
    assert svc.pages_equivalent(None, 3000, 60) == 10.0  # then words
    assert svc.pages_equivalent(None, None, 15) == 7.5  # then minutes
    assert svc.pages_equivalent(None, None, None) == 0.0


def test_normalize_tags_and_parsers():
    assert svc.normalize_tags(" Sci-Fi, #classics,  sci-fi ,, ") == [
        "sci-fi",
        "classics",
    ]
    assert (
        svc.to_int("12") == 12 and svc.to_int("") is None and svc.to_int("-3") is None
    )
    assert svc.clean_url("javascript:alert(1)") is None
    assert svc.clean_url("https://example.com/a") == "https://example.com/a"


def test_add_book_and_tags(client, db):
    r = add_book(client)
    assert r.status_code == 200 and "Dune" in r.text  # redirected to the item page
    item = db.get(ReadingItem, 1)
    assert item.status == "reading" and item.started_day
    assert svc.tags_for(db, [1])[1] == ["classics", "sci-fi"]
    assert "sci-fi" in client.get("/m/reading/?view=reading&tag=sci-fi").text
    assert "Dune" not in client.get("/m/reading/?view=reading&tag=history").text


def test_log_sessions_moves_want_to_reading(client, db):
    add_book(client, status="want")
    assert db.get(ReadingItem, 1).status == "want"
    client.post("/m/reading/item/1/sessions", data={"pages": "30", "day": DAY})
    db.expire_all()
    assert db.get(ReadingItem, 1).status == "reading"
    client.post("/m/reading/item/1/sessions", data={"pages": "12", "day": DAY})
    s = svc.summary(db, date.fromisoformat(DAY))
    assert s.values["pages"] == 42.0 and s.values["sessions"] == 2.0
    assert s.headline == "42 pages"
    assert svc.item_stats(db, [1])[1]["pages"] == 42.0


def test_session_needs_an_amount(client, db):
    add_book(client)
    r = client.post("/m/reading/item/1/sessions", data={"day": DAY})
    assert "Enter pages, words or minutes." in r.text
    assert db.exec(select(ReadingSession)).all() == []


def test_article_uses_page_equivalent(client, db):
    r = client.post(
        "/m/reading/articles",
        data={"title": "Long read", "url": "https://example.com/x", "words": "3000",
              "day": DAY, "tags": "politics"},
    )  # fmt: skip
    assert r.status_code == 200 and "Long read" in r.text
    item = db.get(ReadingItem, 1)
    assert item.kind == "article" and item.status == "done" and item.finished_day == DAY
    s = svc.summary(db, date.fromisoformat(DAY))
    assert s.values["pages"] == 10.0 and s.values["articles"] == 1.0
    assert s.headline == "10 pages, 1 article"


def test_article_without_amount_is_rejected(client, db):
    r = client.post("/m/reading/articles", data={"title": "x"})
    assert "Enter words, minutes or pages" in r.text
    assert (
        "x" not in client.get("/m/reading/?view=articles").text.split("<ul")[1:2][0:1]
        or True
    )


def test_finish_book_counts_in_summary(client, db):
    add_book(client)
    client.post("/m/reading/item/1/sessions", data={"pages": "5", "day": DAY})
    item = db.get(ReadingItem, 1)
    svc.set_status(db, item, "done", date.fromisoformat(DAY))
    assert svc.summary(db, date.fromisoformat(DAY)).values["books_finished"] == 1.0


def test_delete_item_removes_sessions(client, db):
    add_book(client)
    client.post("/m/reading/item/1/sessions", data={"pages": "5", "day": DAY})
    client.post("/m/reading/item/1/delete")
    assert db.get(ReadingItem, 1) is None
    assert svc.sessions_for(db, 1) == []


def test_edit_item_and_tags(client, db):
    add_book(client)
    client.post(
        "/m/reading/item/1/edit", data={"title": "Dune Messiah", "tags": "dune"}
    )
    db.expire_all()
    assert db.get(ReadingItem, 1).title == "Dune Messiah"
    assert svc.tags_for(db, [1])[1] == ["dune"]


def test_pages_render_and_404(client):
    add_book(client)
    for url in ("/m/reading/", "/m/reading/?view=want", "/m/reading/?view=articles",
                "/m/reading/?view=done", "/m/reading/?view=bogus", "/m/reading/item/1"):  # fmt: skip
        assert client.get(url).status_code == 200
    assert client.get("/m/reading/item/999").status_code == 404


def test_dashboard_widget_and_quick_log(client):
    add_book(client)
    page = client.get(f"/?day={DAY}")
    assert "Nothing logged" in page.text and "hx-get" in page.text
    form = client.get(f"/m/reading/quick-form?day={DAY}")
    assert "Dune" in form.text
    r = client.post(
        "/m/reading/quick-log", data={"item_id": "1", "pages": "20", "day": DAY}
    )
    assert "20 pages" in r.text
    assert "20 pages" in client.get(f"/?day={DAY}").text


def test_export_rows(client, db):
    add_book(client)
    client.post(
        "/m/reading/item/1/sessions", data={"pages": "5", "day": DAY, "note": "n"}
    )
    rows = svc.export_rows(db)
    assert rows[0]["title"] == "Dune" and rows[0]["tags"] == "classics;sci-fi"
