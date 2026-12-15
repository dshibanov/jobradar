from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from . import db
from .scoring import rank
from .sources import SOURCES


def load_config(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        sys.exit(f"config not found: {path} (copy config.example.toml to config.toml)")
    with p.open("rb") as fh:
        return tomllib.load(fh)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jobradar")
    ap.add_argument("--db", default="jobradar.db")
    ap.add_argument("--config", default="config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="fetch postings from a source into the local database")
    f.add_argument("source", choices=sorted(SOURCES))
    f.add_argument("--pages", type=int, default=5, help="himalayas: max pages of 20")
    f.add_argument("--thread", help="hn: thread id (default: latest 'Who is hiring')")

    u = sub.add_parser("update", help="fetch every source, refresh records, remove outdated ones")
    u.add_argument("--pages", type=int, default=10, help="himalayas: max pages of 20 (default 10)")
    u.add_argument("--max-age", type=int, default=45, help="delete records not seen for this many days (default 45)")
    u.add_argument("--no-prune", action="store_true", help="fetch and refresh only")

    r = sub.add_parser("report", help="print a ranked report")
    r.add_argument("--top", type=int, default=20)

    args = ap.parse_args(argv)
    con = db.connect(args.db)

    if args.cmd == "fetch":
        mod = SOURCES[args.source]
        jobs = mod.fetch(max_pages=args.pages) if args.source == "himalayas" else mod.fetch(thread_id=args.thread)
        new, upd = db.upsert(con, jobs)
        print(f"{args.source}: {len(jobs)} fetched, {new} new, {upd} updated")
        return 0

    if args.cmd == "update":
        failed = 0
        for name, mod in sorted(SOURCES.items()):
            try:
                jobs = mod.fetch(max_pages=args.pages) if name == "himalayas" else mod.fetch()
            except Exception as exc:  # one broken source must not stop the others
                print(f"{name}: FAILED ({exc})")
                failed += 1
                continue
            new, upd = db.upsert(con, jobs)
            print(f"{name}: {len(jobs)} fetched, {new} new, {upd} updated")
        if not args.no_prune:
            expired, stale = db.prune(con, args.max_age)
            print(f"pruned: {expired} expired, {stale} not seen for {args.max_age}+ days")
        total = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        print(f"database: {total} jobs")
        return 1 if failed else 0

    cfg = load_config(args.config)
    ranked = rank(db.all_jobs(con), cfg)
    print(f"{len(ranked)} jobs passed filters; top {min(args.top, len(ranked))}:\n")
    for i, res in enumerate(ranked[: args.top], 1):
        j = res.job
        print(f"{i:>2}. [{res.score:+.0f}] {j.title} — {j.company} ({j.source})")
        print(f"    {j.url}")
        print(f"    {'; '.join(res.reasons) or 'no keyword matches'}")
    return 0
