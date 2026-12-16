"""Offline tests for the adapters added after Himalayas and HN. No network."""
from jobradar import db, updater
from jobradar.models import Job
from jobradar.regions import open_to, regions
from jobradar.scoring import rank
from jobradar.sources import SOURCES, ats, jobicy, nomads, remoteok, remotive, wwr


def test_regions_and_country_match():
    assert regions("Anywhere in the World") == []
    assert regions("Remote") == []
    assert not open_to("India", regions("USA, Canada, USA timezones"))
    assert not open_to("India", regions("Remote - US"))
    assert open_to("India", regions("APAC"))
    assert open_to("India", regions("Europe, India"))


def test_jobicy_follows_cursor_and_reads_salary():
    item = {"id": 1, "jobTitle": "ML &amp; RL Engineer", "companyName": "A", "url": "u", "jobGeo": "APAC",
            "salaryMin": "100000", "salaryMax": "120000", "salaryCurrency": "USD", "salaryPeriod": "yearly"}
    pages = [{"jobs": [item], "nextCursor": "c1", "hasMore": True}, {"jobs": [{**item, "id": 2}], "hasMore": False}]
    jobs = jobicy.fetch(fetcher=lambda url: pages.pop(0))
    assert [j.source_id for j in jobs] == ["1", "2"]
    assert jobs[0].title == "ML & RL Engineer" and jobs[0].salary_period == "annual"


def test_remotive_remoteok_nomads_parse():
    r = remotive.fetch(fetcher=lambda u: {"jobs": [{"id": 5, "title": "T", "company_name": "C", "url": "u",
                                                    "salary": "$170k - $200k", "candidate_required_location": "USA"}]})[0]
    assert (r.salary_min, r.salary_max, r.countries) == (170000, 200000, ["USA"])
    assert remotive._salary("competitive")[0] is None
    ok = remoteok.fetch(fetcher=lambda u: [{"legal": "..."}, {"id": "9", "position": "P", "company": "C",
                                                             "salary_min": 0, "location": "Asia"}])
    assert len(ok) == 1 and ok[0].salary_min is None and open_to("India", ok[0].countries)
    n = nomads.fetch(fetcher=lambda u: [{"url": "u", "title": "T", "company_name": "C", "location": "Latin America"}])[0]
    assert not open_to("India", n.countries)


def test_wwr_rss():
    xml = ("<rss><channel><item><title>Acme: RL Engineer</title><region>Anywhere in the World</region>"
           "<link>https://x/1</link><guid>g1</guid><pubDate>Wed, 16 Dec 2026 09:40:00 +0000</pubDate>"
           "<description>&lt;p&gt;bandits&lt;/p&gt;</description></item></channel></rss>")
    j = wwr.fetch(fetcher=lambda u: xml)[0]
    assert (j.company, j.title, j.countries, j.description) == ("Acme", "RL Engineer", [], "bandits")
    assert j.posted_at.startswith("2026-12-16")


def test_company_boards_office_jobs_are_not_remote():
    gh = ats.greenhouse_parse({"id": 1, "title": "T", "location": {"name": "San Francisco, CA"},
                               "content": "&lt;p&gt;hi&lt;/p&gt;"}, "acme")
    assert gh.remote is False and gh.description == "hi" and gh.source_id == "acme:1"
    lv = ats.lever_parse({"id": "2", "text": "T", "categories": {"location": "Remote - India"}}, "acme")
    assert lv.remote and open_to("India", lv.countries)
    ash = ats.ashby_parse({"id": "3", "title": "T", "location": "Remote", "isRemote": True,
                           "workplaceType": "Hybrid"}, "acme")
    assert ash.remote is False


def test_one_bad_company_does_not_stop_the_rest():
    def fake(url):
        if "bad" in url:
            raise OSError("404")
        return {"jobs": [{"id": 1, "title": "T"}]}
    logs = []
    assert len(ats.Board("greenhouse").fetch(["bad", "good"], fetcher=fake, log=logs.append)) == 1
    assert "bad" in logs[0]


def test_rate_limited_source_is_skipped_the_second_time(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(remotive, "fetch", lambda: calls.append(1) or [])
    con = db.connect(str(tmp_path / "x.db"))
    updater.fetch_source(con, "remotive", 1, {}, log=lambda m: None)
    assert updater.fetch_source(con, "remotive", 1, {}, log=lambda m: None) is None
    assert len(calls) == 1 and "remotive" in SOURCES


def test_same_opening_on_two_boards_appears_once():
    a = Job(source="a", source_id="1", title="ML Engineer", company="Acme", url="u")
    b = Job(source="b", source_id="2", title="ML  engineer", company="ACME", url="v")
    assert len(rank([a, b], {})) == 1


def test_deep_queries_get_their_own_page_limit(monkeypatch, tmp_path):
    from jobradar.sources import himalayas
    calls = []
    monkeypatch.setattr(himalayas, "fetch", lambda max_pages=1: [])
    monkeypatch.setattr(himalayas, "fetch_search",
                        lambda q, country="", max_pages=5: calls.append((q, max_pages)) or [])
    con = db.connect(str(tmp_path / "x.db"))
    cfg = {"fetch": {"deep_queries": ["micro1"], "deep_pages": 40}}
    updater.fetch_source(con, "himalayas", 1, cfg)
    assert calls == [(["micro1"], 40)]
