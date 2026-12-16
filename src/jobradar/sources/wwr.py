"""We Work Remotely public RSS feed (the newest ~100 postings)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from ..http import get_text
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text

URL = "https://weworkremotely.com/remote-jobs.rss"


def _iso(text: str) -> str:
    try:
        return parsedate_to_datetime(text).isoformat()
    except (TypeError, ValueError):
        return ""


def parse(item: ET.Element) -> Job:
    get = lambda tag: (item.findtext(tag) or "").strip()
    company, sep, title = get("title").partition(": ")
    loc = get("region") or get("country")
    return Job(
        source="wwr", source_id=get("guid") or get("link"), title=title if sep else company,
        company=company if sep else "", url=get("link"),
        description=html_to_text(get("description")), location=loc, remote=True,
        countries=regions(loc), posted_at=_iso(get("pubDate")), expires_at=_iso(get("expires_at")),
    )


def fetch(fetcher=get_text) -> list[Job]:
    return [parse(i) for i in ET.fromstring(fetcher(URL)).iter("item")]
