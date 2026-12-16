"""Working Nomads public feed."""
from __future__ import annotations

from ..http import get_json
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text

URL = "https://www.workingnomads.com/api/exposed_jobs/"


def parse(i: dict) -> Job:
    loc = i.get("location") or ""
    return Job(
        source="nomads", source_id=i.get("url") or "", title=i.get("title") or "",
        company=i.get("company_name") or "", url=i.get("url") or "",
        description=html_to_text(i.get("description") or ""), location=loc, remote=True,
        countries=regions(loc), posted_at=i.get("pub_date") or "",
    )


def fetch(fetcher=get_json) -> list[Job]:
    return [parse(i) for i in fetcher(URL) if i.get("url")]
