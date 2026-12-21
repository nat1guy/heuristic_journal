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
