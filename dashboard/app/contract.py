"""The module contract. Modules talk to the core only through these types."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter


@dataclass
class Metric:
    key: str  # "pages"
    label: str  # "Pages read"
    unit: str  # "pages"
    aggregate: str  # "sum" | "count" | "avg" | "max"


@dataclass
class DaySummary:
    headline: str  # "42 pages, 1 film"
    values: dict[str, float]  # {"pages": 42}: feeds goals and charts
    notes: list[str] = field(default_factory=list)  # short qualitative lines


@dataclass
class SyncResult:
    ok: bool
    message: str  # one line shown to the user


@dataclass
class Module:
    slug: str  # lowercase, no spaces; used in URLs and table prefixes
    name: str  # shown in the UI
    router: APIRouter  # mounted at /m/{slug}
    widget_template: str  # e.g. "hello/widget.html" (templates are namespaced by slug)
    summary: Callable[..., DaySummary]  # (session, day: date) -> DaySummary
    metrics: list[Metric] = field(default_factory=list)
    sync: Callable | None = None  # (session) -> SyncResult
    export: Callable | None = None  # (session) -> rows
    encrypted: bool = False
    template_dir: Path | None = None  # filled in by the registry if left as None
