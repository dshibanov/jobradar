"""Himalayas public API: https://himalayas.app/docs/remote-jobs-api

No key required. Terms (summary, check the docs): link back to himalayas.app, use the
job's applicationLink, do not pass jobs on to other boards, drop expired jobs.
"""
from __future__ import annotations

from datetime import datetime, timezone
import time
from urllib.parse import quote

from ..http import get_json
from ..models import Job
from ..textutil import html_to_text

BASE = "https://himalayas.app/jobs/api"
SEARCH = BASE + "/search"
PAGE_SIZE = 20  # documented maximum for the browse endpoint

_PERIOD = {"annual": "annual", "monthly": "monthly", "weekly": "weekly", "hourly": "hourly", "fortnightly": "fortnightly"}


def _iso(ts) -> str:
    """Unix seconds to ISO 8601 (UTC), or empty string."""
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return ""


def parse(item: dict) -> Job:
    posted = _iso(item.get("pubDate"))
    expires = _iso(item.get("expiryDate"))
    return Job(
        source="himalayas",
        source_id=str(item.get("guid") or item.get("applicationLink") or item.get("title")),
        title=item.get("title") or "",
        company=item.get("companyName") or "",
        url=item.get("applicationLink") or item.get("guid") or "",
        description=html_to_text(item.get("description") or item.get("excerpt") or ""),
        location=", ".join(item.get("locationRestrictions") or []) or "Worldwide",
        remote=True,
        countries=list(item.get("locationRestrictions") or []),
        salary_min=item.get("minSalary"),
        salary_max=item.get("maxSalary"),
        salary_currency=item.get("currency") or "",
        salary_period=_PERIOD.get((item.get("salaryPeriod") or "").lower(), ""),
        seniority=", ".join(item["seniority"]) if isinstance(item.get("seniority"), list) else (item.get("seniority") or ""),
        posted_at=posted,
        expires_at=expires,
    )


def fetch(max_pages: int = 5, fetcher=get_json) -> list[Job]:
    """Fetch up to max_pages pages (20 jobs each) following the cursor."""
    jobs: list[Job] = []
    cursor = None
    for _ in range(max_pages):
        url = f"{BASE}?limit={PAGE_SIZE}" + (f"&cursor={cursor}" if cursor else "")
        data = fetcher(url)
        items = data.get("jobs") or []
        jobs.extend(parse(i) for i in items)
        cursor = data.get("nextCursor")
        if not cursor or not items:
            break
    return jobs


def fetch_search(queries: list[str], country: str = "", max_pages: int = 5, fetcher=get_json, delay: float = 0.3) -> list[Job]:
    """Run each query against the search endpoint (page=1..max_pages, newest first).

    This reaches jobs far beyond the newest ~200 that `fetch` sees. Results are
    de-duplicated across queries by guid.
    """
    seen: dict[str, Job] = {}
    for q in queries:
        for page in range(1, max_pages + 1):
            url = f"{SEARCH}?q={quote(q)}&sort=recent&page={page}"
            if country:
                url += f"&country={quote(country)}"
            items = fetcher(url).get("jobs") or []
            time.sleep(delay)  # be polite to a free API
            for i in items:
                job = parse(i)
                seen.setdefault(job.source_id, job)
            if len(items) < PAGE_SIZE:
                break
    return list(seen.values())
