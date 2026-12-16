"""Terminal interface for jobradar (Textual). Run with: jobradar tui"""
from __future__ import annotations

import textwrap
import tomllib
import webbrowser
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Input, Static

from . import db
from .regions import open_to
from .scoring import Result, rank
from .summary import summarize
from .updater import update_all

STATUS_MARK = {"new": " ", "interested": "★", "applied": "✓", "rejected": "✗", "hidden": "–"}
HIDDEN = ("rejected", "hidden")
DESC_LIMIT = 6000


def money(job) -> str:
    if not job.salary_min:
        return ""
    # thousands for yearly-sized figures, plain numbers for hourly rates and the like
    unit, k = (1000, "k") if job.salary_min >= 1000 else (1, "")
    lo = f"{job.salary_min / unit:.0f}"
    hi = f"-{job.salary_max / unit:.0f}" if job.salary_max and job.salary_max != job.salary_min else ""
    per = {"annual": "", "monthly": "/mo", "weekly": "/wk", "hourly": "/h"}.get(job.salary_period, "")
    return f"{lo}{hi}{k} {job.salary_currency}{per}".strip()


def country_label(job, mine: str = "") -> str:
    """Where the posting is open to; "?" when it does not say."""
    if job.countries:
        names = sorted(job.countries, key=lambda c: not open_to(mine, [c]) if mine else False)
        more = f" +{len(names) - 1}" if len(names) > 1 else ""
        return textwrap.shorten(names[0], 14, placeholder="…") + more
    loc = job.location.lower()
    return "anywhere" if any(w in loc for w in ("anywhere", "worldwide", "global")) else "?"


def detail_text(res: Result, status: str) -> Text:
    j = res.job
    t = Text()
    t.append(f"{j.title}\n", style="bold")
    t.append(f"{j.company} · {j.source}\n", style="dim")
    t.append(f"score {res.score:+.0f} · status {status}\n")
    if res.reasons:
        t.append("why: " + "; ".join(res.reasons) + "\n", style="green")
    for label, val in (("salary", money(j)), ("location", j.location), ("seniority", j.seniority),
                       ("posted", j.posted_at[:10]), ("expires", j.expires_at[:10])):
        if val:
            t.append(f"{label}: {val}\n")
    t.append(f"{j.url}\n\n", style="underline blue")
    t.append(j.description[:DESC_LIMIT] + ("\n…" if len(j.description) > DESC_LIMIT else ""))
    return t


class DetailScreen(ModalScreen):
    """The full vacancy, in a window over the table."""

    # A modal window does not get the app's key bindings, so the job keys are repeated here.
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("q", "dismiss", "Back", show=False),
        Binding("i", "app.mark('interested')", "Interested"),
        Binding("a", "app.mark('applied')", "Applied"),
        Binding("x", "app.mark('rejected')", "Reject"),
        Binding("h", "app.mark('hidden')", "Hide"),
        Binding("n", "app.mark('new')", "Reset"),
        Binding("o", "app.open_url", "Open in browser"),
    ]
    CSS = """
    DetailScreen { align: center middle; }
    #detail-wrap { width: 90%; height: 90%; border: round $primary; background: $surface; padding: 1 2; }
    """

    def __init__(self, res: Result, status: str) -> None:
        super().__init__()
        self.res = res
        self.status = status

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="detail-wrap"):
            yield Static(detail_text(self.res, self.status), id="detail")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#detail-wrap").focus()

    def show_status(self, status: str) -> None:
        self.status = status
        self.query_one("#detail", Static).update(detail_text(self.res, status))


class JobRadar(App):
    TITLE = "jobradar"
    CSS = """
    #statusline { height: 1; padding: 0 1; background: $boost; color: $text-muted; }
    #jobs { height: 1fr; }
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
        self.summaries: dict[tuple[str, str], str] = {}

    # ---- layout ----
    def compose(self) -> ComposeResult:
        yield Input(placeholder="search title / company / text   (/ to focus, Enter to leave)", id="search")
        yield Static(id="statusline")
        yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        # kept as attributes: the detail window is a separate screen
        self.table = self.query_one("#jobs", DataTable)
        self.statusline = self.query_one("#statusline", Static)
        self.table.focus()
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
        self.summaries = {}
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

    def summary_of(self, res: Result) -> str:
        key = (res.job.source, res.job.source_id)
        if key not in self.summaries:
            self.summaries[key] = summarize(res.job.description, self.cfg.get("weights", {}), limit=220)
        return self.summaries[key]

    def refresh_table(self) -> None:
        table = self.table
        current = self.selected()
        keep = (current.job.source, current.job.source_id) if current else None
        rows = [r for r in self.results if self.is_visible(r)]
        if self.sort_by == "date":
            rows.sort(key=lambda r: r.job.posted_at, reverse=True)
        self.shown = rows

        mine = self.cfg.get("filters", {}).get("country", "")
        cells = [
            (f"{r.score:+.0f}", STATUS_MARK[self.status_of(r)], textwrap.shorten(r.job.title, 36, placeholder="…"),
             r.job.company[:16], country_label(r.job, mine), money(r.job), r.job.source)
            for r in rows
        ]
        heads = ("Score", "St", "Title", "Company", "Country", "Salary", "Src")
        widths = [max([len(h), *(len(c[i]) for c in cells)]) for i, h in enumerate(heads)]
        # the description takes what is left of the screen (2 cells of padding per column)
        desc_width = max(30, self.size.width - sum(widths) - 2 * (len(heads) + 1) - 2)

        table.clear(columns=True)
        for head, width in zip(heads, widths):
            table.add_column(head, width=width)
        table.add_column("Description", width=desc_width)
        cursor_row = 0
        for i, (r, c) in enumerate(zip(rows, cells)):
            desc = textwrap.wrap(self.summary_of(r), desc_width, max_lines=2, placeholder="…")
            table.add_row(*(Text(v) for v in c), Text("\n".join(desc)), height=2, key=str(i))
            if keep == (r.job.source, r.job.source_id):
                cursor_row = i
        if rows:
            table.move_cursor(row=cursor_row)
        self.statusline.update(
            f"{len(rows)} shown / {len(self.results)} passed · source {self.source_names[self.source_idx]}"
            f" · min score {'any' if self.min_score == -999 else self.min_score}"
            f" · sort {self.sort_by}{' · +hidden' if self.show_hidden else ''} · Enter: details"
        )

    def selected(self) -> Result | None:
        """The row under the cursor."""
        if not self.shown or self.table.row_count == 0:
            return None
        idx = self.table.cursor_row
        return self.shown[idx] if 0 <= idx < len(self.shown) else None

    def current(self) -> Result | None:
        """The job that actions apply to: the open window's, else the selected row."""
        return self.screen.res if isinstance(self.screen, DetailScreen) else self.selected()

    # ---- events ----
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        res = self.selected()
        if res is not None:
            self.push_screen(DetailScreen(res, self.status_of(res)))

    def on_resize(self) -> None:
        if hasattr(self, "table"):
            self.call_after_refresh(self.refresh_table)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self.search_text = event.value.strip()
            self.refresh_table()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.table.focus()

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
        if isinstance(self.screen, DetailScreen):
            self.screen.show_status(status)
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
        self.reload_data()  # safe with a window open: the table is held by reference
        self.notify("\n".join(lines), severity="warning" if failed else "information", timeout=10)


def run(db_path: str, config_path: str) -> None:
    JobRadar(db_path, config_path).run()
