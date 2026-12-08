"""Browser session over the Chrome DevTools Protocol (CDP).

Chrome runs independently, with a dedicated profile and a local debugging port. Python attaches
with connect_over_cdp and detaches on exit without closing Chrome. The tab, the sign-in, and the
lab's in-page state therefore survive between commands, and no credentials are exported.
"""
from __future__ import annotations

import subprocess
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from .config import SiteConfig
from .extract import Exercise, entry_problem, parse_panel


class NeedsLogin(RuntimeError):
    pass


class GradingTimeout(RuntimeError):
    """No grading result appeared. The page is left open so the user can check it."""


class ChangedPage(RuntimeError):
    """The page no longer shows the exercise we meant to answer. Nothing was typed or submitted."""


# Reads the exercise area in one call: its text, the controls inside it, and any images or frames.
SNAPSHOT_JS = """([panelSel, editorSel]) => {
  const panel = document.querySelector(panelSel);
  if (!panel) return null;
  // A choice's text: its <label>, the label around it, the elements named by aria-labelledby, or its parent.
  const labelOf = el => {
    if (el.labels && el.labels.length) return Array.from(el.labels).map(l => l.innerText).join(' ').trim();
    const wrap = el.closest('label');
    if (wrap) return wrap.innerText.trim();
    const ids = (el.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean);
    if (ids.length) return ids.map(id => (document.getElementById(id) || {}).innerText || '').join(' ').trim();
    return (el.parentElement ? el.parentElement.innerText : '').trim();
  };
  const inputs = Array.from(panel.querySelectorAll('input, select, textarea')).map(el => ({
    type: el.type || el.tagName.toLowerCase(), name: el.name || '', id: el.id || '',
    label: (el.type === 'radio' || el.type === 'checkbox') ? labelOf(el) : ''}));
  const editor = panel.querySelector(editorSel);
  let aceValue = '';
  if (editor && window.ace) { try { aceValue = ace.edit(editor).getValue(); } catch (e) {} }
  return {
    text: panel.innerText,
    inputs: inputs,
    ace: !!editor,
    ace_value: aceValue,
    images: panel.querySelectorAll('img, canvas, object').length,
    frames: panel.querySelectorAll('iframe').length,
  };
}"""


def cdp_endpoint(cfg: SiteConfig) -> str:
    return f"http://127.0.0.1:{cfg.cdp_port}"


def chrome_running(cfg: SiteConfig) -> bool:
    try:
        with urllib.request.urlopen(cdp_endpoint(cfg) + "/json/version", timeout=1) as resp:
            return resp.status == 200
    except OSError:
        return False


def start_chrome(cfg: SiteConfig, profile_dir: Path, url: str) -> bool:
    """Start Chrome detached from this process. Returns False if it was already running."""
    if chrome_running(cfg):
        return False
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [cfg.chrome_path, f"--remote-debugging-port={cfg.cdp_port}", f"--user-data-dir={profile_dir}",
         "--no-first-run", "--no-default-browser-check", url],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,  # survives this Python process exiting
    )
    end = time.time() + 20
    while time.time() < end:
        if chrome_running(cfg):
            return True
        time.sleep(0.3)
    raise RuntimeError(f"Chrome did not open its debugging port {cfg.cdp_port}.")


class CodeLabBrowser:
    def __init__(self, cfg: SiteConfig, profile_dir: Path):
        self.cfg = cfg
        self.profile_dir = Path(profile_dir)
        self._pw = self._browser = self._page = None

    def __enter__(self) -> "CodeLabBrowser":
        start_chrome(self.cfg, self.profile_dir, self.lab_url)
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.cfg.cdp_port}")
        ctx = self._browser.contexts[0]
        # Reconnect to the CodeLab tab if one is open; otherwise open a new one.
        self._page = next((p for p in ctx.pages if p.url.startswith(self.cfg.base_url)), None) or ctx.new_page()
        return self

    def __exit__(self, *exc) -> None:
        # Detach only. Chrome is not ours to close: it keeps the tab and the sign-in for the next command.
        self._pw.stop()

    @property
    def lab_url(self) -> str:
        return self.cfg.base_url.rstrip("/") + self.cfg.lab_path

    def login_interactive(self, timeout_s: float = 480.0) -> bool:
        """Open the sign-in page and wait while the user signs in by hand. Never types credentials.
        Returns True once the lab work area loads."""
        self._page.goto(self.cfg.base_url.rstrip("/") + self.cfg.login_path)
        print("Sign in in the Chrome window that opened (solve any CAPTCHA yourself). "
              f"Waiting up to {int(timeout_s // 60)} minutes...", flush=True)
        end = time.time() + timeout_s
        while time.time() < end:
            url = self._page.url
            # Navigate only after the user has left the sign-in page, so their typing is not interrupted.
            if self.cfg.base_url in url and self.cfg.login_path not in url:
                try:
                    self.open_lab()
                    return True
                except (NeedsLogin, RuntimeError):
                    pass
            self._page.wait_for_timeout(1000)
        return False

    def open_lab(self) -> None:
        """Wait until the work area is ready. Reuse the open lab tab: reloading resets the lab to its
        default exercise. The app may redirect to /login after first paint, so poll for both."""
        page = self._page
        if not page.url.startswith(self.lab_url) or self.cfg.login_path in page.url:
            page.goto(self.lab_url, wait_until="domcontentloaded")
        end = time.time() + 40
        while time.time() < end:
            if self.cfg.login_path in page.url:
                raise NeedsLogin("Not signed in. Run: codelab-assistant login")
            if page.locator(self.cfg.panel_selector).count():
                text = self.panel_text()
                if "Initializing Codelab" not in text and text.strip():
                    return
            page.wait_for_timeout(500)
        raise RuntimeError(f"The lab work area did not load within 40s (page: {page.url}).")

    def panel_text(self) -> str:
        return self._page.locator(self.cfg.panel_selector).inner_text()

    def snapshot(self) -> dict:
        snap = self._page.evaluate(SNAPSHOT_JS, [self.cfg.panel_selector, self.cfg.editor_selector])
        if snap is None:
            raise RuntimeError("The work area is not on the page.")
        return snap

    def _read_now(self, wait_s: float = 8.0) -> Exercise:
        """Read the exercise on screen. Waits for its controls to render (a slow page can show text first)."""
        end = time.time() + wait_s
        snap = self.snapshot()
        while time.time() < end and not (snap["ace"] or snap["inputs"] or "Submit" in snap["text"]):
            self._page.wait_for_timeout(400)
            snap = self.snapshot()
        return parse_panel(snap["text"], snap)

    def read_current(self) -> Exercise:
        """Read the exercise currently shown in the work area (the page does not change URL)."""
        self.open_lab()
        return self._read_now()

    def capture(self, path: Path) -> Path:
        """Save a screenshot of the exercise area, for the cases the text cannot show (images, frames)."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._page.locator(self.cfg.panel_selector).screenshot(path=str(path))
        return path

    def next_exercise(self) -> Exercise:
        """Advance with the page's own 'next TOC item' control, then open the first not-attempted
        exercise if that lands on a topic list."""
        before = self.panel_text()
        self._page.locator(f"{self.cfg.panel_selector} i.fa-arrow-circle-right").first.click()
        self._wait_changed(before)
        if "Exercises" in self.panel_text() and "not attempted" in self.panel_text():
            opened = self._page.evaluate("""(sel) => {
                const panel = document.querySelector(sel);
                for (const label of panel.querySelectorAll('.entry-label')) {
                  const row = label.closest('li,tr,div[role=row],div');
                  if (row && /not attempted/.test(row.innerText)) { label.click(); return true; }
                }
                return false;
            }""", self.cfg.panel_selector)
            if opened:
                self._wait_changed(self.panel_text())
        return self._read_now()

    def _wait_changed(self, before: str, timeout_s: float = 15.0) -> None:
        end = time.time() + timeout_s
        while time.time() < end:
            self._page.wait_for_timeout(300)
            now = self.panel_text()
            if now != before and "Please wait" not in now:
                return

    def _select_choices(self, ex: Exercise, answer: str) -> None:
        """Select the option number(s) in `answer` (e.g. '2' or '1,3'), then confirm the page shows exactly
        that selection. If it does not, raise before Submit is pressed."""
        picks = {int(x) for x in answer.split(",")}
        group = self._page.locator(f'{self.cfg.panel_selector} input[name="{ex.answer_name}"]')
        if group.count() != len(ex.options):
            raise ChangedPage(f"Nothing submitted for {ex.id}: the page shows {group.count()} choices, "
                              f"expected {len(ex.options)}.")
        try:
            for i in range(group.count()):
                want = (i + 1) in picks
                if not (want or ex.multi):  # a radio button cannot be unchecked directly; picking another clears it
                    continue
                el = group.nth(i)
                if el.is_checked() == want:
                    continue
                try:
                    el.set_checked(want, force=True, timeout=3000)
                except Exception:
                    # Custom-styled choices hide the real input; click its label, as a person would.
                    el.evaluate("i => ((i.labels && i.labels[0]) || i.closest('label') || i).click()")
        except Exception as e:
            raise ChangedPage(f"Nothing submitted for {ex.id}: could not select option {answer} ({e}).")
        state = [group.nth(i).is_checked() for i in range(group.count())]
        if state != [(i + 1) in picks for i in range(len(state))]:
            raise ChangedPage(f"Nothing submitted for {ex.id}: option {answer} did not end up selected.")

    def submit(self, ex: Exercise, answer: str) -> str:
        """Enter the answer in the exercise's own control (code editor, text box, or choices), press Submit
        once, and return the Print Results block. The page is checked first: if it no longer shows this
        exercise and control, nothing is entered.
        Callers must have the user's explicit confirmation for this exact action."""
        snap = self.snapshot()
        problem = entry_problem(ex, snap["text"], snap)
        if problem:
            raise ChangedPage(f"Nothing typed or submitted for {ex.id}: {problem}.")
        page = self._page
        if ex.kind == "fill":
            page.locator(f'{self.cfg.panel_selector} input[name="{ex.answer_name}"]').first.fill(answer)
        elif ex.kind == "choice":
            self._select_choices(ex, answer)
        else:
            page.evaluate("""([sel, code]) => {
                const el = document.querySelector(sel);
                ace.edit(el).setValue(code, 1);
            }""", [self.cfg.editor_selector, answer])
        page.locator(self.cfg.submit_selector).first.click()
        end = time.time() + self.cfg.grading_timeout_s
        while time.time() < end:
            page.wait_for_timeout(500)
            text = self.panel_text()
            if "Your Submission" in text and "Please wait" not in text:
                break
        text = self.panel_text()
        if "Your Submission" not in text or "Please wait" in text:
            raise GradingTimeout(f"No grading result within {self.cfg.grading_timeout_s:.0f}s. "
                                 "The page was left open so you can check it.")
        start = text.find("Print Results")
        end_marker = text.find("Your Submission")
        if start == -1:
            return text[-1200:]  # unknown layout: return the tail for the user to read
        stop = text.find("Use the up or down", end_marker) if end_marker != -1 else -1
        return text[start:stop if stop != -1 else len(text)].strip()
