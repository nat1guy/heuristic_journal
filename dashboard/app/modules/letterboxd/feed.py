"""Turns the RSS feed or a CSV export into plain dicts. No database."""

import csv
import io
import re
import xml.etree.ElementTree as ET
from html import unescape

import httpx

NS = "{https://letterboxd.com}"


def fetch(username: str, transport: httpx.BaseTransport | None = None) -> str:
    with httpx.Client(transport=transport, timeout=20, follow_redirects=True) as c:
        r = c.get(
            f"https://letterboxd.com/{username}/rss/",
            headers={"User-Agent": "personal-dashboard"},
        )
        r.raise_for_status()
        return r.text


def _review(html: str) -> str | None:
    lines = []
    for p in re.findall(r"<p>(.*?)</p>", html, re.DOTALL):
        p = re.sub(r"<br\s*/?>", "\n", p)
        text = unescape(re.sub(r"<[^>]+>", "", p)).strip()
        if text and not text.startswith(("Watched on ", "This review may contain")):
            lines.append(text)
    return "\n\n".join(lines) or None


def parse_rss(xml: str) -> list[dict]:
    out = []
    for i in ET.fromstring(xml.encode()).iter("item"):
        title, day = i.findtext(f"{NS}filmTitle"), i.findtext(f"{NS}watchedDate")
        if not title or not day:  # lists and undated reviews
            continue
        year, rating = i.findtext(f"{NS}filmYear"), i.findtext(f"{NS}memberRating")
        desc = i.findtext("description") or ""
        out.append(
            {
                "guid": i.findtext("guid"),
                "day": day,
                "title": title,
                "year": int(year) if year else None,
                "rating": float(rating) if rating else None,
                "rewatch": i.findtext(f"{NS}rewatch") == "Yes",
                "liked": i.findtext(f"{NS}memberLike") == "Yes",
                "spoilers": "This review may contain spoilers" in desc,
                "review_text": _review(desc),
                "letterboxd_url": i.findtext("link") or "",
            }
        )
    return out


def parse_csv(text: str) -> list[dict]:
    """diary.csv or reviews.csv from the Letterboxd data export."""
    out = []
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        day, title = r.get("Watched Date"), r.get("Name")
        if not day or not title:
            continue
        year = int(r["Year"]) if r.get("Year") else None
        row = {
            "guid": f"csv-{day}-{title}-{year}",
            "day": day,
            "title": title,
            "year": year,
            "rating": float(r["Rating"]) if r.get("Rating") else None,
            "rewatch": r.get("Rewatch") == "Yes",
            "letterboxd_url": r.get("Letterboxd URI") or "",
            "tags": [t.strip() for t in (r.get("Tags") or "").split(",") if t.strip()],
        }
        if r.get("Review"):
            row["review_text"] = r["Review"]
        out.append(row)
    return out
