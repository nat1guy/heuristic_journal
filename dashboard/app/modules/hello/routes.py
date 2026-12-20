from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from app.db import get_session
from app.modules.hello.models import HelloNote
from app.modules.hello.service import summary
from app.timeutil import parse_day, today_local

router = APIRouter()


@router.post("/add", response_class=HTMLResponse)
def add(
    request: Request,
    text: str = Form(...),
    day: str = Form(...),
    session: Session = Depends(get_session),
):
    """htmx endpoint: save a note, return the refreshed widget."""
    state = request.app.state
    selected = parse_day(day) or today_local(state.settings.timezone)
    text = text.strip()
    if text:
        session.add(HelloNote(day=selected.isoformat(), text=text))
        session.commit()
    return state.templates.TemplateResponse(
        request,
        "hello/widget.html",
        {"summary": summary(session, selected), "day": selected},
    )
