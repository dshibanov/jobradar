"""Public job boards of single companies (Greenhouse, Lever, Ashby).

Which companies to watch comes from `[companies]` in config.toml.
"""
from __future__ import annotations

import html
from datetime import datetime, timezone

from ..http import get_json
from ..models import Job
from ..regions import regions
from ..textutil import html_to_text


def _remote_and_regions(location: str, workplace: str = "") -> tuple[bool, list[str]]:
    """Company boards list office jobs too: remote only if the posting says so."""
    w = workplace.lower().replace("-", "")
    remote = w == "remote" or (w not in ("hybrid", "onsite") and "remote" in location.lower())
    return remote, regions(location)


def greenhouse_parse(i: dict, token: str) -> Job:
    loc = (i.get("location") or {}).get("name") or ""
    remote, allowed = _remote_and_regions(loc)
    return Job(
        source="greenhouse", source_id=f"{token}:{i['id']}", title=i.get("title") or "",
        company=i.get("company_name") or token, url=i.get("absolute_url") or "",
        description=html_to_text(html.unescape(i.get("content") or "")), location=loc,
        remote=remote, countries=allowed, posted_at=i.get("first_published") or "",
    )


def lever_parse(i: dict, token: str) -> Job:
    cats = i.get("categories") or {}
    loc = ", ".join(cats.get("allLocations") or []) or cats.get("location") or ""
    remote, allowed = _remote_and_regions(loc, i.get("workplaceType") or "")
    ms = i.get("createdAt")
    return Job(
        source="lever", source_id=f"{token}:{i['id']}", title=i.get("text") or "", company=token,
        url=i.get("hostedUrl") or "", description=i.get("descriptionPlain") or "", location=loc,
        remote=remote, countries=allowed,
        posted_at=datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat() if ms else "",
    )


def ashby_parse(i: dict, token: str) -> Job:
    places = [i.get("location") or ""]
    places += [s.get("location") or "" for s in i.get("secondaryLocations") or []]
    loc = ", ".join(p for p in places if p)
    workplace = i.get("workplaceType") or ("Remote" if i.get("isRemote") else "")
    remote, allowed = _remote_and_regions(loc, workplace)
    return Job(
        source="ashby", source_id=f"{token}:{i['id']}", title=i.get("title") or "", company=token,
        url=i.get("jobUrl") or "", description=i.get("descriptionPlain") or "", location=loc,
        remote=remote, countries=allowed, posted_at=i.get("publishedAt") or "",
    )


_BOARDS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true", greenhouse_parse),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", lever_parse),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}", ashby_parse),
}


class Board:
    def __init__(self, kind: str) -> None:
        self.kind = kind

    def fetch(self, companies: list[str] = (), fetcher=get_json, log=print) -> list[Job]:
        url, parse = _BOARDS[self.kind]
        jobs: list[Job] = []
        errors = []
        for token in companies:
            try:
                data = fetcher(url.format(token))
                items = data if isinstance(data, list) else data.get("jobs") or []
                jobs.extend(parse(i, token) for i in items)
            except Exception as exc:  # one wrong company name must not stop the rest
                errors.append(token)
                log(f"{self.kind}/{token}: FAILED ({exc})")
        if errors and len(errors) == len(companies):
            raise RuntimeError(f"every company failed: {', '.join(errors)}")
        return jobs
