"""Remote OK public API. Terms: link back to the Remote OK url and name Remote OK."""
from __future__ import annotations

from ..http import get_json
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text

URL = "https://remoteok.com/api"


def parse(i: dict) -> Job:
    lo, hi = i.get("salary_min") or None, i.get("salary_max") or None
    loc = i.get("location") or ""
    return Job(
        source="remoteok", source_id=str(i["id"]), title=html_to_text(i.get("position") or ""),
        company=html_to_text(i.get("company") or ""), url=i.get("url") or "",
        description=html_to_text(i.get("description") or ""), location=loc, remote=True,
        countries=regions(loc), salary_min=lo, salary_max=hi,
        salary_currency="USD" if lo else "", salary_period="annual" if lo else "",
        posted_at=i.get("date") or "",
    )


def fetch(fetcher=get_json) -> list[Job]:
    # The first element of the response is the legal notice, not a job.
    return [parse(i) for i in fetcher(URL) if i.get("id") and i.get("position")]
