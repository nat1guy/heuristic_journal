from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.config import Settings
from app.contract import Module
from app.main import create_app
from app.registry import discover


def make_client(modules=None):
    app = create_app(Settings(db_path=":memory:"), modules=modules)
    return TestClient(app)


def test_registry_discovers_hello():
    slugs = [m.slug for m in discover()]
    assert "hello" in slugs


def test_dashboard_renders_with_zero_modules():
    with make_client(modules=[]) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "No modules installed" in r.text


def test_dashboard_renders_real_modules():
    with make_client() as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "0 notes" in r.text


def test_broken_module_does_not_break_dashboard():
    def boom(session, day):
        raise RuntimeError("nope")

    broken = Module(
        slug="broken",
        name="Broken",
        router=APIRouter(),
        widget_template="broken/widget.html",
        summary=boom,
    )
    with make_client(modules=discover() + [broken]) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "This module failed to load" in r.text
        assert "0 notes" in r.text  # the healthy module still rendered


def test_hello_add_and_summary():
    with make_client() as client:
        r = client.post("/m/hello/add", data={"text": "first", "day": "2026-01-05"})
        assert r.status_code == 200
        assert "1 note" in r.text
        page = client.get("/?day=2026-01-05")
        assert "1 note" in page.text and "first" in page.text
        other = client.get("/?day=2026-01-06")
        assert "0 notes" in other.text


def test_bad_day_param_falls_back_to_today():
    with make_client() as client:
        assert client.get("/?day=not-a-date").status_code == 200


def test_security_headers():
    with make_client(modules=[]) as client:
        r = client.get("/")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
