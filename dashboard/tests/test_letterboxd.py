from datetime import date

import httpx
from sqlmodel import Session

from app.config import Settings
from app.main import create_app
from app.modules.letterboxd import feed, service

XML = """<rss xmlns:letterboxd="https://letterboxd.com"><channel><item>
<guid>letterboxd-review-1</guid><link>https://example.com/f</link>
<letterboxd:filmTitle>Parasite</letterboxd:filmTitle>
<letterboxd:filmYear>2019</letterboxd:filmYear>
<letterboxd:watchedDate>2026-08-30</letterboxd:watchedDate>
<letterboxd:memberRating>5.0</letterboxd:memberRating>
<description><![CDATA[<p><img src="x"/></p> <p>Great &amp; tense</p>]]></description>
</item></channel></rss>"""
CSV = "Name,Year,Rating,Rewatch,Tags,Watched Date\nParasite,2019,5,,cinema,2026-08-30\n"


def test_sync_import_and_failure():
    app = create_app(Settings(db_path=":memory:"))
    ok = httpx.MockTransport(lambda r: httpx.Response(200, text=XML))
    bad = httpx.MockTransport(lambda r: httpx.Response(404))
    day = date(2026, 8, 30)
    with Session(app.state.engine) as db:
        from app.db import init_db

        init_db(app.state.engine)
        assert service.run_sync(db, "u", day, ok).ok
        service.run_sync(db, "u", day, ok)
        assert service.store(db, feed.parse_csv(CSV), from_csv=True) == 0
        [row] = service.export_rows(db)
        assert row["tags"] == ["cinema"] and row["review_text"] == "Great & tense"
        assert service.summary(db, day).values == {"films": 1.0, "avg_rating": 5.0}
        assert not service.run_sync(db, "u", day, bad).ok
        assert not service.run_sync(db, "", day).ok
