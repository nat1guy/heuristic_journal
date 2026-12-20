from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


class HelloNote(SQLModel, table=True):
    __tablename__ = "hello_note"  # prefixed with the module slug

    id: int | None = Field(default=None, primary_key=True)
    day: str = Field(index=True)  # local date, YYYY-MM-DD
    text: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
