import csv
import xml.etree.ElementTree as ET
from collections import Counter

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.modules.letterboxd import feed, service
from app.timeutil import parse_day, today_local

router = APIRouter()


def render(request: Request, name: str, ctx: dict):
    templates = request.app.state.templates
    return templates.TemplateResponse(request, f"letterboxd/{name}.html", ctx)


@router.get("/", response_class=HTMLResponse)
def index(request: Request, msg: str = "", session: Session = Depends(get_session)):
    found = service.films(session)
    dist = Counter(f.rating for f in found if f.rating is not None)
    ctx = {
        "films": found,
        "tags": service.tags_by_film(session),
        "dist": sorted(dist.items(), reverse=True),
        "msg": msg,
    }
    return render(request, "index", ctx)


@router.get("/panel", response_class=HTMLResponse)
def panel(request: Request, day: str, session: Session = Depends(get_session)):
    selected = parse_day(day) or today_local(request.app.state.settings.timezone)
    return render(request, "panel", service.panel(session, selected))


@router.post("/sync")
def sync(request: Request, day: str = "", session: Session = Depends(get_session)):
    settings = request.app.state.settings
    today = today_local(settings.timezone)
    result = service.run_sync(session, settings.letterboxd_username, today)
    if "hx-request" in request.headers:
        selected = parse_day(day) or today
        ctx = {"summary": service.summary(session, selected), "day": selected}
        return render(request, "widget", ctx)
    url = request.url_for("index").include_query_params(msg=result.message)
    return RedirectResponse(url, status_code=303)


@router.post("/import")
def import_file(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    try:
        text = file.file.read().decode("utf-8-sig")
        is_rss = text.lstrip().startswith("<")
        rows = feed.parse_rss(text) if is_rss else feed.parse_csv(text)
        added = service.store(session, rows, from_csv=not is_rss)
        msg = f"Imported: {added} new, {len(rows)} read."
    except (ValueError, ET.ParseError, csv.Error):
        session.rollback()
        msg = "Could not read that file. Use diary.csv, reviews.csv or a saved feed."
    url = request.url_for("index").include_query_params(msg=msg)
    return RedirectResponse(url, status_code=303)
