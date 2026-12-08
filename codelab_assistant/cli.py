"""Commands act on the exercise the lab page currently shows:
login | current | solve | submit | next | progress."""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from playwright.sync_api import Error as PWError

from .answer import check_answer, expected_format
from .browser import ChangedPage, CodeLabBrowser, GradingTimeout, NeedsLogin, chrome_running, start_chrome
from .config import SiteConfig, home_dir
from .feedback import analyze, first_explanation, grade, looks_accepted
from .extract import Exercise, exercise_status, parse_panel
from .runner import all_passed, validate
from .solver import LLMClient, Solver
from .store import Store



def _api_key() -> str:
    """OPENAI_API_KEY from the environment, or the key file in the home folder."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    keyfile = Path.home() / ".codelab-api-key"
    if not key and keyfile.exists():
        key = keyfile.read_text(encoding="utf-8").strip().removeprefix("OPENAI_API_KEY=").strip().strip("\"'")
    return key


def _validator(cfg):
    return lambda code, examples: validate(code, examples, cfg.run_timeout_s, cfg.jdk_bin)


def _gate(cfg):
    """Format rules and the compile check in CodeLab's context, applied to the exact submitted text."""
    return lambda ex, code: check_answer(ex, code, cfg.jdk_bin)


def _show_exercise(ex: Exercise) -> None:
    print(f"{ex.title}  [{ex.kind}]  samples captured: {len(ex.examples)} of {ex.sample_count or '?'}")
    if ex.instructions:
        print(ex.instructions)
    for e in ex.examples:
        print(f"Sample stdout: {e['output']!r}")


def _print_code(code: str) -> None:
    print("-" * 60)
    print(code.rstrip())
    print("-" * 60)


def cmd_start(args, store, cfg):
    started = start_chrome(cfg, store.home / "chrome-profile", cfg.base_url.rstrip("/") + cfg.lab_path)
    print("Started Chrome" if started else "Chrome is already running", f"(debugging port {cfg.cdp_port})")
    return 0


def cmd_login(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        ok = b.login_interactive()
    if not ok:
        print("Sign-in not detected in time. Run login again.")
        return 1
    print("Signed in. Session saved in", store.home / "profile")
    return 0


def cmd_current(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        ex = b.read_current()
    store.update_exercise(ex.id, **ex.to_dict())
    _show_exercise(ex)
    return 0


def cmd_next(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        try:
            ex = b.next_exercise()
        except ValueError:
            print("The work area now shows a topic page, not an exercise. Run next again.")
            return 1
    store.update_exercise(ex.id, **ex.to_dict())
    _show_exercise(ex)
    return 0


def cmd_solve(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        ex = b.read_current()
    store.update_exercise(ex.id, **ex.to_dict())
    if ex.kind != "code":
        print(f"{ex.title}: not a code exercise (multiple choice?). Nothing generated.")
        return 1
    if not ex.examples:
        print(f"{ex.title}: no sample run is shown, so nothing can be checked locally. Nothing generated.")
        return 1
    if ex.sample_count > 1:
        print(f"Warning: only sample 1 of {ex.sample_count} was captured; validation covers that sample only.")

    llm = None
    key = _api_key()
    if not args.no_llm and key:
        llm = LLMClient(key, cfg.llm_model)
    cand = Solver(store, _validator(cfg), llm, cfg.max_llm_calls, check=_gate(cfg)).solve(ex)
    if cand is None:
        print("No solution: none cached, no solutions/<id>.java file, and no API key (OPENAI_API_KEY or ~/.codelab-api-key).")
        return 1
    if cand.problem:
        print(f"{ex.title}: not saved as a draft. {cand.problem}")
        _print_code(cand.code)
        return 1

    draft = store.home / "drafts" / f"{ex.id}.java"
    draft.write_text(cand.code, encoding="utf-8")
    store.update_exercise(ex.id, status="drafted", draft=str(draft), source=cand.source,
                          local_passed=cand.passed, llm_calls=cand.llm_calls)
    print(f"{ex.title}  source={cand.source}  local samples passed: {sum(r.passed for r in cand.results)}"
          f"/{len(cand.results)}  LLM requests={cand.llm_calls}")
    for r in cand.results:
        if not r.passed:
            print(f"  failing: expected {r.expected!r}, got {r.actual.strip()!r} {r.error[-200:]}")
    _print_code(cand.code)
    print(f"Draft saved: {draft}")
    print(f"Review it, then: codelab-assistant submit")
    return 0 if cand.passed else 2


def cmd_submit(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        ex = b.read_current()
        draft = Path(args.draft) if args.draft else store.home / "drafts" / f"{ex.id}.java"
        if not draft.exists():
            print(f"No draft for exercise {ex.id}. Run: codelab-assistant solve")
            return 1
        code = draft.read_text(encoding="utf-8")
        ok, reason = check_answer(ex, code, cfg.jdk_bin)  # a saved draft must fit the format too
        if not ok:
            print(f"Refusing to submit {draft}: {reason}")
            _print_code(code)
            return 1
        results = validate(code, ex.examples, cfg.run_timeout_s, cfg.jdk_bin)
        if not all_passed(results):
            print("Refusing to submit: local samples fail.")
            for r in results:
                if not r.passed:
                    print(f"  expected={r.expected!r} got={r.actual.strip()!r} {r.error[-200:]}")
            return 1

        print(f"About to submit {draft} as exercise {ex.id} ({ex.title}):")
        _print_code(code)
        if input("Type SUBMIT to send this exact code: ").strip() != "SUBMIT":
            print("Not submitted.")
            return 1
        # Re-check the open exercise without reloading the page; submit only if it is unchanged.
        if parse_panel(b.panel_text()).id != ex.id:
            print("The lab page changed exercise; nothing was submitted.")
            return 1
        feedback = b.submit(ex, code)

    accepted = looks_accepted(feedback)
    entry = store.get_exercise(ex.id) or {}
    store.update_exercise(ex.id, attempts=entry.get("attempts", 0) + 1, last_feedback=feedback,
                          status="solved" if accepted else "attempted")
    print("Feedback:")
    print(feedback or "(no feedback text found)")
    print("Suggestions:")
    for tip in analyze(feedback, [r for r in results if not r.passed]):
        print(" -", tip)
    return 0 if accepted else 2


@dataclass
class RunSummary:
    accepted: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)  # already correct before this run
    attention: List[tuple] = field(default_factory=list)  # (exercise id, what happened)
    reason: str = ""

    def text(self) -> str:
        lines = [f"Accepted ({len(self.accepted)}): {', '.join(self.accepted) or 'none'}",
                 f"Skipped, already correct ({len(self.skipped)}): {', '.join(self.skipped) or 'none'}",
                 f"Needs your attention ({len(self.attention)}):"]
        lines += [f"  {i}: {why.replace(chr(10), chr(10) + '      ')}" for i, why in self.attention] or ["  none"]
        lines.append(f"Stopped because: {self.reason}")
        return "\n".join(lines)


def _prepare_answer(ex, solver, fresh):
    """Return (code, problem). A problem means nothing is submitted for this exercise.
    The code returned is the exact text that will be submitted; the solver has already gated it."""
    cand = solver.solve(ex, fresh=fresh)
    if cand is None:
        return None, "no solution: no cached or hand-written answer, and no API key; nothing submitted"
    if cand.problem:
        return None, f"{cand.problem}; nothing submitted"
    if not cand.passed:
        return None, "local sample check failed; nothing submitted"
    return cand.code, ""


def run_auto(browser, solver, store, max_submissions, out=print) -> RunSummary:
    """Work through the open lab. Each exercise is submitted at most once per run.
    Exercises that need attention are recorded and skipped. A rejected, unclear, or timed-out
    submission stops the run and leaves the page open."""
    sm = RunSummary()
    submitted = set()
    while True:
        if max_submissions and len(submitted) >= max_submissions:
            sm.reason = f"reached the limit of {max_submissions} submissions"
            return sm
        hops = 0
        while True:  # read the open exercise, skipping topic pages with the page's own navigation
            try:
                ex = browser.read_current()
                break
            except ValueError:
                hops += 1
                if hops > 5:
                    sm.reason = "could not get past topic pages"
                    return sm
                try:
                    browser.next_exercise()
                except ValueError:
                    sm.reason = "could not reach an exercise from a topic page"
                    return sm

        status = exercise_status(browser.panel_text())
        if ex.id in submitted:
            sm.reason = f"exercise {ex.id} came up again after it was submitted; not submitting twice"
            return sm
        if status == "correct":
            sm.skipped.append(ex.id)
            out(f"{ex.id}: already correct, skipped")
        elif status in ("not attempted", "incorrect"):
            retry = status == "incorrect"  # marked incorrect before this run: one fresh answer
            if ex.kind == "choice" and (len(ex.options) < 2 or not all(ex.options)):
                sm.attention.append((ex.id, "could not read all the answer choices; nothing submitted"))
                out(f"{ex.id}: choices unreadable, needs you")
            elif ex.kind not in ("code", "fill", "choice"):
                sm.attention.append((ex.id, "could not tell how to answer (no code editor or single answer box); nothing submitted"))
                out(f"{ex.id}: unknown answer control, needs you")
            elif not ex.instructions:
                sm.attention.append((ex.id, "no question text could be read; nothing submitted"))
                out(f"{ex.id}: no question text, needs you")
            elif ex.visuals or ex.frames:
                shot = browser.capture(store.home / "captures" / f"{ex.id}.png")
                sm.attention.append((ex.id, f"the exercise has an image or embedded frame; nothing submitted. Screenshot: {shot}"))
                out(f"{ex.id}: has an image, needs you")
            elif ex.kind == "code" and expected_format(ex.instructions) is None:
                # The question does not say what to write. Stop before submitting anything.
                sm.attention.append((ex.id, "the expected format is unclear (statement, method or program?); nothing submitted"))
                sm.reason = f"exercise {ex.id}: expected format unclear; nothing submitted, page left open"
                out(f"{ex.id}: format unclear, stopping")
                return sm
            else:
                code, problem = _prepare_answer(ex, solver, fresh=retry)
                if problem:
                    sm.attention.append((ex.id, problem))
                    out(f"{ex.id}: {problem}")
                else:
                    try:
                        result = browser.submit(ex, code)
                    except ChangedPage as e:
                        sm.attention.append((ex.id, str(e)))
                        sm.reason = f"exercise {ex.id}: the page changed before anything was typed; page left open"
                        return sm
                    except GradingTimeout as e:
                        sm.attention.append((ex.id, "grading timed out; page left open"))
                        sm.reason = f"exercise {ex.id}: {e}"
                        return sm
                    submitted.add(ex.id)
                    verdict = grade(result)
                    if verdict == "correct":
                        store.update_exercise(ex.id, status="solved", last_feedback=result)
                        sm.accepted.append(ex.id)
                        out(f"{ex.id}: graded correct")
                    else:
                        # Keep the first useful explanation in the summary; the full text goes to progress.
                        store.update_exercise(ex.id, status="attempted", last_feedback=result)
                        why = first_explanation(result)
                        label = "compilation error" if verdict == "compile_error" else f"graded '{verdict}'"
                        sm.attention.append((ex.id, f"{label}\n{why}"))
                        sm.reason = f"exercise {ex.id}: {label}; page left open"
                        return sm
        else:
            sm.attention.append((ex.id, f"status '{status}'"))
            sm.reason = f"exercise {ex.id} has status '{status}'; page left open"
            return sm

        try:
            nxt = browser.next_exercise()
        except ValueError:
            sm.reason = "reached the end of the lab"
            return sm
        if nxt.id == ex.id:
            sm.reason = f"exercise ID did not change after {ex.id}; page left open"
            return sm
        out(f"-> {nxt.id}")


def cmd_auto(args, store, cfg):
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        llm = None
        key = _api_key()
        if not args.no_llm and key:
            llm = LLMClient(key, cfg.llm_model)
        solver = Solver(store, _validator(cfg), llm, cfg.max_llm_calls, check=_gate(cfg))
        try:
            summary = run_auto(b, solver, store, args.max)
        except KeyboardInterrupt:
            print("\nStopped by you (Ctrl-C). The page was left as it is.")
            return 130
    text = summary.text()
    (store.home / "last-run.txt").write_text(text + "\n", encoding="utf-8")
    print("\n=== Run summary ===")
    print(text)
    return 0 if summary.reason == "reached the end of the lab" and not summary.attention else 2

def cmd_inspect(args, store, cfg):
    """Read the open exercise and show what was captured. Read-only: nothing is typed or submitted."""
    with CodeLabBrowser(cfg, store.home / "chrome-profile") as b:
        ex = b.read_current()
        snap = b.snapshot()
        shot = b.capture(store.home / "captures" / f"{ex.id}.png")
    print(f"Exercise {ex.id}  status: {exercise_status(snap['text']) or 'unknown'}  kind: {ex.kind}")
    print("Question:")
    print(ex.instructions or "(no question text captured)")
    if ex.kind == "fill":
        print(f"Answer control: one text box, name {ex.answer_name}")
    elif ex.kind == "code":
        print(f"Answer control: code editor (starter text: {len(ex.starter)} characters)")
    elif ex.kind == "choice":
        kind = "checkboxes (one or more)" if ex.multi else "radio buttons (exactly one)"
        print(f"Answer control: {len(ex.options)} {kind}, group {ex.answer_name}")
        for i, option in enumerate(ex.options, 1):
            print(f"  {i}. {option or '(label could not be read)'}")
    else:
        print("Answer control: none recognised; this question would be left untouched")
    print("Controls in the exercise area:", [(i.get("type"), i.get("name")) for i in snap["inputs"]] or "none")
    print(f"Images: {ex.visuals}   Embedded frames: {ex.frames}")
    if ex.feedback:
        print("Feedback from an earlier attempt (not part of the question):")
        print(ex.feedback)
    print(f"Screenshot of the exercise area: {shot}")
    return 0


def cmd_progress(args, store, cfg):
    rows = store.all_exercises()
    if not rows:
        print("No exercises yet.")
        return 0
    for ex_id, e in sorted(rows.items()):
        print(f"{e.get('status', '?'):10} attempts={e.get('attempts', 0)}  {e.get('title', ex_id)}")
    return 0



def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="codelab-assistant",
                                 description="Browser-driven helper for CodeLab lab exercises.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start", help="Start the debugging Chrome if it is not running. Safe to repeat.")
    sub.add_parser("login", help="Sign in once in the debugging Chrome window.")
    sub.add_parser("current", help="Show the exercise open in the work area.")
    sub.add_parser("inspect", help="Read the open exercise and show what was captured. Read-only.")
    p = sub.add_parser("solve", help="Generate and validate a Java draft for the open exercise.")
    p.add_argument("--no-llm", action="store_true", help="Never call the LLM.")
    p = sub.add_parser("submit", help="Submit the validated draft after typing SUBMIT.")
    p.add_argument("--draft", help="Path to a draft file (default: the saved draft).")
    sub.add_parser("next", help="Move to the next exercise with the page's own navigation.")
    sub.add_parser("progress", help="List tracked exercises.")
    p = sub.add_parser("auto", help="Solve, submit, and advance through exercises until something needs you.")
    p.add_argument("--max", type=int, default=10, help="Stop after this many submissions (default 10; 0 = no limit).")
    p.add_argument("--no-llm", action="store_true", help="Use only cached or hand-written solutions.")
    return ap


COMMANDS = {"login": cmd_login, "current": cmd_current, "inspect": cmd_inspect, "solve": cmd_solve,
            "submit": cmd_submit, "next": cmd_next, "progress": cmd_progress, "start": cmd_start, "auto": cmd_auto}


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    home = home_dir()
    store = Store(home)
    cfg = SiteConfig.load(home / "config.json")
    try:
        return COMMANDS[args.cmd](args, store, cfg)
    except NeedsLogin as e:
        print(e, file=sys.stderr)
        return 3
    except GradingTimeout as e:
        print(e, file=sys.stderr)
        return 6
    except PWError as e:
        print(f"Browser error: {e.message.splitlines()[0]}", file=sys.stderr)
        return 4
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
