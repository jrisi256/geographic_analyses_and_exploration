"""Driving Chromium through a WONDER request."""

from __future__ import annotations

import csv
import fcntl
import tempfile
import time
from pathlib import Path

from playwright.sync_api import Browser, Download, Page, sync_playwright

from wonder.config import Query
from wonder.datasets import Dataset
from wonder.form import ConfigError, Form

FORM_READY = "select[name='B_1']"
BLOCKED_TEXT = "Too many requests"
LOCK_FILE = Path.home() / ".cache" / "wonder-scraper.lock"


class QueryRejected(RuntimeError):
    """WONDER returned the form with error messages instead of results.

    Retrying won't help: the request itself needs changing.
    """


class RateLimited(RuntimeError):
    """WONDER has temporarily blocked this IP address for making too many requests."""


SKIPPED_TYPES = {"image", "font", "stylesheet", "media"}


def _skip_unneeded(route) -> None:
    request = route.request
    if request.resource_type in SKIPPED_TYPES or "wonder.cdc.gov" not in request.url:
        route.abort()
    else:
        route.continue_()


def check_blocked(page: Page) -> None:
    try:
        text = page.locator("body").inner_text(timeout=5_000)
    except Exception:
        return
    if BLOCKED_TEXT in text:
        start = text.find(BLOCKED_TEXT)
        raise RateLimited(" ".join(text[start:start + 300].split("If you believe")[0].split()))


class Session:
    """One browser, reused across every query in a run.

    Only one Session talks to WONDER at a time on this machine: entering one
    takes a lock, and a second one waits until the first finishes. Running
    several jobs at once is what gets an IP address blocked.

    Images, fonts, stylesheets and non-WONDER requests (analytics) are not
    loaded, which cuts the requests per query to about a third. (WONDER only
    serves the request form through its terms page, so "I Agree" is still
    clicked for every query.)
    """

    def __init__(self, headed: bool = False):
        self.headed = headed
    def __enter__(self) -> Session:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._lock = open(LOCK_FILE, "w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another job is using WONDER on this machine; waiting for it to finish...", flush=True)
            fcntl.flock(self._lock, fcntl.LOCK_EX)
        self._pw = sync_playwright().start()
        self.browser: Browser = self._pw.chromium.launch(headless=not self.headed)
        self.context = self.browser.new_context(accept_downloads=True)
        # The scraper never looks at the page, so skip what it doesn't need:
        # images, fonts, stylesheets, media, and anything not from WONDER
        # (analytics). That's most of the ~95 requests a page otherwise makes.
        self.context.route("**/*", _skip_unneeded)
        return self

    def __exit__(self, *exc) -> None:
        try:
            self.browser.close()
            self._pw.stop()
        finally:
            fcntl.flock(self._lock, fcntl.LOCK_UN)
            self._lock.close()

    def open_form(self, dataset: Dataset) -> Page:
        """Open a fresh tab on the dataset's request form, past the terms page."""
        page = self.context.new_page()
        page.goto(dataset.url, wait_until="domcontentloaded")
        check_blocked(page)
        agree = page.locator("input[name='action-I Agree']")
        if agree.count():
            agree.first.click()
        try:
            page.wait_for_selector(FORM_READY, timeout=60_000)
        except Exception:
            check_blocked(page)
            raise
        # WONDER's submit handler refuses to send (with an alert, which
        # Playwright dismisses silently) until the page's own load handler sets
        # formHasLoaded, which can lag behind the form appearing.
        page.wait_for_function("() => window.formHasLoaded === true", timeout=120_000)
        return page

    def run(self, query: Query, out_dir: Path) -> Path:
        """Fill in, submit, and save one query. Returns the data file's path."""
        page = self.open_form(query.dataset)
        try:
            form = Form(page, query.dataset.code)
            for section in query.dataset.sections:
                section.apply(form, query.value(section.key, section.default))
            options = query.value("options", {}) or {}
            timeout_s = int(options.get("timeout_minutes", 10)) * 60 + 60
            stamp = time.strftime("%Y%m%d-%H%M%S")
            download = _submit(page, timeout_s, out_dir / "_debug" / f"{query.name}_{stamp}")
            return _save(download, out_dir, query.name)
        finally:
            page.close()

    def run_with_retries(self, query: Query, out_dir: Path, retries: int = 2, log=print) -> Path:
        """``run``, retrying timeouts and browser errors (waiting 30 s, then 60 s, ...).

        Rejected requests and WONDER's rate-limit block are raised at once:
        retrying won't fix the first and only extends the second.
        """
        for attempt in range(retries + 1):
            try:
                return self.run(query, out_dir)
            except (RateLimited, QueryRejected, ConfigError):
                raise
            except Exception as e:
                if attempt == retries:
                    raise
                wait = 30 * (attempt + 1)
                log(f"attempt {attempt + 1} failed ({e.__class__.__name__}: {e}); retrying in {wait} s")
                time.sleep(wait)
        raise AssertionError("unreachable")

    def table(self, query: Query, retries: int = 2, log=print) -> list[dict[str, str]]:
        """Run a query and return its exported table as rows (no files kept)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = self.run_with_retries(query, Path(tmp), retries, log)
            with open(path, newline="", encoding="utf-8") as f:
                return list(csv.DictReader(f, delimiter="\t"))

    def list_choices(self, dataset: Dataset) -> dict[str, list[tuple[str, str]]]:
        """The labels/codes a config can use for group_by and age_groups."""
        from wonder.sections.core import AgeGroups

        page = self.open_form(dataset)
        try:
            form = Form(page, dataset.code)
            out = {"group_by": form.options("B_1")}
            for kind, suffix in AgeGroups.types.items():
                out[f"age_groups ({kind})"] = form.options(f"V_{form.var(suffix)}")
            return out
        finally:
            page.close()


def _submit(page: Page, timeout_s: int, debug_base: Path) -> Download:
    """Send the request and wait for the export download or an error.

    A successful request with "Export Results" ticked downloads a file. A
    rejected request reloads the form with messages on it. Slow requests can
    show other pages in between, so any other page is saved for inspection
    and the wait continues.
    """
    downloads: list[Download] = []
    loads = [0]
    page.on("download", downloads.append)
    page.on("load", lambda _: loads.__setitem__(0, loads[0] + 1))
    # Run the button's click from JavaScript: Playwright's own click() waits at
    # most 30 s for the navigation it starts, and big requests take longer.
    page.evaluate("document.getElementById('submit-button1').click()")

    deadline = time.monotonic() + timeout_s
    seen = 0
    while time.monotonic() < deadline:
        if downloads:
            return downloads[0]
        if loads[0] > seen:
            seen = loads[0]
            page.wait_for_timeout(1000)  # a download can follow a reload
            if downloads:
                return downloads[0]
            check_blocked(page)
            messages = _messages(page)
            if messages:
                raise QueryRejected(messages)
            saved = _snapshot(page, debug_base, f"page{seen}")
            if page.locator(FORM_READY).count():
                # back on the request form with no messages: this attempt is over
                raise RuntimeError(f"WONDER returned the form without results or messages (saved {saved})")
        page.wait_for_timeout(500)
    check_blocked(page)
    saved = _snapshot(page, debug_base, "timeout")
    raise TimeoutError(f"No results from WONDER after {timeout_s} s (saved {saved})")


def _snapshot(page: Page, base: Path, tag: str) -> str:
    """Save a screenshot and the HTML of the current page, for diagnosis."""
    try:
        base.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{base}_{tag}.png", full_page=True)
        Path(f"{base}_{tag}.html").write_text(page.content(), encoding="utf-8")
        return f"{base}_{tag}.png"
    except Exception as e:  # the page may be mid-navigation
        return f"nothing ({e.__class__.__name__})"


def _messages(page: Page) -> str:
    try:
        text = page.locator("body").inner_text()
    except Exception:  # page mid-navigation
        return ""
    start = text.find("Messages:")
    if start < 0:
        return ""
    end = text.find("Make all desired selections", start)
    lines = [ln.strip() for ln in text[start + len("Messages:") : end].splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _save(download: Download, out_dir: Path, name: str) -> Path:
    """Save the export as <name>.tsv (data) and <name>_notes.txt (footnotes).

    WONDER appends its query description and footnotes after a line of
    "---"; splitting them off leaves a clean table. Joining the two files back
    together gives the original export exactly.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = out_dir / f"{name}.download"
    download.save_as(raw)
    text = raw.read_text(encoding="utf-8", errors="replace")
    raw.unlink()

    marker = '\n"---"'
    cut = text.find(marker)
    data, notes = (text, "") if cut < 0 else (text[: cut + 1], text[cut + 1 :])
    data_path = out_dir / f"{name}.tsv"
    data_path.write_text(data, encoding="utf-8")
    (out_dir / f"{name}_notes.txt").write_text(notes, encoding="utf-8")
    return data_path
