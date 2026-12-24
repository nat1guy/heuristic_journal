# Letterboxd module (add to NOTES.md)

Done: RSS sync ("Sync now"), import of diary.csv / reviews.csv / a saved feed, card, film list, export hook.
Core changes: `SyncResult` in app/contract.py, `letterboxd_username` in app/config.py, .env.example.

Differences from DESIGN.md: extra columns (liked, spoilers), tag and sync-status tables.
No scheduled sync. Rating distribution is on the list page, not the card.

Known limits:
- The sample feed has no tags; tags come from the CSV export (column names not checked against a real export).
- Live fetch from letterboxd.com not tested.
- Deleting an entry on Letterboxd does not delete it here.
- CSV and RSS entries are matched on title, year and watched date.
- "Average rating" reads 0 on days with no rated film, which goals will need to skip.

Check: add username to .env, restart, Sync now, sync again (0 new), open All films, import diary.csv.
