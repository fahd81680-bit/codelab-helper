"""The CodeLab database: every question the extension reads, every answer it submits, and every run.

A SQLite file (codelab.db in the helper's data folder). SQLite comes with Python: no server, one file.
Open it with DB Browser for SQLite, or in Terminal: sqlite3 "<path to codelab.db>".

Tables (one-to-many arrows: one exercise has many attempts and many choices; one run has many attempts):

    runs      1 ──< attempts >── 1  exercises  1 ──< choices
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS exercises (
    exercise_id   TEXT PRIMARY KEY,      -- CodeLab's number, e.g. '20971'
    chapter       TEXT,                  -- 'Chapter 3: Input and output'
    section       TEXT,                  -- '3.2: The Scanner class'
    kind          TEXT NOT NULL,         -- 'code', 'fill' or 'choice'
    format        TEXT,                  -- code only: 'statement', 'expression', 'method', 'class', 'program'
    question      TEXT NOT NULL,         -- the question's instructions (what the AI is asked to answer)
    full_text     TEXT,                  -- the entire question area as shown: instructions, notes, sample
                                         -- runs, choices, and any code already in the answer box
    first_seen    TEXT NOT NULL,         -- when the extension first read it (local time, 'YYYY-MM-DD HH:MM:SS')
    last_seen     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS choices (
    exercise_id   TEXT NOT NULL REFERENCES exercises(exercise_id),
    option_number INTEGER NOT NULL,      -- 1, 2, 3, ... in page order
    label         TEXT NOT NULL,
    PRIMARY KEY (exercise_id, option_number)
);

CREATE TABLE IF NOT EXISTS runs (
    run_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL,
    ended_at      TEXT,                  -- NULL while the run is going (or if it was cut off)
    ending        TEXT,                  -- why it ended, e.g. 'No next exercise. The run is over.'
    correct_count INTEGER,
    skipped_count INTEGER
);

CREATE TABLE IF NOT EXISTS attempts (
    attempt_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise_id   TEXT NOT NULL REFERENCES exercises(exercise_id),
    run_id        INTEGER REFERENCES runs(run_id),
    attempted_at  TEXT NOT NULL,
    try_number    INTEGER,               -- 1 = first answer, 2 = retry using CodeLab's feedback
    answer        TEXT,                  -- what was submitted (NULL for a skip)
    verdict       TEXT NOT NULL,         -- submitted: 'correct', 'rejected', 'compile_error', 'unclear'
                                         -- not submitted: 'skipped', 'stopped' (you stopped the run), 'error'
    feedback      TEXT                   -- CodeLab's explanation, or why it was skipped, stopped or failed
);

CREATE INDEX IF NOT EXISTS attempts_by_exercise ON attempts(exercise_id);

-- A view is a saved query you can use like a table: SELECT * FROM unfinished;
-- Every exercise whose most recent attempt was not correct, with what happened and why.
CREATE VIEW IF NOT EXISTS unfinished AS
SELECT e.exercise_id, e.chapter, e.section, e.kind, e.question,
       a.verdict AS last_verdict, a.feedback AS last_reason, a.attempted_at AS last_tried
FROM exercises e
JOIN attempts a ON a.attempt_id = (SELECT MAX(attempt_id) FROM attempts WHERE exercise_id = e.exercise_id)
WHERE a.verdict != 'correct';
"""


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    columns = {row[1] for row in con.execute("PRAGMA table_info(exercises)")}
    if "full_text" not in columns:  # a database made before this column existed
        con.execute("ALTER TABLE exercises ADD COLUMN full_text TEXT")
    return con


def question_area(page_text: str, starter: str = "") -> str:
    """The whole question as shown: from 'Exercise <id>' down to the Submit button (breadcrumb, instructions,
    notes, sample runs, choices), plus the code already in the answer box. No grading results or history."""
    text = (page_text or "").split("Print Results", 1)[0]
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^Exercise\s+\d+", l)), 0)
    end = next((i for i, l in enumerate(lines) if i > start and l.strip() in ("Submit", "History:")), len(lines))
    area = "\n".join(l.rstrip() for l in lines[start:end]).strip()
    area = re.sub(r"\n{3,}", "\n\n", area)
    if starter.strip():
        area += "\n\nAlready in the answer box:\n" + starter.rstrip()
    return area


def breadcrumb(text: str) -> tuple:
    """(chapter, section) from the work area text, e.g. ('Chapter 3: Input and output', '3.2: The Scanner class')."""
    chapter = re.search(r"^(Chapter\s+\d+:.*?)\s*$", text or "", re.M)
    section = re.search(r"^(\d+\.\d+:.*?)\s*$", text or "", re.M)
    return (chapter.group(1) if chapter else None, section.group(1) if section else None)


def save_exercise(con: sqlite3.Connection, ex, page_text: str, fmt: Optional[str]) -> None:
    """Insert the exercise, or update it if it is already there (an 'upsert')."""
    chapter, section = breadcrumb(page_text)
    full = question_area(page_text, getattr(ex, "starter", "") or "")
    t = now()
    con.execute(
        """INSERT INTO exercises (exercise_id, chapter, section, kind, format, question, full_text, first_seen, last_seen)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(exercise_id) DO UPDATE SET
               chapter = COALESCE(excluded.chapter, chapter), section = COALESCE(excluded.section, section),
               kind = excluded.kind, format = excluded.format, question = excluded.question,
               full_text = COALESCE(excluded.full_text, full_text), last_seen = excluded.last_seen""",
        (ex.id, chapter, section, ex.kind, fmt, ex.instructions, full or None, t, t))
    if ex.kind == "choice":
        con.execute("DELETE FROM choices WHERE exercise_id = ?", (ex.id,))
        con.executemany("INSERT INTO choices (exercise_id, option_number, label) VALUES (?, ?, ?)",
                        [(ex.id, i, label) for i, label in enumerate(ex.options, 1)])
    con.commit()


def start_run(con: sqlite3.Connection) -> int:
    cur = con.execute("INSERT INTO runs (started_at) VALUES (?)", (now(),))
    con.commit()
    return cur.lastrowid


def end_run(con: sqlite3.Connection, run_id: int, ending: str, correct: int, skipped: int) -> None:
    con.execute("UPDATE runs SET ended_at = ?, ending = ?, correct_count = ?, skipped_count = ? WHERE run_id = ?",
                (now(), ending, correct, skipped, run_id))
    con.commit()


def save_attempt(con: sqlite3.Connection, exercise_id: str, verdict: str, answer: Optional[str] = None,
                 feedback: Optional[str] = None, try_number: Optional[int] = None,
                 run_id: Optional[int] = None) -> None:
    exists = con.execute("SELECT 1 FROM exercises WHERE exercise_id = ?", (exercise_id,)).fetchone()
    if not exists:  # skipped before it could be read: keep a placeholder row so the attempt has a parent
        t = now()
        con.execute("INSERT INTO exercises (exercise_id, kind, question, first_seen, last_seen) "
                    "VALUES (?, 'unknown', '', ?, ?)", (exercise_id, t, t))
    if run_id is not None and not con.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
        run_id = None
    con.execute(
        "INSERT INTO attempts (exercise_id, run_id, attempted_at, try_number, answer, verdict, feedback) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (exercise_id, run_id, now(), try_number, answer, verdict, feedback))
    con.commit()


_FAILED = ("rejected", "compile_error", "unclear", "skipped", "error")


def lessons(con: sqlite3.Connection, exercise_id: str, section: Optional[str], max_chars: int = 4000) -> str:
    """What past runs teach about this exercise, for the AI's prompt:
    1. this exercise's earlier answers that failed, with CodeLab's feedback (or why the draft was refused);
    2. answers CodeLab accepted for other exercises in the same section (the style CodeLab expects);
    3. problems CodeLab reported on other exercises in the same section.
    Empty when there is nothing to learn from."""
    parts = []
    failed = con.execute(
        """SELECT answer, verdict, feedback FROM attempts
           WHERE exercise_id = ? AND verdict IN (?, ?, ?, ?, ?) AND (answer IS NOT NULL OR feedback IS NOT NULL)
           ORDER BY attempt_id DESC LIMIT 6""", (exercise_id, *_FAILED)).fetchall()
    if failed:
        lines = ["Earlier answers to THIS exercise that did not work. Do not repeat them; fix what the feedback says:"]
        for answer, verdict, feedback in reversed(failed):
            what = {"rejected": "CodeLab marked it wrong", "compile_error": "it did not compile on CodeLab",
                    "unclear": "CodeLab did not accept it"}.get(verdict, "it was not submitted")
            lines.append(f"- Answer:\n```\n{(answer or '(no answer)').strip()}\n```\n  Result: {what}."
                         + (f" Reason:\n  {feedback.strip()}" if feedback else ""))
        parts.append("\n".join(lines))
    if section:
        accepted = con.execute(
            """SELECT e.question, a.answer FROM attempts a JOIN exercises e ON e.exercise_id = a.exercise_id
               WHERE e.section = ? AND a.exercise_id != ? AND a.verdict = 'correct' AND a.answer IS NOT NULL
               GROUP BY a.exercise_id ORDER BY MAX(a.attempt_id) DESC LIMIT 3""", (section, exercise_id)).fetchall()
        if accepted:
            lines = [f"Answers CodeLab accepted for other exercises in this section ({section}), to show the style it expects:"]
            for question, answer in accepted:
                lines.append(f"- Question: {question.strip()[:400]}\n  Accepted answer:\n```\n{answer.strip()}\n```")
            parts.append("\n".join(lines))
        problems = con.execute(
            """SELECT a.feedback FROM attempts a JOIN exercises e ON e.exercise_id = a.exercise_id
               WHERE e.section = ? AND a.exercise_id != ? AND a.verdict IN ('rejected', 'compile_error')
                 AND a.feedback IS NOT NULL
               GROUP BY a.feedback ORDER BY MAX(a.attempt_id) DESC LIMIT 4""", (section, exercise_id)).fetchall()
        if problems:
            parts.append("Problems CodeLab reported on other exercises in this section (avoid the same mistakes):\n"
                         + "\n".join("- " + p[0].strip().replace("\n", "; ")[:300] for p in problems))
    text = "\n\n".join(parts)
    return text if len(text) <= max_chars else text[:max_chars] + "\n(... more history left out)"
