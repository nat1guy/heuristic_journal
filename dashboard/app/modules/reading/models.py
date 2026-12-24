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


class ReadingHcLink(SQLModel, table=True):
    """Links a local item to its Hardcover library entry. A separate table so
    existing databases need no migration."""

    __tablename__ = "reading_hc_link"

    item_id: int = Field(foreign_key="reading_item.id", primary_key=True)
    hc_user_book_id: int = Field(unique=True, index=True)
    hc_book_id: int | None = None
    status_id: int = 0  # Hardcover status at the last sync
    pages_synced: float = 0.0  # Hardcover progress already turned into sessions
    synced_at: datetime = Field(default_factory=_now)


class ReadingSyncState(SQLModel, table=True):
    """Single row (id=1): outcome of the last Hardcover sync."""

    __tablename__ = "reading_sync_state"

    id: int = Field(default=1, primary_key=True)
    attempted_at: datetime = Field(default_factory=_now)
    ok: bool = False
    message: str = ""


class ReadingHcJournal(SQLModel, table=True):
    """Hardcover journal entries already seen, so re-syncs never duplicate sessions.
    session_id is empty for entries we skipped (unknown book, no pages, ...)."""

    __tablename__ = "reading_hc_journal"

    journal_id: int = Field(primary_key=True)
    session_id: int | None = None
    book_id: int | None = None


class ReadingItemFormat(SQLModel, table=True):
    """Audiobook flag and length. A side table so existing databases need no migration."""

    __tablename__ = "reading_item_format"

    item_id: int = Field(foreign_key="reading_item.id", primary_key=True)
    audio: bool = False
    total_minutes: int | None = None


class ReadingHcPush(SQLModel, table=True):
    """A hand-logged session that should be sent to Hardcover.
    status: pending -> sent -> matched (the journal entry Hardcover wrote for it was
    recognised, so it is not imported a second time); failed (retried on the next
    sync) or skipped (nothing to send, e.g. the book is marked Read on Hardcover)."""

    __tablename__ = "reading_hc_push"

    session_id: int = Field(primary_key=True)
    item_id: int = Field(index=True)
    pages: int | None = None
    seconds: int | None = None
    status: str = Field(default="pending", index=True)
    read_id: int | None = None
    error: str | None = None
