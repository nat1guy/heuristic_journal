from app.contract import Metric, Module
from app.modules.hello.routes import router
from app.modules.hello.service import summary

module = Module(
    slug="hello",
    name="Hello",
    router=router,
    widget_template="hello/widget.html",
    summary=summary,
    metrics=[Metric(key="notes", label="Notes", unit="notes", aggregate="count")],
)
