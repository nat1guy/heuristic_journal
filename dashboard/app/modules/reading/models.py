from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(UTC)


class ReadingItem(SQLModel, table=True):
    """A book or an article. Articles are items too, so tags work on both."""

    __tablename__ = "reading_item"

    id: int | None = Field(default=None, primary_key=True)
    kind: str = Field(index=True)  # "book" | "article"
    title: str
    author: str | None = None
    url: str | None = None  # mostly for articles
    total_pages: int | None = None  # books only; enables the progress bar
    status: str = Field(index=True)  # "want" | "reading" | "done"
    started_day: str | None = None  # local date, YYYY-MM-DD
    finished_day: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=_now)


class ReadingSession(SQLModel, table=True):
    """One sitting with an item. `pages_equiv` is stored so history is stable
    even if the page-equivalence constants change later."""

    __tablename__ = "reading_session"

    id: int | None = Field(default=None, primary_key=True)
    item_id: int = Field(foreign_key="reading_item.id", index=True)
    day: str = Field(index=True)  # local date, YYYY-MM-DD
    pages: int | None = None
    words: int | None = None
    minutes: int | None = None
    pages_equiv: float = 0.0
    note: str | None = None
    created_at: datetime = Field(default_factory=_now)


class ReadingTag(SQLModel, table=True):
    __tablename__ = "reading_tag"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)  # lowercase


class ReadingItemTag(SQLModel, table=True):
    __tablename__ = "reading_item_tag"

    item_id: int = Field(foreign_key="reading_item.id", primary_key=True)
    tag_id: int = Field(foreign_key="reading_tag.id", primary_key=True)
