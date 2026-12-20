from datetime import date

from sqlmodel import Session, select

from app.contract import DaySummary
from app.modules.hello.models import HelloNote


def summary(session: Session, day: date) -> DaySummary:
    notes = session.exec(
        select(HelloNote)
        .where(HelloNote.day == day.isoformat())
        .order_by(HelloNote.created_at)
    ).all()
    n = len(notes)
    return DaySummary(
        headline=f"{n} note{'s' if n != 1 else ''}",
        values={"notes": float(n)},
        notes=[x.text for x in notes[-3:]],
    )
