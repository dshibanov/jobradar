from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from .models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  title TEXT, company TEXT, url TEXT,
  description TEXT, location TEXT,
  remote INTEGER,
  countries TEXT,
  salary_min REAL, salary_max REAL, salary_currency TEXT, salary_period TEXT,
  seniority TEXT, posted_at TEXT, expires_at TEXT,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  PRIMARY KEY (source, source_id)
);
CREATE TABLE IF NOT EXISTS status (
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  status TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (source, source_id)
);
"""

STATUSES = ("new", "interested", "applied", "rejected", "hidden")
KEEP = ("interested", "applied")  # never pruned: they are your own record


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(jobs)")}
    if "expires_at" not in cols:  # migrate databases created by an earlier version
        con.execute("ALTER TABLE jobs ADD COLUMN expires_at TEXT")
    return con


def upsert(con: sqlite3.Connection, jobs: list[Job]) -> tuple[int, int]:
    """Insert or refresh jobs. Returns (new, updated)."""
    now = datetime.now(timezone.utc).isoformat()
    new = upd = 0
    for j in jobs:
        exists = con.execute("SELECT 1 FROM jobs WHERE source=? AND source_id=?", (j.source, j.source_id)).fetchone()
        vals = (
            j.title, j.company, j.url, j.description, j.location,
            None if j.remote is None else int(j.remote),
            json.dumps(j.countries),
            j.salary_min, j.salary_max, j.salary_currency, j.salary_period,
            j.seniority, j.posted_at, j.expires_at,
        )
        if exists:
            con.execute(
                """UPDATE jobs SET title=?, company=?, url=?, description=?, location=?, remote=?, countries=?,
                   salary_min=?, salary_max=?, salary_currency=?, salary_period=?, seniority=?, posted_at=?, expires_at=?,
                   last_seen=? WHERE source=? AND source_id=?""",
                (*vals, now, j.source, j.source_id),
            )
            upd += 1
        else:
            con.execute(
                """INSERT INTO jobs (title, company, url, description, location, remote, countries,
                   salary_min, salary_max, salary_currency, salary_period, seniority, posted_at, expires_at,
                   source, source_id, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (*vals, j.source, j.source_id, now, now),
            )
            new += 1
    con.commit()
    return new, upd


def all_jobs(con: sqlite3.Connection) -> list[Job]:
    out = []
    for r in con.execute("SELECT * FROM jobs"):
        out.append(Job(
            source=r["source"], source_id=r["source_id"], title=r["title"] or "", company=r["company"] or "",
            url=r["url"] or "", description=r["description"] or "", location=r["location"] or "",
            remote=None if r["remote"] is None else bool(r["remote"]),
            countries=json.loads(r["countries"] or "[]"),
            salary_min=r["salary_min"], salary_max=r["salary_max"],
            salary_currency=r["salary_currency"] or "", salary_period=r["salary_period"] or "",
            seniority=r["seniority"] or "", posted_at=r["posted_at"] or "",
            expires_at=r["expires_at"] or "",
        ))
    return out


def prune(con: sqlite3.Connection, max_age_days: int = 45, now: datetime | None = None) -> tuple[int, int]:
    """Delete outdated records. Returns (expired, stale).

    expired: the source gave an expiry time and it has passed.
    stale: not seen in any fetch for max_age_days (the posting probably disappeared).
    Jobs you marked interested or applied are never pruned.
    """
    now = now or datetime.now(timezone.utc)
    keep = "AND NOT EXISTS (SELECT 1 FROM status s WHERE s.source=jobs.source AND s.source_id=jobs.source_id AND s.status IN ('interested','applied'))"
    expired = con.execute(
        "DELETE FROM jobs WHERE expires_at IS NOT NULL AND expires_at != '' AND expires_at < ? " + keep,
        (now.isoformat(),),
    ).rowcount
    cutoff = (now - timedelta(days=max_age_days)).isoformat()
    stale = con.execute("DELETE FROM jobs WHERE last_seen < ? " + keep, (cutoff,)).rowcount
    con.commit()
    return expired, stale


def set_status(con: sqlite3.Connection, source: str, source_id: str, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    if status == "new":
        con.execute("DELETE FROM status WHERE source=? AND source_id=?", (source, source_id))
    else:
        con.execute(
            "INSERT INTO status (source, source_id, status, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(source, source_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at",
            (source, source_id, status, datetime.now(timezone.utc).isoformat()),
        )
    con.commit()


def statuses(con: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {(r["source"], r["source_id"]): r["status"] for r in con.execute("SELECT * FROM status")}


def hours_since_fetch(con, source: str) -> float:
    """Hours since the last recorded fetch of a rate-limited source (inf if never)."""
    con.execute("CREATE TABLE IF NOT EXISTS fetches (source TEXT PRIMARY KEY, at REAL NOT NULL)")
    row = con.execute("SELECT at FROM fetches WHERE source = ?", (source,)).fetchone()
    return (time.time() - row[0]) / 3600 if row else float("inf")


def record_fetch(con, source: str) -> None:
    con.execute("INSERT OR REPLACE INTO fetches (source, at) VALUES (?, ?)", (source, time.time()))
    con.commit()
