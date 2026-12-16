import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("textual")

from textual.widgets import DataTable, Input  # noqa: E402

from jobradar import db  # noqa: E402
from jobradar.sources import himalayas, hn  # noqa: E402
from jobradar.tui import DetailScreen, JobRadar  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
CONFIG = """
[filters]
require_remote = true
country = "India"
exclude_title = ["junior"]

[weights]
"reinforcement learning" = 5
"bandit" = 4
"pytorch" = 2

[penalties]
"on-site" = -5
"""


def make_env(tmp_path):
    dbp, cfg = str(tmp_path / "t.db"), str(tmp_path / "config.toml")
    Path(cfg).write_text(CONFIG)
    con = db.connect(dbp)
    page = json.loads((FIX / "himalayas_page.json").read_text())
    tree = json.loads((FIX / "hn_thread.json").read_text())
    db.upsert(con, himalayas.fetch(fetcher=lambda u: page))
    db.upsert(con, hn.fetch(thread_id="1", fetcher=lambda u: tree))
    con.close()
    return dbp, cfg


def run(coro):
    return asyncio.run(coro)


def test_lists_ranked_jobs_and_marks_status(tmp_path):
    dbp, cfg = make_env(tmp_path)

    async def scenario():
        app = JobRadar(dbp, cfg)
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#jobs", DataTable)
            # himalayas Acme (+9), hn Acme (+7), hn Beta office (-5, remote unknown passes)
            assert table.row_count == 3
            assert [r.job.company for r in app.shown] == ["Acme", "Acme", "Beta"]
            assert app.shown[0].score == 9
            await pilot.press("i")  # mark first as interested
            assert db.statuses(app.con)[("himalayas", "https://himalayas.app/companies/acme/jobs/ml")] == "interested"
            await pilot.press("down", "h")  # hide the second
            assert table.row_count == 2
            await pilot.press("v")  # show hidden
            assert table.row_count == 3
            await pilot.press("v")
            await pilot.press("n")  # reset current (first row) back to new
            assert ("himalayas", "https://himalayas.app/companies/acme/jobs/ml") not in db.statuses(app.con)

    run(scenario())


def test_search_source_and_min_score_filters(tmp_path):
    dbp, cfg = make_env(tmp_path)

    async def scenario():
        app = JobRadar(dbp, cfg)
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#jobs", DataTable)
            await pilot.press("s")  # first source alphabetically after "all": himalayas
            assert table.row_count == 1 and app.shown[0].job.source == "himalayas"
            await pilot.press("s")  # hn
            assert table.row_count == 2
            await pilot.press("s")  # back to all
            await pilot.press("plus", "plus", "plus", "plus", "plus", "plus", "plus")  # min score 7
            assert table.row_count == 2
            await pilot.press("slash")
            app.query_one("#search", Input).value = "office"
            await pilot.pause()
            assert table.row_count == 0  # office job scores -5, below min score
            await pilot.press("escape")

    run(scenario())


def test_open_calls_browser_and_detail_shows_reasons(tmp_path, monkeypatch):
    dbp, cfg = make_env(tmp_path)
    opened = []
    monkeypatch.setattr("jobradar.tui.webbrowser.open", lambda url: opened.append(url))

    async def scenario():
        app = JobRadar(dbp, cfg)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("o")
            assert opened == ["https://himalayas.app/apply/1"]
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, DetailScreen)
            detail = str(app.screen.query_one("#detail").render())
            assert "bandit (+4)" in detail and "Senior ML Engineer" in detail
            await pilot.press("slash", "s", "u")  # list actions are off in the window
            assert isinstance(app.screen, DetailScreen) and not app.updating
            await pilot.press("h")  # hide from inside: the row goes, the window stays
            assert "status hidden" in str(app.screen.query_one("#detail").render())
            assert app.table.row_count == 2
            await pilot.press("o")
            assert opened[-1] == "https://himalayas.app/apply/1"  # still this job
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, DetailScreen)

    run(scenario())


def test_missing_config_does_not_crash(tmp_path):
    dbp, _ = make_env(tmp_path)

    async def scenario():
        app = JobRadar(dbp, str(tmp_path / "nope.toml"))
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one("#jobs", DataTable).row_count == 5  # nothing filtered

    run(scenario())


def test_theme_cycles_and_config_theme_applies(tmp_path):
    dbp, cfg = make_env(tmp_path)
    Path(cfg).write_text(Path(cfg).read_text() + '\n[ui]\ntheme = "nord"\n')

    async def go():
        app = JobRadar(dbp, cfg)
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            assert app.theme == "nord"
            await pilot.press("T")
            await pilot.pause()
            assert app.theme != "nord"
    asyncio.run(go())


def test_summary_skips_boilerplate():
    from jobradar.summary import summarize
    text = ("Welcome to Acme, founded in 2001 and headquartered in Riyadh with great investors.\n"
            "Position: Data Scientist\n"
            "You will design bandit policies for courier dispatch and evaluate them offline.")
    out = summarize(text, ["bandit"], limit=120)
    assert out.startswith("You will design bandit") and "Welcome" not in out
    assert summarize("", []) == ""


def test_hourly_pay_is_not_shown_in_thousands():
    from jobradar.models import Job
    from jobradar.tui import money
    j = Job(source="x", source_id="1", title="t", company="c", url="u",
            salary_min=80, salary_max=120, salary_currency="USD", salary_period="hourly")
    assert money(j) == "80-120 USD/h"


def test_country_label():
    from jobradar.models import Job
    from jobradar.tui import country_label

    def job(countries, location=""):
        return Job(source="x", source_id="1", title="t", company="c", url="u",
                   countries=countries, location=location)

    assert country_label(job(["Canada", "India", "Spain"]), "India") == "India +2"
    assert country_label(job(["USA"]), "India") == "USA"
    assert country_label(job([], "Worldwide"), "India") == "anywhere"
    assert country_label(job([], "Acme | Engineer | REMOTE"), "India") == "?"
