from __future__ import annotations

from collections.abc import Callable

from . import db
from .sources import SOURCES


def fetch_source(con, name, pages, config, log=print) -> list | None:
    """Jobs from one source, or None if it was skipped to respect its rate limit."""
    mod = SOURCES[name]
    wait = getattr(mod, "MIN_HOURS_BETWEEN_FETCHES", 0)
    if wait and db.hours_since_fetch(con, name) < wait:
        log(f"{name}: skipped (fetched less than {wait}h ago, its API limits requests)")
        return None
    if wait:
        db.record_fetch(con, name)  # before the call: a failed request still counts
    if name in ("greenhouse", "lever", "ashby"):
        jobs = mod.fetch(config.get("companies", {}).get(name, []), log=log)
    elif name == "himalayas":
        jobs = mod.fetch(max_pages=pages)  # newest jobs, whatever they are
        fc = config.get("fetch", {})
        if fc.get("queries"):
            country = fc.get("country", config.get("filters", {}).get("country", ""))
            jobs += mod.fetch_search(fc["queries"], country=country, max_pages=fc.get("pages_per_query", 5))
        if fc.get("deep_queries"):  # e.g. a company whose every opening you want
            country = fc.get("country", config.get("filters", {}).get("country", ""))
            jobs += mod.fetch_search(fc["deep_queries"], country=country, max_pages=fc.get("deep_pages", 50))
    else:
        jobs = mod.fetch()
    return list({j.source_id: j for j in jobs}.values())


def update_all(
    db_path: str,
    pages: int = 10,
    max_age: int = 45,
    prune: bool = True,
    log: Callable[[str], None] = print,
    config: dict | None = None,
) -> int:
    """Fetch every source, upsert, optionally prune. Returns the number of failed sources.

    Opens its own connection, so it is safe to call from a worker thread.
    """
    con = db.connect(db_path)
    failed = 0
    try:
        for name in sorted(SOURCES):
            try:
                jobs = fetch_source(con, name, pages, config or {}, log)
            except Exception as exc:  # one broken source must not stop the others
                log(f"{name}: FAILED ({exc})")
                failed += 1
                continue
            if jobs is None:
                continue
            new, upd = db.upsert(con, jobs)
            log(f"{name}: {len(jobs)} fetched, {new} new, {upd} updated")
        if prune:
            expired, stale = db.prune(con, max_age)
            log(f"pruned: {expired} expired, {stale} not seen for {max_age}+ days")
        total = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        log(f"database: {total} jobs")
    finally:
        con.close()
    return failed
