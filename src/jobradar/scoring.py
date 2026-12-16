from __future__ import annotations

from dataclasses import dataclass, field

from .models import Job
from .regions import open_to

_ANNUAL_FACTOR = {"annual": 1, "monthly": 12, "weekly": 52, "fortnightly": 26}


@dataclass
class Result:
    job: Job
    passed: bool
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


def hard_filter(job: Job, f: dict) -> str | None:
    """Return a rejection reason, or None if the job passes the hard filters."""
    if f.get("require_remote", False) and job.remote is False:
        return "not remote"
    country = (f.get("country") or "").strip().lower()
    if country and not open_to(country, job.countries):
        return f"not open to {f['country']}"
    title = job.title.lower()
    for bad in f.get("exclude_title", []):
        if bad.lower() in title:
            return f"title contains '{bad}'"
    min_salary = f.get("min_salary", 0)
    if (
        min_salary
        and job.salary_min
        and job.salary_currency == f.get("currency", "USD")
        and job.salary_period in _ANNUAL_FACTOR
    ):
        top = (job.salary_max or job.salary_min) * _ANNUAL_FACTOR[job.salary_period]
        if top < min_salary:
            return f"salary below {min_salary}"
    return None


def score(job: Job, cfg: dict) -> Result:
    why = hard_filter(job, cfg.get("filters", {}))
    if why:
        return Result(job, False, 0.0, [why])
    title = job.title.lower()
    haystack = f"{title}\n{job.description}".lower()
    bonus = float(cfg.get("title_bonus", 2))  # a keyword in the title counts this many times
    total = 0.0
    reasons = []
    for table in ("weights", "penalties"):
        for kw, w in cfg.get(table, {}).items():
            k = kw.lower()
            if k in haystack:
                in_title = k in title and table == "weights"  # penalties are not amplified
                pts = w * bonus if in_title else w
                total += pts
                reasons.append(f"{kw} ({pts:+g}{', title' if in_title else ''})")
    if job.remote is None:
        reasons.append("remote unknown")
    return Result(job, True, total, reasons)


def rank(jobs: list[Job], cfg: dict) -> list[Result]:
    results = [score(j, cfg) for j in jobs]
    ordered = sorted(
        (r for r in results if r.passed),
        key=lambda r: (-r.score, r.job.source, r.job.source_id),
    )
    # The same opening is often listed on several boards: keep one.
    unique: dict[tuple[str, str], Result] = {}
    for r in ordered:
        key = (_norm(r.job.title), _norm(r.job.company))
        unique.setdefault(key if all(key) else (r.job.source, r.job.source_id), r)
    return list(unique.values())


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())
