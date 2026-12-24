from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.modules.reading import hc_sync
from app.modules.reading import service as svc
from app.modules.reading.models import ReadingItem, ReadingSession
from app.timeutil import parse_day, today_local

router = APIRouter()
BASE = "/m/reading"

VIEWS = {
    "reading": "Reading",
    "want": "Reading list",
    "done": "Read",
    "articles": "Articles",
}


def _today(request: Request) -> date:
    return today_local(request.app.state.settings.timezone)


def _day(request: Request, value: str) -> date:
    return parse_day(value) or _today(request)


def _back(url: str, msg: str | None = None) -> RedirectResponse:
    if msg:
        url += ("&" if "?" in url else "?") + "msg=" + quote(msg)
    return RedirectResponse(url, status_code=303)


def _item(session: Session, item_id: int) -> ReadingItem:
    item = session.get(ReadingItem, item_id)
    if item is None:
        raise HTTPException(404, "No such item")
    return item


def _render(request: Request, name: str, ctx: dict):
    return request.app.state.templates.TemplateResponse(request, f"reading/{name}", ctx)


def _after_log(
    request: Request, session: Session, item: ReadingItem, entry: ReadingSession
) -> str:
    """Queue the session for Hardcover and try to send it now. Returns a short message."""
    hc_sync.queue_push(session, item, entry)
    return hc_sync.flush_pushes(
        session, request.app.state.settings, today=_today(request)
    ).message


# ---------- pages ----------


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    view: str = "reading",
    tag: str | None = None,
    msg: str | None = None,
    session: Session = Depends(get_session),
):
    if view not in VIEWS:
        view = "reading"
    kind = "article" if view == "articles" else "book"
    items = svc.list_items(
        session, kind=kind, status=None if view == "articles" else view, tag=tag
    )
    ids = [i.id for i in items]
    return _render(
        request,
        "index.html",
        {
            "view": view, "views": VIEWS, "tag": tag, "msg": msg,
            "items": items, "tags": svc.tags_for(session, ids),
            "stats": svc.item_stats(session, ids), "fmts": svc.get_formats(session, ids),
            "dur": svc.fmt_duration,
            "all_tags": svc.tag_counts(session, kind),
            "counts": svc.view_counts(session), "today": _today(request),
            "hc": {"configured": bool(request.app.state.settings.hardcover_token.strip()),
                   "state": hc_sync.get_state(session)},
        },
    )  # fmt: skip


@router.get("/item/{item_id}", response_class=HTMLResponse)
def item_page(
    request: Request,
    item_id: int,
    msg: str | None = None,
    session: Session = Depends(get_session),
):
    item = _item(session, item_id)
    empty = {"pages": 0.0, "sessions": 0, "last": None, "minutes": 0}
    return _render(
        request,
        "item.html",
        {
            "item": item, "msg": msg,
            "stats": svc.item_stats(session, [item.id]).get(item.id, empty),
            "fmt": svc.get_formats(session, [item.id]).get(item.id), "dur": svc.fmt_duration,
            "tags": svc.tags_for(session, [item.id])[item.id],
            "sessions": svc.sessions_for(session, item.id),
            "statuses": svc.STATUSES, "today": _today(request),
        },
    )  # fmt: skip


# ---------- create ----------


@router.post("/items")
def add_book(
    request: Request,
    title: str = Form(...),
    author: str = Form(""),
    total_pages: str = Form(""),
    status: str = Form("want"),
    tags: str = Form(""),
    audio: str = Form(""),
    hours: str = Form(""),
    length_minutes: str = Form(""),
    session: Session = Depends(get_session),
):
    title = title.strip()
    if not title:
        return _back(f"{BASE}/", "A title is required.")
    item = svc.add_item(
        session, kind="book", title=title, day=_today(request),
        author=author.strip() or None, total_pages=svc.to_int(total_pages),
        status=status if status in svc.STATUSES else "want",
        tags=svc.normalize_tags(tags),
    )  # fmt: skip
    if audio:
        svc.set_format(
            session,
            item.id,
            audio=True,
            total_minutes=svc.to_minutes(hours, length_minutes),
        )
    return _back(f"{BASE}/item/{item.id}")


@router.post("/articles")
def log_article(
    request: Request,
    title: str = Form(...),
    url: str = Form(""),
    words: str = Form(""),
    minutes: str = Form(""),
    pages: str = Form(""),
    day: str = Form(""),
    tags: str = Form(""),
    session: Session = Depends(get_session),
):
    title = title.strip()
    w, m, p = svc.to_int(words), svc.to_int(minutes), svc.to_int(pages)
    if not title:
        return _back(f"{BASE}/?view=articles", "A title is required.")
    if not (w or m or p):
        return _back(
            f"{BASE}/?view=articles", "Enter words, minutes or pages for the article."
        )
    when = _day(request, day)
    item = svc.add_item(
        session, kind="article", title=title, day=when, url=svc.clean_url(url),
        status="done", tags=svc.normalize_tags(tags),
    )  # fmt: skip
    svc.log_session(session, item, day=when, pages=p, words=w, minutes=m)
    return _back(f"{BASE}/?view=articles")


# ---------- update ----------


@router.post("/item/{item_id}/edit")
def edit_item(
    item_id: int,
    title: str = Form(...),
    author: str = Form(""),
    url: str = Form(""),
    total_pages: str = Form(""),
    tags: str = Form(""),
    audio: str = Form(""),
    hours: str = Form(""),
    length_minutes: str = Form(""),
    session: Session = Depends(get_session),
):
    item = _item(session, item_id)
    if not title.strip():
        return _back(f"{BASE}/item/{item_id}", "A title is required.")
    item.title = title.strip()
    item.author = author.strip() or None
    item.url = svc.clean_url(url)
    item.total_pages = svc.to_int(total_pages)
    session.add(item)
    session.commit()
    svc.set_tags(session, item.id, svc.normalize_tags(tags))
    if item.kind == "book":
        svc.set_format(
            session,
            item.id,
            audio=bool(audio),
            total_minutes=svc.to_minutes(hours, length_minutes),
        )
    return _back(f"{BASE}/item/{item_id}", "Saved.")


@router.post("/item/{item_id}/status")
def change_status(
    request: Request,
    item_id: int,
    status: str = Form(...),
    session: Session = Depends(get_session),
):
    item = _item(session, item_id)
    if status in svc.STATUSES:
        svc.set_status(session, item, status, _today(request))
    return _back(f"{BASE}/item/{item_id}")


@router.post("/item/{item_id}/sessions")
def add_session(
    request: Request,
    item_id: int,
    pages: str = Form(""),
    words: str = Form(""),
    minutes: str = Form(""),
    day: str = Form(""),
    note: str = Form(""),
    session: Session = Depends(get_session),
):
    item = _item(session, item_id)
    try:
        entry = svc.log_session(
            session, item, day=_day(request, day), pages=svc.to_int(pages),
            words=svc.to_int(words), minutes=svc.to_int(minutes), note=note,
        )  # fmt: skip
    except ValueError as e:
        return _back(f"{BASE}/item/{item_id}", str(e))
    return _back(
        f"{BASE}/item/{item_id}", _after_log(request, session, item, entry) or None
    )


# ---------- delete ----------


@router.post("/session/{session_id}/delete")
def delete_session(session_id: int, session: Session = Depends(get_session)):
    entry = session.get(ReadingSession, session_id)
    if entry is None:
        raise HTTPException(404, "No such session")
    item_id = entry.item_id
    session.delete(entry)
    session.commit()
    return _back(f"{BASE}/item/{item_id}")


@router.post("/item/{item_id}/delete")
def remove_item(item_id: int, session: Session = Depends(get_session)):
    svc.delete_item(session, _item(session, item_id))
    return _back(f"{BASE}/")


# ---------- Hardcover ----------


@router.post("/hardcover/sync")
def hardcover_sync(request: Request, session: Session = Depends(get_session)):
    result = hc_sync.run_sync(session, request.app.state.settings)
    return _back(f"{BASE}/", result.message)


# ---------- dashboard widget (htmx) ----------


def _widget(request: Request, session: Session, day: date, msg: str | None = None):
    return _render(
        request,
        "widget.html",
        {"summary": svc.summary(session, day), "day": day, "msg": msg},
    )


@router.post("/hardcover/sync-widget", response_class=HTMLResponse)
def hardcover_sync_widget(
    request: Request, day: str = Form(""), session: Session = Depends(get_session)
):
    result = hc_sync.run_sync(session, request.app.state.settings)
    return _widget(request, session, _day(request, day), result.message)


@router.get("/quick-form", response_class=HTMLResponse)
def quick_form(
    request: Request, day: str = "", session: Session = Depends(get_session)
):
    books = svc.list_items(session, kind="book", status="reading")
    fmts = svc.get_formats(session, [b.id for b in books])
    return _render(
        request,
        "_quick_form.html",
        {
            "books": books,
            "audio_ids": {i for i, f in fmts.items() if f.audio},
            "day": _day(request, day),
        },
    )


@router.post("/quick-log", response_class=HTMLResponse)
def quick_log(
    request: Request,
    item_id: int = Form(...),
    pages: str = Form(""),
    minutes: str = Form(""),
    day: str = Form(""),
    session: Session = Depends(get_session),
):
    when = _day(request, day)
    item = session.get(ReadingItem, item_id)
    msg = None
    if item is not None and (svc.to_int(pages) or svc.to_int(minutes)):
        entry = svc.log_session(
            session,
            item,
            day=when,
            pages=svc.to_int(pages),
            minutes=svc.to_int(minutes),
        )
        msg = _after_log(request, session, item, entry) or None
    return _widget(request, session, when, msg)
