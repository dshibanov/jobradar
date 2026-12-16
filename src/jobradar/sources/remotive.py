"""Remotive public API. Terms: link back and name Remotive; at most 4 requests a day."""
from __future__ import annotations

import re

from ..http import get_json
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text

URL = "https://remotive.com/api/remote-jobs"
MIN_HOURS_BETWEEN_FETCHES = 6


def _salary(text: str):
    """'$170k - $200k' -> (170000, 200000, 'USD', 'annual'); anything unclear -> nothing."""
    m = re.fullmatch(r"\s*\$(\d+)k\s*[-–]\s*\$(\d+)k\s*", text or "")
    if not m:
        return None, None, "", ""
    return int(m[1]) * 1000, int(m[2]) * 1000, "USD", "annual"


def parse(i: dict) -> Job:
    lo, hi, cur, per = _salary(i.get("salary") or "")
    loc = i.get("candidate_required_location") or ""
    return Job(
        source="remotive", source_id=str(i["id"]), title=i.get("title") or "",
        company=i.get("company_name") or "", url=i.get("url") or "",
        description=html_to_text(i.get("description") or ""), location=loc, remote=True,
        countries=regions(loc), salary_min=lo, salary_max=hi, salary_currency=cur,
        salary_period=per, posted_at=i.get("publication_date") or "",
    )


def fetch(fetcher=get_json) -> list[Job]:
    return [parse(i) for i in fetcher(URL).get("jobs") or []]
