from app.contract import Metric, Module
from app.modules.letterboxd.routes import router
from app.modules.letterboxd.service import export_rows, summary

module = Module(
    slug="letterboxd",
    name="Letterboxd",
    router=router,
    widget_template="letterboxd/widget.html",
    summary=summary,
    metrics=[
        Metric(key="films", label="Films watched", unit="films", aggregate="count"),
        Metric(key="avg_rating", label="Average rating", unit="stars", aggregate="avg"),
    ],
    export=export_rows,
)
