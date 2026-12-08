"""Local helper for the CodeLab Draft extension (Chrome native messaging).

Chrome starts this program when the extension asks for a draft, sends one message on stdin, reads one
reply on stdout, and the program exits. Only the extension listed in the host manifest may start it.
The OpenAI key is read here, from ~/.codelab-api-key, and never sent to the extension.

Message in : {"action": "draft", "snapshot": {text, inputs, ace, ace_value, images, frames}}
             {"action": "ping"}
Message out: {"ok": true, "exercise", "kind", "answer", "answer_name", "options", "multi", "format"}
             {"ok": false, "exercise"?, "problem": "plain-English reason"}
Nothing is ever submitted from here.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time
import urllib.error
from pathlib import Path
from typing import Callable, Optional

from .answer import check_answer, expected_format
from .config import SiteConfig, home_dir
from .extract import Exercise, parse_panel
from . import db
from .feedback import first_explanation, grade
from .runner import validate
from .solver import LLMClient, Solver
from .store import Store


def read_message(stream) -> Optional[dict]:
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("=I", header)
    return json.loads(stream.read(length).decode("utf-8"))


def write_message(stream, msg: dict) -> None:
    data = json.dumps(msg).encode("utf-8")
    stream.write(struct.pack("=I", len(data)))
    stream.write(data)
    stream.flush()


def what_is_missing(ex: Exercise) -> str:
    """Why a draft cannot be made from what was read, or '' when the question is complete."""
    if ex.kind == "unknown":
        return ("I couldn't find the answer control: no code editor, no single answer box, "
                "and no single group of choices.")
    if not ex.instructions:
        return "I couldn't read the question text."
    if ex.kind == "choice" and (len(ex.options) < 2 or not all(ex.options)):
        return "I couldn't read all of the answer choices."
    return ""


def _api_key() -> str:
    """Same rule as the command line: OPENAI_API_KEY, else ~/.codelab-api-key. (Not imported from cli,
    which needs Playwright; the helper runs on the standard library only.)"""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    keyfile = Path.home() / ".codelab-api-key"
    if not key and keyfile.exists():
        key = keyfile.read_text(encoding="utf-8").strip()
        if key.startswith("OPENAI_API_KEY="):
            key = key[len("OPENAI_API_KEY="):]
        key = key.strip().strip("\"'")
    return key


def make_solver(store: Store, cfg: SiteConfig) -> Solver:
    key = _api_key()
    llm = LLMClient(key, cfg.llm_model) if key else None
    return Solver(store, lambda code, examples: validate(code, examples, cfg.run_timeout_s, cfg.jdk_bin),
                  llm, cfg.max_llm_calls, check=lambda ex, code: check_answer(ex, code, cfg.jdk_bin))


def draft(snapshot: dict, solver_factory: Callable[[], Solver], store: Optional[Store] = None,
          previous: Optional[dict] = None) -> dict:
    """previous = {"answer", "feedback"}: CodeLab rejected that answer; the new draft must fix it."""
    try:
        ex = parse_panel(snapshot.get("text", ""), snapshot)
    except ValueError:
        return {"ok": False, "problem": "No exercise is open in CodeLab's work area."}
    ex.feedback = ""  # old grading text on the page is not the question
    if previous:
        ex.feedback = (f"Previous answer:\n{previous.get('answer', '')}\n\n"
                       f"CodeLab's feedback:\n{previous.get('feedback', '')}")
    if store is not None and ex.instructions:  # recorded even when no draft can be made
        _record(store, lambda con: db.save_exercise(
            con, ex, snapshot.get("text", ""), expected_format(ex.instructions) if ex.kind == "code" else None))
        # Learn from earlier runs: this exercise's failed answers, and what CodeLab accepted nearby.
        section = db.breadcrumb(snapshot.get("text", ""))[1]
        ex.history = _record(store, lambda con: db.lessons(con, ex.id, section)) or ""
    missing = what_is_missing(ex)
    if missing:
        return {"ok": False, "exercise": ex.id, "problem": missing}
    solver = solver_factory()
    try:
        cand = solver.solve(ex, fresh=True)  # a new draft on every click, never an old cached one
    except urllib.error.HTTPError as e:
        why = "OpenAI rejected the API key" if e.code == 401 else f"OpenAI returned error {e.code}"
        return {"ok": False, "exercise": ex.id, "problem": f"{why}. Nothing was filled in."}
    except urllib.error.URLError:
        return {"ok": False, "exercise": ex.id, "problem": "Couldn't reach OpenAI. Check the internet connection."}
    if cand is None:
        return {"ok": False, "exercise": ex.id,
                "problem": "No OpenAI key found. Put it in the file .codelab-api-key in your home folder."}
    if cand.problem or not cand.compiled:  # the failing draft goes back too, so the run can record it
        return {"ok": False, "exercise": ex.id, "problem": f"No usable draft: {cand.problem}",
                "failed_answer": cand.code.rstrip("\n")}
    # It fits the question and compiles. If it misses a sample output, it is still shown, with a warning.
    warning = "" if cand.passed else "It does not match the sample output in the question. Check it closely."
    if store is not None:
        store.update_exercise(ex.id, **ex.to_dict(), status="drafted", last_draft=cand.code)
    answer = cand.code.rstrip("\n") if ex.kind == "code" else cand.code
    return {"ok": True, "exercise": ex.id, "kind": ex.kind, "answer": answer, "answer_name": ex.answer_name, "answer_names": ex.answer_names,
            "options": ex.options, "multi": ex.multi, "warning": warning,
            "format": expected_format(ex.instructions) if ex.kind == "code" else ex.kind}


def handle(msg: dict, solver_factory: Callable[[], Solver], store: Optional[Store] = None) -> dict:
    action = (msg or {}).get("action")
    if action == "ping":
        return {"ok": True, "helper": "codelab-assistant", "has_key": bool(_api_key())}
    if action == "draft":
        return draft(msg.get("snapshot") or {}, solver_factory, store, msg.get("previous"))
    if action == "grade":  # CodeLab graded a submission: read the verdict and record the attempt
        text = msg.get("text", "")
        verdict, explanation = grade(text), first_explanation(text)
        if store is not None and msg.get("exercise"):
            _record(store, lambda con: db.save_attempt(
                con, str(msg["exercise"]), verdict, msg.get("answer"),
                None if verdict == "correct" else explanation, msg.get("try"), msg.get("run")))
        return {"ok": True, "verdict": verdict, "explanation": explanation}
    if action == "skip":  # the auto run left an exercise unfinished: skipped, stopped, or an error
        verdict = msg.get("verdict") if msg.get("verdict") in ("skipped", "stopped", "error") else "skipped"
        if store is not None and msg.get("exercise"):
            snap = msg.get("snapshot") or {}
            if snap.get("text"):  # keep the question too, even if no draft was ever asked for
                try:
                    ex = parse_panel(snap["text"], snap)
                    if ex.id == str(msg["exercise"]) and ex.instructions:
                        _record(store, lambda con: db.save_exercise(
                            con, ex, snap["text"], expected_format(ex.instructions) if ex.kind == "code" else None))
                except ValueError:
                    pass
            _record(store, lambda con: db.save_attempt(con, str(msg["exercise"]), verdict, answer=msg.get("answer"),
                                                       feedback=msg.get("reason"), run_id=msg.get("run")))
        return {"ok": True}
    if action == "run_start":
        run_id = _record(store, db.start_run) if store is not None else None
        return {"ok": True, "run_id": run_id}
    if action == "run_end":
        if store is not None and msg.get("run"):
            _record(store, lambda con: db.end_run(con, msg["run"], msg.get("ending", ""),
                                                  msg.get("correct", 0), msg.get("skipped", 0)))
        return {"ok": True}
    return {"ok": False, "problem": f"Unknown request: {action!r}"}


def _record(store: Store, write):
    """Runs one database write. A database problem is logged and never stops a draft or a run."""
    try:
        con = db.connect(store.home / "codelab.db")
        try:
            return write(con)
        finally:
            con.close()
    except Exception as e:
        _log(store.home, f"database error: {type(e).__name__}: {str(e)[:200]}")
        return None


def _log(home, line: str) -> None:
    """One line per request: time, exercise, result. Never the key, the prompt or the answer."""
    try:
        with open(home / "helper.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def main() -> int:
    home = home_dir()
    store = Store(home)
    cfg = SiteConfig.load(home / "config.json")
    msg = read_message(sys.stdin.buffer)
    try:
        reply = handle(msg, lambda: make_solver(store, cfg), store)
    except Exception as e:  # report, never crash silently: Chrome would show only "native host has exited"
        reply = {"ok": False, "problem": f"The helper hit an error: {type(e).__name__}: {str(e)[:200]}"}
    _log(home, f"{(msg or {}).get('action')} {reply.get('exercise', '-')} "
               f"{'ok ' + str(reply.get('kind')) if reply.get('ok') else 'problem: ' + str(reply.get('problem'))[:160]}")
    write_message(sys.stdout.buffer, reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
