"""Terminal interface for jobradar (Textual). Run with: jobradar tui"""
from __future__ import annotations

import tomllib
import webbrowser
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import DataTable, Footer, Input, Static

from . import db
from .scoring import Result, rank
from .updater import update_all

STATUS_MARK = {"new": " ", "interested": "★", "applied": "✓", "rejected": "✗", "hidden": "–"}
HIDDEN = ("rejected", "hidden")
DESC_LIMIT = 6000


def money(job) -> str:
    if not job.salary_min:
        return ""
    lo = f"{job.salary_min / 1000:.0f}"
    hi = f"-{job.salary_max / 1000:.0f}" if job.salary_max and job.salary_max != job.salary_min else ""
    per = {"annual": "", "monthly": "/mo", "weekly": "/wk", "hourly": "/h"}.get(job.salary_period, "")
    return f"{lo}{hi}k {job.salary_currency}{per}".strip()


class JobRadar(App):
    TITLE = "jobradar"
    CSS = """
    #statusline { height: 1; padding: 0 1; background: $boost; color: $text-muted; }
    #jobs { width: 62%; }
    #detail-wrap { width: 38%; border-left: tall $primary; padding: 0 1; }
    """
    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("i", "mark('interested')", "Interested"),
        Binding("a", "mark('applied')", "Applied"),
        Binding("x", "mark('rejected')", "Reject"),
        Binding("h", "mark('hidden')", "Hide"),
        Binding("n", "mark('new')", "Reset"),
        Binding("o", "open_url", "Open"),
        Binding("s", "cycle_source", "Source"),
        Binding("plus,equals_sign", "min_score(1)", "Min+", show=False),
        Binding("minus", "min_score(-1)", "Min-", show=False),
        Binding("v", "toggle_hidden", "Show hidden"),
        Binding("t", "toggle_sort", "Sort"),
        Binding("r", "reload", "Rescore"),
        Binding("u", "update", "Update"),
        Binding("T", "cycle_theme", "Theme"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, db_path: str, config_path: str) -> None:
        super().__init__()
        self.db_path = db_path
        self.config_path = config_path
        self.con = db.connect(db_path)
        self.cfg: dict = {}
        self.results: list[Result] = []
        self.statuses: dict[tuple[str, str], str] = {}
        self.shown: list[Result] = []
        self.source_names = ["all"]  # filled from the data
        self.source_idx = 0
        self.min_score = -999
        self.show_hidden = False
        self.sort_by = "score"
        self.search_text = ""
        self.updating = False

    # ---- layout ----
    def compose(self) -> ComposeResult:
        yield Input(placeholder="search title / company / text   (/ to focus, Enter to leave)", id="search")
        yield Static(id="statusline")
        with Horizontal():
            yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="detail-wrap"):
                yield Static(id="detail")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#jobs", DataTable)
        table.add_columns("Score", "St", "Title", "Company", "Src", "Salary")
        table.focus()
        self.reload_data()

    def on_unmount(self) -> None:
        self.con.close()

    # ---- data ----
    def load_config(self) -> str:
        p = Path(self.config_path)
        if not p.exists():
            self.cfg = {}
            return f"no config at {self.config_path}: nothing is filtered or weighted"
        try:
            with p.open("rb") as fh:
                self.cfg = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            return f"config error, keeping the previous one: {exc}"
        theme = self.cfg.get("ui", {}).get("theme")
        if theme and theme != self.theme:
            if theme in self.available_themes:
                self.theme = theme
            else:
                return f"unknown theme {theme!r}; press T to cycle through the available ones"
        return ""

    def reload_data(self) -> None:
        warning = self.load_config()
        current = self.source_names[self.source_idx]
        self.results = rank(db.all_jobs(self.con), self.cfg)
        self.source_names = ["all", *sorted({r.job.source for r in self.results})]
        self.source_idx = self.source_names.index(current) if current in self.source_names else 0
        self.statuses = db.statuses(self.con)
        self.refresh_table()
        if warning:
            self.notify(warning, severity="warning", timeout=8)

    def status_of(self, res: Result) -> str:
        return self.statuses.get((res.job.source, res.job.source_id), "new")

    def is_visible(self, res: Result) -> bool:
        j = res.job
        if not self.show_hidden and self.status_of(res) in HIDDEN:
            return False
        src = self.source_names[self.source_idx]
        if src != "all" and j.source != src:
            return False
        if res.score < self.min_score:
            return False
        if self.search_text:
            blob = f"{j.title}\n{j.company}\n{j.description}".lower()
            if self.search_text.lower() not in blob:
                return False
        return True

    def refresh_table(self) -> None:
        table = self.query_one("#jobs", DataTable)
        current = self.current()
        keep = (current.job.source, current.job.source_id) if current else None
        rows = [r for r in self.results if self.is_visible(r)]
        if self.sort_by == "date":
            rows.sort(key=lambda r: r.job.posted_at, reverse=True)
        self.shown = rows
        table.clear()
        cursor_row = 0
        for i, r in enumerate(rows):
            j = r.job
            table.add_row(
                f"{r.score:+.0f}", STATUS_MARK[self.status_of(r)], j.title[:60], j.company[:24], j.source, money(j),
                key=str(i),
            )
            if keep == (j.source, j.source_id):
                cursor_row = i
        if rows:
            table.move_cursor(row=cursor_row)
        self.query_one("#statusline", Static).update(
            f"{len(rows)} shown / {len(self.results)} passed · source {self.source_names[self.source_idx]}"
            f" · min score {'any' if self.min_score == -999 else self.min_score}"
            f" · sort {self.sort_by}{' · +hidden' if self.show_hidden else ''}"
        )
        self.show_detail()

    def current(self) -> Result | None:
        table = self.query_one("#jobs", DataTable)
        if not self.shown or table.row_count == 0:
            return None
        idx = table.cursor_row
        return self.shown[idx] if 0 <= idx < len(self.shown) else None

    def show_detail(self) -> None:
        pane = self.query_one("#detail", Static)
        res = self.current()
        if res is None:
            pane.update("No jobs match the current filters.")
            return
        j = res.job
        t = Text()
        t.append(f"{j.title}\n", style="bold")
        t.append(f"{j.company} · {j.source}\n", style="dim")
        t.append(f"score {res.score:+.0f} · status {self.status_of(res)}\n")
        if res.reasons:
            t.append("why: " + "; ".join(res.reasons) + "\n", style="green")
        for label, val in (("salary", money(j)), ("location", j.location), ("seniority", j.seniority),
                           ("posted", j.posted_at[:10]), ("expires", j.expires_at[:10])):
            if val:
                t.append(f"{label}: {val}\n")
        t.append(f"{j.url}\n\n", style="underline blue")
        body = j.description
        t.append(body[:DESC_LIMIT] + ("\n…" if len(body) > DESC_LIMIT else ""))
        pane.update(t)
        self.query_one("#detail-wrap", VerticalScroll).scroll_home(animate=False)

    # ---- events ----
    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_detail()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self.search_text = event.value.strip()
            self.refresh_table()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.query_one("#jobs", DataTable).focus()

    # ---- actions ----
    def action_focus_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_mark(self, status: str) -> None:
        res = self.current()
        if res is None:
            return
        db.set_status(self.con, res.job.source, res.job.source_id, status)
        self.statuses = db.statuses(self.con)
        self.refresh_table()
        self.notify(f"{res.job.title[:40]}: {status}", timeout=2)

    def action_open_url(self) -> None:
        res = self.current()
        if res and res.job.url:
            webbrowser.open(res.job.url)

    def action_cycle_source(self) -> None:
        self.source_idx = (self.source_idx + 1) % len(self.source_names)
        self.refresh_table()

    def action_min_score(self, delta: int) -> None:
        base = 0 if self.min_score == -999 else self.min_score
        self.min_score = base + delta
        self.refresh_table()

    def action_toggle_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self.refresh_table()

    def action_toggle_sort(self) -> None:
        self.sort_by = "date" if self.sort_by == "score" else "score"
        self.refresh_table()

    def action_reload(self) -> None:
        self.reload_data()
        self.notify("config reloaded, jobs rescored", timeout=2)

    def action_cycle_theme(self) -> None:
        names = sorted(self.available_themes)
        self.theme = names[(names.index(self.theme) + 1) % len(names)]
        self.notify(f"theme: {self.theme}  (set [ui] theme = \"{self.theme}\" in config.toml to keep it)", timeout=4)

    def action_update(self) -> None:
        if self.updating:
            self.notify("update already running")
            return
        self.updating = True
        self.notify("updating from all sources…", timeout=3)
        self.run_update()

    @work(thread=True, exclusive=True)
    def run_update(self) -> None:
        lines: list[str] = []
        try:
            failed = update_all(self.db_path, log=lines.append, config=self.cfg)
        except Exception as exc:
            lines.append(f"update failed: {exc}")
            failed = 1
        self.call_from_thread(self.finish_update, lines, failed)

    def finish_update(self, lines: list[str], failed: int) -> None:
        self.updating = False
        self.reload_data()
        self.notify("\n".join(lines), severity="warning" if failed else "information", timeout=10)


def run(db_path: str, config_path: str) -> None:
    JobRadar(db_path, config_path).run()
