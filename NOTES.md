# NOTES

## Status
- [x] Step 1: Skeleton (layout, config, DB init, registry, base layout, dashboard, `hello` test module)
- [ ] Step 2: Reading module

## Changes from DESIGN.md
- App runs via an app factory: `uvicorn app.main:create_app --factory`.
- Module templates are namespaced by slug: `widget_template="hello/widget.html"` (avoids
  name clashes between modules). Core templates live at the root of the Jinja loader.
- `Module` gained an optional `template_dir` field, filled in by the registry.
- Env vars use the `DASHBOARD_` prefix (`DASHBOARD_DB_PATH`, `DASHBOARD_TIMEZONE`).
- Modules may import core utilities (`app.db`, `app.timeutil`, `app.contract`) but never each other.
- Only `X-Content-Type-Options` and `Referrer-Policy` headers so far; CSP comes in step 7.
- Day picker (`/?day=YYYY-MM-DD`) already exists; charts and week/month views come later.

## Known issues / gotchas
- No login yet (planned step 7). Keep bound to 127.0.0.1 until then.
- `hello` is a throwaway module to prove discovery; delete `app/modules/hello/` once Reading exists.
- Tests ran on Python 3.12 in development; target is 3.13.

## Manual checklist (step 1)
- [ ] `uvicorn ... --factory` starts, `/` loads, `data/dashboard.db` is created
- [ ] Add a note in the Hello card; it updates without a page reload and survives refresh
- [ ] Day picker / arrows show an empty Hello card on other days
- [ ] Dark mode follows the OS; layout is one column on a narrow window

## Next
Step 2: Reading module (entry form, list page, widget, summary, metrics).
