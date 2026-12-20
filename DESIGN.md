# Personal Dashboard: Design Document

> Paste this file (plus `NOTES.md` and any files being changed) at the start of every new Claude chat.
> Treat this as the source of truth. If code and this document disagree, fix one of them deliberately.

## 1. Purpose

A local-first personal dashboard for tracking goals and daily activities, both **quantitatively** (pages read, films watched, counts, durations) and **qualitatively** (journal entries, notes, ratings, moods). Everything lives in one SQLite file on my machine.

The app is built around **modules** ("loggers"). Each logger is self-contained. Adding a new one means adding a folder, not editing the core.

### Goals
- One place to see "what did I do today / this week" across all loggers.
- Easy to add new loggers over time.
- Private journal that the server cannot read, even though the server stores it.
- Works on desktop now, and is usable on a phone later (responsive layout from day one).
- Data is portable: one `.db` file, plus export to JSON/CSV per module.

### Non-goals (for now)
- Multi-user accounts, sharing, or social features.
- Cloud hosting or sync services.
- Native mobile app (a PWA is possible later).
- Krillion integration (deferred; the module contract must not prevent it).

## 2. Environment and Constraints

- OS: openSUSE Leap. Python 3.13.
- Runs locally. Default bind address is `127.0.0.1`. Phone access is handled outside the app (private network layer with HTTPS), so the app does not need to manage TLS.
- **The Web Crypto API only works on `localhost` or HTTPS.** The journal depends on it, so the journal will not work over plain `http://<lan-ip>`.
- Development workflow is via Claude chat (no Claude Code): files are exchanged as downloads/pastes, so the codebase should stay small, readable, and easy to run after every change.
- Git is set up. Commit after every working step.

## 3. Tech Stack

| Layer | Choice | Notes |
|---|---|---|
| Backend | FastAPI + Uvicorn | JSON API plus server-rendered pages |
| Database | SQLite via SQLModel | Single file at `data/dashboard.db` |
| Templates | Jinja2 | Server-rendered pages |
| Frontend | Plain HTML/CSS/JS + htmx | htmx for partial updates; no build step |
| Charts | Chart.js, **vendored locally** in `static/vendor/` | No CDN dependencies; app works offline |
| Tests | pytest + httpx (FastAPI TestClient) | |
| Config | `.env` file read by `pydantic-settings` | Never committed |

Design rule: **no build tooling** (no npm, bundlers, or frontend frameworks) unless a real need appears.

## 4. Architecture

```
Browser ──► FastAPI app ──► Module registry ──► Modules (reading, letterboxd, journal, ...)
                │                                   │
                └──────────► SQLite (data/dashboard.db)
```

- The **core** provides: app startup, DB session, module discovery, the dashboard page, shared layout, goals, settings, and export utilities.
- A **module** provides: its own tables, API routes, entry form, dashboard widget, daily summary, and optionally a sync job.
- Modules never import each other. They talk to the core only through the module contract (section 5).

### Directory structure

```
project-root/
  DESIGN.md
  NOTES.md                  # living status: what's done, what's next, gotchas
  README.md                 # how to install and run
  requirements.txt
  .env.example
  .gitignore                # .venv/, data/, .env, __pycache__/
  data/                     # SQLite file and backups (gitignored)
  app/
    main.py                 # creates the app, loads modules, mounts static
    config.py               # settings
    db.py                   # engine, session dependency, init
    registry.py             # module discovery and registration
    contract.py             # Module dataclass / base definitions
    core/
      dashboard.py          # dashboard routes
      goals.py              # goals models and routes
      export.py             # generic export helpers
    modules/
      reading/
        module.py           # exports `module`
        models.py
        routes.py
        templates/          # widget.html, form.html
      letterboxd/
      journal/
    templates/              # base.html, dashboard.html, partials
    static/
      css/
      js/
      vendor/               # chart.js, htmx
  tests/
    test_core.py
    modules/
```

## 5. The Module Contract

Each module folder contains a `module.py` that exposes one object named `module`. The registry scans `app/modules/*/module.py` at startup and registers whatever it finds.

```python
# app/contract.py  (sketch; exact code may differ)
from dataclasses import dataclass, field
from typing import Callable, Optional
from fastapi import APIRouter

@dataclass
class Module:
    slug: str                      # "reading": used in URLs and table prefixes
    name: str                      # "Reading": shown in the UI
    router: APIRouter              # mounted at /m/{slug}
    widget_template: str           # Jinja template for the dashboard card
    summary: Callable              # (session, day) -> DaySummary
    metrics: list["Metric"] = field(default_factory=list)  # things goals can target
    sync: Optional[Callable] = None        # (session) -> SyncResult, for integrations
    export: Optional[Callable] = None      # (session) -> rows for JSON/CSV export
    encrypted: bool = False        # True means the server only stores ciphertext
```

Supporting types:

```python
@dataclass
class Metric:
    key: str          # "pages"
    label: str        # "Pages read"
    unit: str         # "pages"
    aggregate: str    # "sum" | "count" | "avg" | "max"

@dataclass
class DaySummary:
    headline: str                     # "42 pages, 1 film"
    values: dict[str, float]          # {"pages": 42}: feeds goals and charts
    notes: list[str] = field(default_factory=list)   # short qualitative lines
```

### Module rules
1. **Table names are prefixed** with the module slug (`reading_entry`, `letterboxd_film`).
2. **Every record has a `day`** (local date, `YYYY-MM-DD`) and `created_at` (UTC). The dashboard is organised around `day`.
3. **A module owns its UI**: its entry form, its list page, and its widget template.
4. **A module must work if all other modules are removed.** No cross-imports.
5. **Failure isolation:** if a module's `summary` or widget raises an error, the dashboard shows an error card for that module and still renders the rest.
6. Manual-entry modules and sync modules use the same contract; `sync` is simply `None` for manual ones. Krillion fits either shape.

## 6. Data Model

### Core tables

**`goal`**
| column | type | notes |
|---|---|---|
| id | int PK | |
| module_slug | text | which module |
| metric_key | text | which metric, e.g. `pages` |
| target | real | e.g. 30 |
| period | text | `day` / `week` / `month` |
| comparison | text | `at_least` (default) / `at_most` |
| active | bool | |
| created_at | datetime | |

Goals are evaluated by aggregating `DaySummary.values` over the period. Because modules declare their `metrics`, the goal UI can offer a dropdown of valid targets without knowing module internals.

**`setting`**: key/value pairs (app-level preferences, e.g. week start day, timezone).

### Module tables (initial)

**`reading_entry`**: `id, day, book_title, pages (nullable), words (nullable), minutes (nullable), note (nullable), created_at`
- Pages and words are both optional because I may log either. The summary sums whichever are present.

**`letterboxd_film`**: `id, day (watched date), title, year, rating (nullable), rewatch (bool), review_text (nullable), letterboxd_url, guid (unique), created_at`
- `guid` (from the RSS item) makes sync idempotent: re-running a sync never creates duplicates.

**`journal_entry`**: `id, day, created_at, updated_at, payload_ciphertext (blob), payload_iv (blob), crypto_version (int)`
- See section 8. The server cannot see title, body, tags, or mood.

**`journal_meta`** (single row): `kdf_salt, kdf_iterations, verifier_ciphertext, verifier_iv, crypto_version`
- Used to check that a passphrase is correct without storing it.

### Migrations
Start with `SQLModel.metadata.create_all()`. Once there is real data I care about, introduce **Alembic** and never alter tables by hand. Before adopting Alembic, take a backup copy of the `.db` file.

### Time handling
- `created_at` is stored in UTC.
- `day` is the **local calendar date** as the user experiences it, stored as text `YYYY-MM-DD`. Timezone comes from settings. This avoids "it's 11pm but the log says tomorrow" bugs.

## 7. Dashboard

**Layout:** a responsive card grid. One card per module, using that module's widget template. Cards are ordered by a user-configurable order (stored in `setting`).

**Views:**
- **Today (default):** each module's `DaySummary.headline`, a quick-add button per module, and goal progress bars for today/this week.
- **Day picker:** same view for any past date (supports backfilling).
- **Week / Month:** trend charts built from `DaySummary.values` over time; goal streaks and completion.

**Quantitative vs qualitative:**
- Quantitative: `values` drive charts and goals.
- Qualitative: `notes` (short lines such as a film's rating or a reading note) are shown on the card. Journal content is never shown on the dashboard unless the journal is unlocked in the browser.

**UI principles:**
- Mobile-first CSS (single column on narrow screens, grid on wide).
- Light and dark mode via `prefers-color-scheme`.
- Minimal JS. htmx handles quick-add forms and card refreshes.
- Touch-friendly targets (at least 44px).

## 8. Journal: Encryption Spec

**Threat model:** protect journal contents from anyone who obtains the database file, backups, or has access to the server process. Out of scope: malware running in my browser, and a compromised machine while the journal is unlocked.

### Scheme
- A **separate journal passphrase** (not the app login) is entered in the browser.
- Key derivation: **PBKDF2-SHA256** via Web Crypto (Argon2 is not available in Web Crypto), with a random 16-byte salt and at least 600,000 iterations. Iterations and salt are stored in `journal_meta` so they can be raised later.
- Encryption: **AES-256-GCM**, with a fresh random 12-byte IV for every entry and every save.
- Derived key is created as **non-extractable** and held only in memory (a JS variable). It is never written to localStorage, sessionStorage, cookies, or sent to the server.
- **Passphrase verification:** at setup, encrypt a known string and store it as `verifier_ciphertext`. On unlock, try to decrypt it; success means the passphrase is correct.

### What is encrypted
The entire entry payload is one JSON object, encrypted as a single blob:
```json
{ "title": "...", "body": "...", "tags": ["..."], "mood": 3 }
```
**Plaintext on the server:** `id`, `day`, `created_at`, `updated_at`, `crypto_version`. This is accepted so entries can be listed by date. Consequence: the server knows *when* I journal, but not *what* I write. Search happens in the browser after decrypting.

### Behaviour
- **Lock/unlock:** journal pages show a passphrase prompt until unlocked. Auto-lock after N minutes of inactivity (default 10) and on page unload.
- **Search:** client-side only, over decrypted entries in memory.
- **Changing the passphrase:** the browser decrypts all entries with the old key and re-encrypts with a new key/salt, then uploads in one transaction. Take a DB backup first.
- **Forgotten passphrase = permanent data loss.** The setup screen must say so plainly and offer an encrypted JSON export (and a plaintext export option behind an explicit confirmation).
- **Server sees only blobs:** the API accepts and returns base64 ciphertext and IV. It performs no crypto on journal content.
- Tests: round-trip encrypt/decrypt, wrong passphrase rejected, tampered ciphertext rejected (GCM auth failure), and a re-encryption test for passphrase change.

### Dashboard interaction
The journal module's `summary` can only report non-secret facts (e.g. "entry written: yes/no", entry count), because the server cannot read content. Word count or mood trends would require decrypting in the browser, which can be added later as client-side widgets.

## 9. Authentication and Security

- **App-level login:** not required now. The app binds to `127.0.0.1` by default.
- Design for an **optional login layer** that can be switched on via config (`REQUIRE_LOGIN=true`): a single user, password hashed with argon2 (`argon2-cffi`), signed session cookie. It should be implemented as middleware/dependency so modules need no changes. **It must be enabled before exposing the app to any network beyond my own machine.**
- Journal protection is independent of app login (section 8).
- Set security headers: a strict Content-Security-Policy (no third-party scripts, which is why assets are vendored), `X-Content-Type-Options`, `Referrer-Policy: no-referrer`.
- CSRF: when login/cookies are enabled, state-changing routes require a CSRF token (or SameSite=Strict cookies plus an origin check).
- Secrets (session key, etc.) come from `.env`, never from code.

## 10. Planned Modules

### Reading
- Manual entry form: book, pages and/or words, optional minutes and note.
- Metrics: `pages` (sum), `words` (sum), `minutes` (sum), `sessions` (count).
- Widget: today's totals, 7-day bar chart, current streak.

### Letterboxd
- **Sync from the user's diary RSS feed** (`https://letterboxd.com/<username>/rss/`), run on demand via a "Sync now" button and optionally on a schedule.
- Dedupe on RSS item `guid`. Parse title, year, watched date, rating, rewatch flag, and review text.
- One-time **CSV import** of the Letterboxd export to backfill history (older than the RSS window).
- Metrics: `films` (count), `avg_rating` (avg).
- Widget: films this week/month, latest films, rating distribution.
- Settings: Letterboxd username.
- Network errors must not crash the app; show "last sync failed at ..." on the card.

### Journal
- See section 8. Entry list by day, editor, search, lock/unlock, export.

### Krillion (deferred)
- Unknown input source. To decide later: API/sync vs. file import vs. manual form. The contract supports all three.

### Ideas backlog (not designed yet)
Habits/checklists, exercise, sleep, mood, spending, water, screen time, books-finished tracker.

## 11. Conventions

- **Python:** type hints, small functions, `ruff` for lint/format.
- **Naming:** module slugs are lowercase, no spaces (`reading`, `letterboxd`).
- **Routes:** page routes under `/m/{slug}/...`, JSON API under `/api/{slug}/...`.
- **Errors:** user-facing errors are friendly; details go to the log.
- **Logging:** standard `logging` to `data/app.log` with rotation.
- **Backups:** a simple command/script copies `data/dashboard.db` to `data/backups/dashboard-YYYYMMDD.db` (using SQLite's backup API, not a raw file copy while running).
- **Export:** every module with data should provide JSON and CSV export; the core can export everything as a zip.
- **Git:** one commit per working step, with messages like `reading: add entry form`. Never commit `data/`, `.env`, or `.venv/`.
- **Dependencies:** pin versions in `requirements.txt`. Prefer few dependencies.

## 12. Testing Strategy

- Core: registry discovery, dashboard renders with zero modules, one module failing doesn't break the page, goal aggregation.
- Each module: model/route tests with an in-memory SQLite database.
- Letterboxd: parser tested against saved sample RSS XML (no live network in tests); dedupe test.
- Journal: crypto round-trips are tested in the browser (a small JS test page), and server-side tests confirm the server never handles plaintext.
- Manual checklist in `NOTES.md` for each milestone.

## 13. Build Roadmap

Each step ends with: app runs, tests pass, commit.

1. **Skeleton:** project layout, config, DB init, module registry, base layout, an empty dashboard, a "hello" test module to prove discovery.
2. **Reading module:** entry form, list, widget, summary, metrics.
3. **Goals:** goal CRUD, progress bars on the dashboard, week/month aggregation.
4. **Charts and day picker:** trend views over time.
5. **Letterboxd module:** RSS sync, CSV import, widget.
6. **Journal module:** crypto first (with tests), then UI, lock/unlock, export.
7. **Hardening:** optional login layer, security headers, backups, Alembic.
8. **Phone polish:** PWA manifest, responsive tuning, quick-add shortcuts.
9. **Krillion** and further modules.

## 14. Working With Claude in Chat (process notes)

- Start each chat by pasting `DESIGN.md`, `NOTES.md`, and the files being changed.
- Ask for **one step of the roadmap at a time**, delivered as complete files (not fragments) so nothing is half-applied.
- Paste full error messages and the relevant file when something breaks.
- After each finished step, update `NOTES.md` with: what's done, what changed from this design, known issues, and the next step.
- When a design decision changes, update this document in the same session.

## 15. Open Questions

- Krillion: what is it, and how do results get out of it?
- Should goals support non-numeric/checklist goals (e.g. "journal today: yes/no") in v1, or later?
- Preferred week start day (Sunday or Monday) and timezone setting.
- How much history should the Letterboxd CSV import backfill?
- Should the journal store a mood/rating as structured data (inside the encrypted payload) for client-side trend charts?
