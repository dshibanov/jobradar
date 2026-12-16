import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobradar import db
from jobradar.scoring import hard_filter, rank, score
from jobradar.sources import himalayas, hn

FIX = Path(__file__).parent / "fixtures"
CFG = {
    "filters": {"require_remote": True, "country": "India", "exclude_title": ["junior"], "currency": "USD", "min_salary": 0},
    "weights": {"reinforcement learning": 5, "bandit": 4, "pytorch": 2},
    "penalties": {"on-site": -5},
}


def himalayas_jobs():
    page = json.loads((FIX / "himalayas_page.json").read_text())
    return himalayas.fetch(max_pages=3, fetcher=lambda url: page)


def test_himalayas_parse_fields():
    jobs = himalayas_jobs()
    assert len(jobs) == 3
    j = jobs[0]
    assert j.company == "Acme" and j.remote is True
    assert j.countries == ["India", "Brazil"]
    assert j.salary_min == 120000 and j.salary_period == "annual"
    assert "bandit" in j.description and "<" not in j.description
    assert j.url == "https://himalayas.app/apply/1"  # applicationLink is kept
    assert j.seniority == "Senior"


def test_himalayas_follows_cursor_and_stops():
    calls = []

    def fake(url):
        calls.append(url)
        return {"jobs": [{"title": "x", "guid": str(len(calls))}], "nextCursor": "c2" if len(calls) == 1 else None}

    assert len(himalayas.fetch(max_pages=5, fetcher=fake)) == 2
    assert len(calls) == 2 and "cursor=c2" in calls[1]


def test_hn_parse():
    tree = json.loads((FIX / "hn_thread.json").read_text())
    jobs = hn.fetch(thread_id="1", fetcher=lambda url: tree)
    assert [j.source_id for j in jobs] == ["101", "103"]  # deleted comment skipped
    a = jobs[0]
    assert a.company == "Acme" and a.remote is True
    assert a.salary_min == 120000 and a.salary_max == 150000
    assert a.url.endswith("item?id=101")


def test_hard_filters_and_ranking():
    jobs = himalayas_jobs()
    assert hard_filter(jobs[1], CFG["filters"]) == "title contains 'junior'"
    assert hard_filter(jobs[2], CFG["filters"]) == "not open to India"
    ranked = rank(jobs, CFG)
    assert [r.job.company for r in ranked] == ["Acme"]
    assert ranked[0].score == 9  # reinforcement learning 5 + bandit 4
    assert "bandit (+4)" in ranked[0].reasons


def test_salary_filter_only_when_currency_matches():
    j = himalayas_jobs()[0]
    f = {"currency": "USD", "min_salary": 200000}
    assert hard_filter(j, f) == "salary below 200000"
    f["currency"] = "EUR"
    assert hard_filter(j, f) is None


def test_penalty_applies():
    tree = json.loads((FIX / "hn_thread.json").read_text())
    office = hn.fetch(thread_id="1", fetcher=lambda url: tree)[1]
    r = score(office, {"filters": {}, "penalties": {"on-site": -5}})
    assert r.score == -5


def test_db_upsert_is_idempotent(tmp_path):
    con = db.connect(str(tmp_path / "t.db"))
    jobs = himalayas_jobs()
    assert db.upsert(con, jobs) == (3, 0)
    assert db.upsert(con, jobs) == (0, 3)
    back = db.all_jobs(con)
    assert len(back) == 3 and back[0].countries in (["India", "Brazil"], [], ["United States"])


def test_himalayas_expiry_parsed():
    assert himalayas_jobs()[0].expires_at.startswith("2025-12-06")
    assert himalayas_jobs()[1].expires_at == ""


def _backdate(con, source_id, days):
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    con.execute("UPDATE jobs SET last_seen=? WHERE source_id=?", (old, source_id))
    con.commit()


def test_prune_removes_expired_and_stale_but_keeps_fresh(tmp_path):
    con = db.connect(str(tmp_path / "p.db"))
    jobs = himalayas_jobs()  # g1 expires in the past (2025), g2/g3 have no expiry
    db.upsert(con, jobs)
    _backdate(con, "g2", 60)  # stale
    expired, stale = db.prune(con, max_age_days=45)
    assert (expired, stale) == (1, 1)
    left = {j.source_id for j in db.all_jobs(con)}
    assert left == {"g3"}


def test_prune_keeps_unexpired(tmp_path):
    con = db.connect(str(tmp_path / "q.db"))
    jobs = himalayas_jobs()
    jobs[0].expires_at = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    db.upsert(con, jobs)
    assert db.prune(con, max_age_days=45) == (0, 0)


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    p = str(tmp_path / "old.db")
    raw = sqlite3.connect(p)
    raw.execute("CREATE TABLE jobs (source TEXT NOT NULL, source_id TEXT NOT NULL, title TEXT, company TEXT, url TEXT,"
                " description TEXT, location TEXT, remote INTEGER, countries TEXT, salary_min REAL, salary_max REAL,"
                " salary_currency TEXT, salary_period TEXT, seniority TEXT, posted_at TEXT,"
                " first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, PRIMARY KEY (source, source_id))")
    raw.commit(); raw.close()
    con = db.connect(p)
    assert db.upsert(con, himalayas_jobs()) == (3, 0)


def test_prune_never_removes_interested_or_applied(tmp_path):
    con = db.connect(str(tmp_path / "k.db"))
    db.upsert(con, himalayas_jobs())  # g1 has a past expiry
    db.set_status(con, "himalayas", "https://himalayas.app/companies/acme/jobs/ml", "applied")
    assert db.prune(con, max_age_days=45) == (0, 0)
    assert len(db.all_jobs(con)) == 3
    db.set_status(con, "himalayas", "https://himalayas.app/companies/acme/jobs/ml", "hidden")
    assert db.prune(con, max_age_days=45) == (1, 0)  # hidden jobs may be pruned


def test_set_status_validation_and_reset(tmp_path):
    con = db.connect(str(tmp_path / "s.db"))
    db.set_status(con, "x", "1", "interested")
    assert db.statuses(con) == {("x", "1"): "interested"}
    db.set_status(con, "x", "1", "new")
    assert db.statuses(con) == {}
    try:
        db.set_status(con, "x", "1", "bogus")
        assert False
    except ValueError:
        pass


def test_himalayas_search_paginates_dedupes_and_sends_country():
    import json
    from jobradar.sources import himalayas
    page = json.loads(Path(__file__).parent.joinpath("fixtures/himalayas_page.json").read_text())
    full = {"jobs": page["jobs"] * 1}
    calls = []

    def fake(url):
        calls.append(url)
        return full

    n = len(page["jobs"])
    jobs = himalayas.fetch_search(["reinforcement learning", "bandit"], country="India", max_pages=3, fetcher=fake, delay=0)
    assert all("country=India" in u and "sort=recent" in u for u in calls)
    assert "q=reinforcement%20learning" in calls[0] and "page=1" in calls[0]
    assert len(jobs) == n                      # same guids across queries collapse
    assert len(calls) == 2 if n < himalayas.PAGE_SIZE else len(calls) >= 2


def test_updater_uses_fetch_queries(monkeypatch, tmp_path):
    from jobradar import updater
    from jobradar.sources import himalayas, hn
    seen = {}
    monkeypatch.setattr(himalayas, "fetch", lambda max_pages=1: [])
    monkeypatch.setattr(himalayas, "fetch_search", lambda q, country="", max_pages=5: seen.update(q=q, c=country, p=max_pages) or [])
    monkeypatch.setattr(hn, "fetch", lambda **k: [])
    monkeypatch.setattr(updater, "SOURCES", {"himalayas": himalayas, "hn": hn})
    cfg = {"fetch": {"queries": ["bandit"], "pages_per_query": 2}, "filters": {"country": "India"}}
    updater.update_all(str(tmp_path / "x.db"), config=cfg, log=lambda m: None)
    assert seen == {"q": ["bandit"], "c": "India", "p": 2}


def test_title_match_counts_more_than_description_match():
    from jobradar.models import Job
    from jobradar.scoring import score
    cfg = {"weights": {"bandit": 5}, "title_bonus": 2}
    in_title = Job(source="x", source_id="1", title="Bandit Engineer", company="c", url="u", description="")
    in_body = Job(source="x", source_id="2", title="Engineer", company="c", url="u", description="we use a bandit")
    assert score(in_title, cfg).score == 10
    assert score(in_body, cfg).score == 5
    assert "title" in score(in_title, cfg).reasons[0]
