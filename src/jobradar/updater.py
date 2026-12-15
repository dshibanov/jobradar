from __future__ import annotations

from collections.abc import Callable

from . import db
from .sources import SOURCES


def update_all(
    db_path: str,
    pages: int = 10,
    max_age: int = 45,
    prune: bool = True,
    log: Callable[[str], None] = print,
) -> int:
    """Fetch every source, upsert, optionally prune. Returns the number of failed sources.

    Opens its own connection, so it is safe to call from a worker thread.
    """
    con = db.connect(db_path)
    failed = 0
    try:
        for name, mod in sorted(SOURCES.items()):
            try:
                jobs = mod.fetch(max_pages=pages) if name == "himalayas" else mod.fetch()
            except Exception as exc:  # one broken source must not stop the others
                log(f"{name}: FAILED ({exc})")
                failed += 1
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
