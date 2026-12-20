import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup
from sqlmodel import Session

from app.db import get_session
from app.timeutil import parse_day, today_local

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request, day: str | None = None, session: Session = Depends(get_session)
):
    state = request.app.state
    today = today_local(state.settings.timezone)
    selected = parse_day(day) or today

    cards = []
    for m in state.modules:
        # Failure isolation: one broken module must not take down the page.
        try:
            summary = m.summary(session, selected)
            html = state.templates.env.get_template(m.widget_template).render(
                module=m, summary=summary, day=selected
            )
            cards.append({"module": m, "html": Markup(html), "error": None})
        except Exception:
            log.exception("Module %s failed to render", m.slug)
            session.rollback()
            cards.append(
                {
                    "module": m,
                    "html": None,
                    "error": "This module failed to load. Details are in the log.",
                }
            )

    return state.templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "cards": cards,
            "day": selected,
            "today": today,
            "prev_day": selected - timedelta(days=1),
            "next_day": selected + timedelta(days=1),
        },
    )
