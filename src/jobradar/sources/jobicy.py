"""Jobicy public API: https://jobi.cy/apidocs  Terms: credit Jobicy, apply via the given url."""
from __future__ import annotations

from urllib.parse import quote

from ..http import get_json
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text

BASE = "https://jobicy.com/api/jobs?count=100"
_PERIOD = {"yearly": "annual", "annual": "annual", "monthly": "monthly", "weekly": "weekly", "hourly": "hourly"}


def parse(i: dict) -> Job:
    level = i.get("jobLevel") or ""
    return Job(
        source="jobicy", source_id=str(i["id"]), title=html_to_text(i.get("jobTitle") or ""),
        company=html_to_text(i.get("companyName") or ""), url=i.get("url") or "",
        description=html_to_text(i.get("jobDescription") or i.get("jobExcerpt") or ""),
        location=i.get("jobGeo") or "", remote=True, countries=regions(i.get("jobGeo") or ""),
        salary_min=float(i["salaryMin"]) if i.get("salaryMin") else None,
        salary_max=float(i["salaryMax"]) if i.get("salaryMax") else None,
        salary_currency=i.get("salaryCurrency") or "",
        salary_period=_PERIOD.get((i.get("salaryPeriod") or "").lower(), ""),
        seniority="" if level == "Any" else level,
        posted_at=i.get("pubDate") or "", expires_at=i.get("expiryDate") or "",
    )


def fetch(max_pages: int = 5, fetcher=get_json) -> list[Job]:
    jobs: list[Job] = []
    cursor = ""
    for _ in range(max_pages):
        data = fetcher(BASE + (f"&cursor={quote(cursor)}" if cursor else ""))
        jobs.extend(parse(i) for i in data.get("jobs") or [])
        cursor = data.get("nextCursor") or ""
        if not cursor or not data.get("hasMore"):
            break
    return jobs
