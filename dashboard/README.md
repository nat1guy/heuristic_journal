# Personal Dashboard

Local-first dashboard of modular loggers. See `DESIGN.md` for the full design.

## Install (openSUSE, Python 3.13)

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional
```

## Run

```bash
uvicorn app.main:create_app --factory --reload
```

Open http://127.0.0.1:8000

## Test

```bash
python -m pytest
```

## Add a module

Create `app/modules/<slug>/module.py` exposing a `module = Module(...)` object
(see `app/modules/hello/` for the smallest working example). Restart the server.

## Hardcover (optional)

1. Create a token at https://hardcover.app/account/api with the scopes `read:me`, `read:library`, `read:lists`, `read:journal`, `write:library` (the last one lets sessions you log here be sent to Hardcover).
2. In the project folder (next to `requirements.txt`) create `.env` containing
   `DASHBOARD_HARDCOVER_TOKEN=...` and `DASHBOARD_TIMEZONE=America/New_York` (your IANA timezone), then restart.
3. Reading page -> Hardcover -> Sync now. Keep the token private; never commit `.env`.
