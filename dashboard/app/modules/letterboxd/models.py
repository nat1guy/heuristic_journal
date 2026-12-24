from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(UTC)


class Film(SQLModel, table=True):
    __tablename__ = "letterboxd_film"

    id: int | None = Field(default=None, primary_key=True)
    day: str = Field(index=True)  # watched date
    title: str
    year: int | None = None
    rating: float | None = None
    rewatch: bool = False
    liked: bool = False
    spoilers: bool = False
    review_text: str | None = None
    letterboxd_url: str = ""
    guid: str = Field(unique=True)
    created_at: datetime = Field(default_factory=now)


class Tag(SQLModel, table=True):
    __tablename__ = "letterboxd_tag"

    film_id: int = Field(primary_key=True)
    tag: str = Field(primary_key=True)
    day: str
    created_at: datetime = Field(default_factory=now)


class SyncState(SQLModel, table=True):
    __tablename__ = "letterboxd_sync"

    id: int = Field(default=1, primary_key=True)
    day: str
    ok: bool
    message: str
    created_at: datetime = Field(default_factory=now)
