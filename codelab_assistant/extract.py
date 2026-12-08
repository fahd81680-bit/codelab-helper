"""Read a CodeLab exercise from the work area: its question text plus the controls that show how to answer.

kind comes from the controls on the page, not from a heading:
  code    an ACE code editor is present (answer = Java text)
  fill    exactly one text box named like 00001-60163_0 (answer = one line of text)
  choice  one group of radio buttons or checkboxes named like 00001-60055_0 (answer = option number(s))
  unknown anything else (left untouched and reported)

Observed on /lab (CISC 1115, Think Java): a code exercise shows 'Exercise <id>', 'Instructions for <id>',
and 'Sample Run #k of n' blocks whose stdout is rendered with visible-invisibles: '•' = space, '↵' = newline.
Text-only parsing (no controls) is kept for captured page text: it reads a page with an 'Instructions
for' block as code and anything else as unknown.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

NOISE = ("Click to collapse.", "Use the up or down arrow keys to change the height.")
SAMPLE_RE = re.compile(r"^Sample Run #(\d+) of (\d+)$", re.M)
FILL_NAME = re.compile(r"^\d+-\d+_\d+$")  # answer boxes and choices are named like 00001-60163_0
ANSWER_BOX_TEXT = "blank"  # the page's placeholder text for the answer box in a fill-in question


@dataclass
class Exercise:
    id: str
    title: str
    instructions: str  # the question: instructions for code, the sentence for fill-in or choice
    examples: List[Dict[str, str]] = field(default_factory=list)  # stdin/stdout pairs
    sample_count: int = 0  # 'of n' from the page; >1 means only sample 1 was captured
    kind: str = "code"  # code | fill | choice | unknown
    answer_name: str = ""  # fill: the (first) answer box's name; choice: the radio/checkbox group's name
    answer_names: List[str] = field(default_factory=list)  # fill: every answer box, in page order
    options: List[str] = field(default_factory=list)  # choice: each choice's label, in page order
    multi: bool = False  # choice: checkboxes (pick one or more) rather than radio buttons (pick one)
    starter: str = ""  # code: the editor's text when the exercise was read
    feedback: str = ""  # grading text from an earlier attempt, kept apart from the question
    history: str = ""  # what past runs taught about this exercise (from the database), for the prompt
    visuals: int = 0  # images inside the exercise area
    frames: int = 0  # embedded frames inside the exercise area

    @property
    def key(self) -> str:
        parts = {"i": self.instructions, "e": self.examples}
        if self.options:  # two questions with the same stem but different choices must not share a cached answer
            parts["o"] = self.options
        blob = json.dumps(parts, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Exercise":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def exercise_status(text: str) -> str:
    """The status line under 'Exercise <id>', e.g. 'correct' or 'not attempted'."""
    m = re.search(r"^, ([a-z ]+)$", text, re.M)
    return m.group(1).strip() if m else "unknown"


def decode_stdout(chunk_lines: List[str]) -> str:
    """Join the invisibles display lines and turn '•' into spaces and '↵' into newlines."""
    joined = "".join(chunk_lines)
    return joined.replace("•", " ").replace("↵", "\n").strip("\n")


def classify(controls: Optional[dict], has_instructions_heading: bool) -> str:
    """How CodeLab expects the answer, from the controls on the page (see module docstring)."""
    if controls is None:  # captured text only
        return "code" if has_instructions_heading else "unknown"
    if controls.get("ace"):
        return "code"
    boxes, choices = _answer_inputs(controls)
    groups = {i.get("name") for i in choices}
    if choices and not boxes and len(groups) == 1:  # one question, one group of choices
        return "choice"
    names = [b.get("name") for b in boxes]
    if boxes and not choices and len(set(names)) == len(names):  # one or more blanks to fill in
        return "fill"
    return "unknown"


def _answer_inputs(controls: Optional[dict]):
    """(text boxes, radio/checkbox choices) that belong to the exercise, by their page names."""
    inputs = (controls or {}).get("inputs", [])
    boxes = [i for i in inputs if i.get("type") in ("text", "") and FILL_NAME.match(i.get("name", ""))]
    choices = [i for i in inputs if i.get("type") in ("radio", "checkbox") and FILL_NAME.match(i.get("name", ""))]
    return boxes, choices


def _question_text(lines: List[str], kind: str) -> str:
    """Join the question lines. A fill-in question reads as one sentence with '[answer box]' in place of the
    blank ('[answer box 1]', '[answer box 2]', ... when there are several)."""
    out = ""
    blanks = sum(1 for l in lines if l == ANSWER_BOX_TEXT)
    seen = 0
    for raw in lines:
        token = raw
        if raw == ANSWER_BOX_TEXT:
            seen += 1
            token = "[answer box]" if blanks == 1 else f"[answer box {seen}]"
        if not out:
            out = token
        elif kind == "fill":
            out += token if re.match(r"^[.,;:?!)]", token) else " " + token
        else:
            out += "\n" + token
    return re.sub(r"\s+([.,;:?!)])", r"\1", out).strip()


def parse_panel(text: str, controls: Optional[dict] = None) -> Exercise:
    m = re.search(r"^Exercise (\d+)", text, re.M)
    if not m:
        raise ValueError("Work area does not show an exercise (is a topic or the table of contents open?)")
    ex_id = m.group(1)

    feedback = ""
    if "Print Results" in text:  # grading text from an earlier attempt: kept apart from the question
        feedback = text[text.index("Print Results"):].split(NOISE[1], 1)[0].strip()
        text = text[:text.index("Print Results")]
    lines = [l.rstrip() for l in text.splitlines()]

    title = ""
    due = next((i for i, l in enumerate(lines) if l.startswith("Due:")), None)
    if due is not None:  # the breadcrumb's last line sits just above 'Due: <date>'
        title = next((l for l in reversed(lines[:due]) if l and not l.startswith(", ")), "")
    title = f"{ex_id}: {title}" if title else ex_id

    heading = f"Instructions for {ex_id}"
    kind = classify(controls, heading in lines)
    examples, sample_count = [], 0
    runs = list(SAMPLE_RE.finditer(text))
    if runs:
        sample_count = int(runs[0].group(2))
        first = text[runs[0].end():]
        # Output lines sit between 'SHOW ALL INVISIBLES' and the arrow-keys hint.
        after = first.split("SHOW ALL INVISIBLES", 1)
        if len(after) == 2:
            chunk = after[1].split("Use the up or down arrow keys", 1)[0]
            out_lines = [l.strip() for l in chunk.splitlines() if l.strip()]
            examples.append({"input": "", "output": decode_stdout(out_lines)})

    if heading in lines:  # code instructions block: stops at the sample runs or Submit
        body = []
        for l in lines[lines.index(heading) + 1:]:
            if l.startswith("Sample Run #") or l == "Submit":
                break
            if l and l not in NOISE:
                body.append(l)
        instructions = "\n".join(body).strip()
    boxes, choices = _answer_inputs(controls)
    options = [(c.get("label") or "").strip() for c in choices] if kind == "choice" else []
    if heading not in lines:  # the question sits between 'Due:' and Submit (or the history section)
        start = (due + 1) if due is not None else 0
        body = []
        for l in lines[start:]:
            if l in ("Submit", "History:") or l.startswith("Sample Run #"):
                break
            if l and l not in NOISE and l.strip() not in options:  # choices are listed separately
                body.append(l)
        instructions = _question_text(body, kind)

    if kind == "fill":
        answer_name = boxes[0]["name"]
    elif kind == "choice":
        answer_name = choices[0]["name"]
    else:
        answer_name = ""
    return Exercise(
        id=ex_id, title=title, instructions=instructions, examples=examples, sample_count=sample_count,
        kind=kind,
        answer_name=answer_name,
        answer_names=[b["name"] for b in boxes] if kind == "fill" else [],
        options=options,
        multi=kind == "choice" and choices[0].get("type") == "checkbox",
        starter=(controls or {}).get("ace_value", "") if kind == "code" else "",
        feedback=feedback,
        visuals=(controls or {}).get("images", 0),
        frames=(controls or {}).get("frames", 0),
    )


def entry_problem(ex: Exercise, live_text: str, live_controls: Optional[dict]) -> str:
    """Checked right before anything is typed. Returns why the page no longer matches the exercise, or ''."""
    try:
        live = parse_panel(live_text, live_controls)
    except ValueError:
        return "the work area no longer shows an exercise"
    if live.id != ex.id:
        return f"the page now shows exercise {live.id}, not {ex.id}"
    if live.kind != ex.kind:
        return f"the answer control changed (now {live.kind}, was {ex.kind})"
    if ex.kind == "fill" and ex.answer_name not in [i.get("name") for i in (live_controls or {}).get("inputs", [])]:
        return "the answer box is not on the page"
    if ex.kind == "code" and not (live_controls or {}).get("ace"):
        return "the code editor is not on the page"
    if ex.kind == "choice" and (live.answer_name != ex.answer_name or live.options != ex.options):
        return "the answer choices changed"
    return ""
