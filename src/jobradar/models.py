from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Job:
    source: str
    source_id: str
    title: str
    company: str
    url: str  # link back to the original posting (kept for attribution)
    description: str = ""  # plain text
    location: str = ""
    remote: bool | None = None  # None = unknown
    countries: list[str] = field(default_factory=list)  # empty = unrestricted/unknown
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""  # "annual", "monthly", ... or ""
    seniority: str = ""
    posted_at: str = ""  # ISO 8601 when known
    expires_at: str = ""  # ISO 8601 when the source says the posting expires
