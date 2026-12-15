"""Hacker News "Ask HN: Who is hiring?" via the public Algolia HN Search API.

https://hn.algolia.com/api . Postings are free text; fields are extracted heuristically.
"""
from __future__ import annotations

import re

from ..http import get_json
from ..models import Job
from ..textutil import html_to_text

SEARCH = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=10"
ITEM = "https://hn.algolia.com/api/v1/items/{id}"
_HIRING = re.compile(r"who is hiring", re.I)
_SALARY = re.compile(r"(?:\$|USD\s?)\s?(\d{2,3})\s?[kK]\b(?:\s?[-–to]+\s?(?:\$|USD\s?)?\s?(\d{2,3})\s?[kK]\b)?")


def latest_thread_id(fetcher=get_json) -> str:
    hits = fetcher(SEARCH).get("hits", [])
    for h in hits:
        if _HIRING.search(h.get("title") or "") and "freelancer" not in (h.get("title") or "").lower():
            return str(h["objectID"])
    raise RuntimeError("no 'Who is hiring' thread found")


def parse_comment(c: dict) -> Job | None:
    raw = c.get("text")
    if not raw or c.get("author") is None:
        return None
    text = html_to_text(raw)
    first = text.split("\n", 1)[0]
    parts = [p.strip() for p in first.split("|")]
    company = parts[0][:80] if parts else ""
    title = " | ".join(parts[1:3]) if len(parts) > 1 else first
    low = text.lower()
    remote = True if "remote" in low else None
    sal_min = sal_max = None
    m = _SALARY.search(text)
    if m:
        sal_min = float(m.group(1)) * 1000
        sal_max = float(m.group(2)) * 1000 if m.group(2) else None
    return Job(
        source="hn",
        source_id=str(c["id"]),
        title=title[:160] or first[:160],
        company=company,
        url=f"https://news.ycombinator.com/item?id={c['id']}",
        description=text,
        location=first[:160],
        remote=remote,
        salary_min=sal_min,
        salary_max=sal_max,
        salary_currency="USD" if sal_min else "",
        salary_period="annual" if sal_min else "",
        posted_at=c.get("created_at") or "",
    )


def fetch(thread_id: str | None = None, fetcher=get_json) -> list[Job]:
    tid = thread_id or latest_thread_id(fetcher)
    tree = fetcher(ITEM.format(id=tid))
    jobs = []
    for child in tree.get("children", []):  # top-level comments are the postings
        job = parse_comment(child)
        if job:
            jobs.append(job)
    return jobs
