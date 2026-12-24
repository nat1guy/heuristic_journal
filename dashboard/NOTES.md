# NOTES

## Status
- [x] Step 1: Skeleton (layout, config, DB init, registry, base layout, dashboard, `hello` test module)
- [x] Step 2: Reading module (books, sessions, articles with page-equivalents, tags)

## Changes from DESIGN.md
- App runs via an app factory: `uvicorn app.main:create_app --factory`.
- Module templates are namespaced by slug: `widget_template="hello/widget.html"` (avoids
  name clashes between modules). Core templates live at the root of the Jinja loader.
- `Module` gained an optional `template_dir` field, filled in by the registry.
- Env vars use the `DASHBOARD_` prefix (`DASHBOARD_DB_PATH`, `DASHBOARD_TIMEZONE`).
- Modules may import core utilities (`app.db`, `app.timeutil`, `app.contract`) but never each other.
- Only `X-Content-Type-Options` and `Referrer-Policy` headers so far; CSP comes in step 7.
- Day picker (`/?day=YYYY-MM-DD`) already exists; charts and week/month views come later.

## Reading module (step 2): changes from DESIGN.md
- Replaced the single `reading_entry` table with: `reading_item` (book or article), `reading_session`
  (one sitting: pages/words/minutes + stored `pages_equiv`), `reading_tag`, `reading_item_tag`.
- Articles are items with one session, so tags work on books and articles alike.
- Status: `want` (reading list) / `reading` / `done`. Logging a session on a `want` book moves it to
  `reading`; logging an article marks it `done`. "Mark finished" on a book is manual.
- Page equivalence: pages count as-is, else words / 300, else minutes / 2 (constants at the top of
  `app/modules/reading/service.py`). Stored per session, so changing them affects new entries only.
- Metrics: `pages` (sum, includes article equivalents), `minutes`, `sessions`, `articles`, `books_finished`.
- Dashboard card lazy-loads its quick-log form via htmx (`/m/reading/quick-form`), so the core contract
  did not need to change. Generic CSS helpers (tabs, chips, stack, formgrid) were added to `app.css`.
- `export` returns one row per session (JSON/CSV writing arrives with the core export step).

## Hardcover sync (step 2b)
- Lives in the Reading module: `hardcover.py` (client), `hc_sync.py` (rules), "Sync now" button on the Reading page,
  and `Module.sync` (new `SyncResult` type in `contract.py`). Token: `DASHBOARD_HARDCOVER_TOKEN` in `.env`
  (create at hardcover.app/account/api with scopes read:me, read:library, read:lists, read:journal, write:library).
- New tables only (`reading_hc_link`, `reading_sync_state`), so no migration is needed on an existing database.
- Mapping: want/reading/read as-is; Paused -> reading + tag `paused`; Did Not Finish -> read + tag `dnf`; Ignored skipped.
  Hardcover lists -> tags (added, never removed). Same-title local books are linked, not duplicated.
- Sessions come from the Hardcover reading journal (`progress_updated` entries: `pages_delta`, `action_at` UTC -> local day
  via `DASHBOARD_TIMEZONE`). Needs the `read:journal` scope. Entries are remembered by id (`reading_hc_journal`), so
  re-syncs are idempotent and history before the first sync is imported. Journal paging stops at the first fully-known
  page; at most 50 pages (5000 entries) per sync. Audiobook `seconds_delta` becomes minutes. Marking a book Read
  without progress counts as finished but adds no pages. Old-style sessions (note 'Hardcover sync') are deleted
  automatically. Don't also hand-log sessions for Hardcover books.
- `reading_hc_link.pages_synced` is now unused (kept so existing databases still work).
- NOT yet verified against the live API (built from docs.hardcover.app + a mocked server). First real sync may
  reveal a field-name mismatch; the error text from Hardcover is shown in the "Last sync" line.

## Audiobooks and push to Hardcover (step 2d)
- Audiobooks: side table `reading_item_format` (audio flag + total minutes). Tracked in minutes; page-equivalent is
  minutes / 2 (150 wpm). Hardcover editions with `audio_seconds` and no pages are detected on sync. New metric
  `audio_minutes`; the day headline shows e.g. "45 pages (incl. 1h 30m listened)".
- Push: sessions logged here (item page or dashboard card) for books linked to Hardcover are sent via
  `update_user_book_read` (progress is cumulative: current + new, clamped to the book length, `action_at` = the session's
  day). Needs the `write:library` scope. A Want-to-Read book is moved to Currently Reading first; books marked Read on
  Hardcover are skipped. Not pushed: articles, unlinked books, words-only/minutes-only sessions of print books.
- Dedupe: pushed sessions are stored in `reading_hc_push`; when the journal entry Hardcover writes for it shows up it is
  matched (book, read id, pages/seconds) instead of imported again. Failed pushes retry on the next sync.
- Sessions logged before this change are not backfilled to Hardcover.
- Sync button is now always visible (Reading page card and dashboard card); with no token it explains what to do.
- UNVERIFIED against the live API: the push query/mutations (`update_user_book_read`, `update_user_book`) and
  `edition.audio_seconds`. Errors are shown in the message after logging a session.

## Known issues / gotchas
- No login yet (planned step 7). Keep bound to 127.0.0.1 until then.
- `hello` is a throwaway module to prove discovery; delete `app/modules/hello/` once Reading exists.
- Tests ran on Python 3.12 in development; target is 3.13.

## Manual checklist (Hardcover)
- [ ] Token in `.env`, restart, "Sync now" on the Reading page shows a sensible message
- [ ] Statuses, authors, page counts and list tags look right; no duplicates of books you already had
- [ ] Read some pages in Hardcover, sync again: today's card shows the pages
- [ ] Finish a book in Hardcover, sync: it moves to Read and counts as finished that day

## Manual checklist (step 2)
- [ ] Add a book as "Reading now" with total pages; it appears under Reading
- [ ] Log pages from the dashboard card; headline updates, progress bar moves on the book page
- [ ] Log an article by words, then by minutes; check the page-equivalent shown
- [ ] Tags: add on a book and an article, click a chip to filter, edit tags on the item page
- [ ] Mark a book finished; it moves to Read and the day shows "1 finished"
- [ ] Delete a session and an item

## Manual checklist (step 1)
- [ ] `uvicorn ... --factory` starts, `/` loads, `data/dashboard.db` is created
- [ ] Add a note in the Hello card; it updates without a page reload and survives refresh
- [ ] Day picker / arrows show an empty Hello card on other days
- [ ] Dark mode follows the OS; layout is one column on a narrow window

## Next
Step 3: Goals (goal CRUD, progress bars on the dashboard, week/month aggregation).

## Open questions (Reading)
- Are 300 words/page and 2 min/page the right equivalences for you?
- Should "finished" be inferred when logged pages reach `total_pages`?
- Book metadata lookup (ISBN/Open Library) and a rating/review field: later?
