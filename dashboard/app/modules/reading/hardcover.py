"""Minimal read-only Hardcover GraphQL client (https://docs.hardcover.app/).

Needs a personal access token with the scopes read:me, read:library, read:lists, read:journal.
Queries must run server-side (the API refuses browser use), which is how we use it.
Every top-level field in a request costs one request against the rate limit
(free plan: 60/min, burst 10, 5000/day), so we keep requests few and paged.
"""

import re
import time

import httpx

API_URL = "https://api.hardcover.app/v1/graphql"


class HardcoverError(Exception):
    """Anything that stops a sync; the message is safe to show the user."""


class HardcoverScopeError(HardcoverError):
    """The token lacks a scope (for example read:lists)."""


class HardcoverClient:
    def __init__(
        self, token: str, *, transport=None, sleep=time.sleep, url: str = API_URL
    ):
        token = token.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        self._url = url
        self._sleep = sleep
        self._http = httpx.Client(
            transport=transport,
            timeout=30,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "personal-dashboard/0.1 (personal use)",
            },
        )

    def close(self) -> None:
        self._http.close()

    def execute(self, query: str) -> dict:
        resp = None
        for attempt in range(3):
            try:
                resp = self._http.post(self._url, json={"query": query})
            except httpx.HTTPError as e:
                raise HardcoverError(
                    f"Could not reach Hardcover ({type(e).__name__})."
                ) from e
            if resp.status_code == 429 and attempt < 2:
                self._sleep(min(_retry_after(resp), 20))
                continue
            break

        code = resp.status_code
        if code == 401:
            raise HardcoverError(
                "Hardcover rejected the token (invalid or expired). "
                "Create a new one at hardcover.app/account/api."
            )
        if code == 403:
            body = _json(resp)
            if body.get("error") == "insufficient_scope":
                raise HardcoverScopeError(
                    f"The token is missing a scope: {body.get('scope', '?')}."
                )
            raise HardcoverError("Hardcover denied the request (403).")
        if code == 429:
            raise HardcoverError(
                "Hardcover rate limit reached; try again in a few minutes."
            )
        if code >= 400:
            raise HardcoverError(f"Hardcover returned HTTP {code}.")

        payload = _json(resp)
        errors = payload.get("errors")
        if errors:
            first = errors[0] if isinstance(errors, list) else errors
            msg = first.get("message") if isinstance(first, dict) else str(first)
            raise HardcoverError(f"Hardcover rejected the query: {msg}")
        return payload.get("data") or {}


def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _retry_after(resp: httpx.Response) -> float:
    try:
        return max(1.0, float(resp.headers.get("Retry-After", "5")))
    except ValueError:
        return 5.0


# ---------- queries ----------


def fetch_user_id(client: HardcoverClient) -> int:
    me = client.execute("query { me { id username } }").get("me")
    if isinstance(me, list):  # Hasura-style APIs return a list here
        me = me[0] if me else None
    if not me or "id" not in me:
        raise HardcoverError("Hardcover did not return your user id.")
    return int(me["id"])


def fetch_library(
    client: HardcoverClient, user_id: int, page_size: int = 200
) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        data = client.execute(
            f"""query {{
              user_books(where: {{user_id: {{_eq: {int(user_id)}}}}},
                         order_by: {{id: asc}}, limit: {page_size}, offset: {offset}) {{
                id
                status_id
                book {{ id title pages contributions {{ author {{ name }} }} }}
                edition {{ pages }}
                user_book_reads(order_by: {{id: desc}}, limit: 5) {{
                  id started_at finished_at progress_pages
                }}
              }}
            }}"""
        )
        page = data.get("user_books") or []
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += page_size


def fetch_list_memberships(
    client: HardcoverClient, user_id: int
) -> dict[int, list[str]]:
    """{hardcover book id: [list names]} for the user's own lists."""
    lists = (
        client.execute(
            f"query {{ lists(where: {{user_id: {{_eq: {int(user_id)}}}}}) {{ id name }} }}"
        ).get("lists")
        or []
    )
    out: dict[int, list[str]] = {}
    for lst in lists:
        offset = 0
        while True:
            page = (
                client.execute(
                    f"""query {{
                      list_books(where: {{list_id: {{_eq: {int(lst["id"])}}}}},
                                 order_by: {{id: asc}}, limit: 1000, offset: {offset}) {{ book_id }}
                    }}"""
                ).get("list_books")
                or []
            )
            for lb in page:
                out.setdefault(lb["book_id"], []).append(lst["name"])
            if len(page) < 1000:
                break
            offset += 1000
    return out


def fetch_progress_journal(
    client: HardcoverClient, user_id: int, known: set[int], max_pages: int = 50
) -> list[dict]:
    """Newest-first `progress_updated` journal entries (100 per request).

    Ordered by id (creation order), not action_at: an entry logged after the fact
    can carry an old action_at but always gets a new id. Stops as soon as a whole
    page is already known, so routine syncs cost a single request.
    """
    rows: list[dict] = []
    for page_no in range(max_pages):
        page = (
            client.execute(
                f"""query {{
                  reading_journals(
                    where: {{user_id: {{_eq: {int(user_id)}}}, event: {{_eq: "progress_updated"}}}},
                    order_by: {{id: desc}}, limit: 100, offset: {page_no * 100}) {{
                    id event action_at book_id metadata
                  }}
                }}"""
            ).get("reading_journals")
            or []
        )
        rows.extend(page)
        if len(page) < 100 or all(int(r["id"]) in known for r in page):
            break
    return rows


def build_client(settings) -> HardcoverClient:
    """Separate function so tests can swap it out."""
    return HardcoverClient(settings.hardcover_token)


def parse_day(value: str | None) -> str | None:
    """Hardcover dates arrive as 'YYYY-MM-DD' (sometimes with a time part)."""
    if value and re.match(r"\d{4}-\d{2}-\d{2}", value):
        return value[:10]
    return None
