from app.config import Settings
from app.contract import Metric, Module, SyncResult
from app.modules.reading.hc_sync import run_sync
from app.modules.reading.routes import router
from app.modules.reading.service import export_rows, summary


def sync(session) -> SyncResult:
    return run_sync(session, Settings())


module = Module(
    slug="reading",
    name="Reading",
    router=router,
    widget_template="reading/widget.html",
    summary=summary,
    export=export_rows,
    sync=sync,
    metrics=[
        Metric(key="pages", label="Pages read (articles as page-equivalents)", unit="pages", aggregate="sum"),
        Metric(key="minutes", label="Minutes read", unit="min", aggregate="sum"),
        Metric(key="audio_minutes", label="Minutes listened (audiobooks)", unit="min", aggregate="sum"),
        Metric(key="sessions", label="Reading sessions", unit="sessions", aggregate="count"),
        Metric(key="articles", label="Articles read", unit="articles", aggregate="sum"),
        Metric(key="books_finished", label="Books finished", unit="books", aggregate="sum"),
    ],
)  # fmt: skip
