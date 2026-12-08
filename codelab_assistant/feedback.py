"""Deterministic feedback analysis for CodeLab's Print Results text and local failures."""
from __future__ import annotations

import re
from typing import List

from .runner import CaseResult

RULES = [
    (r"cannot find symbol",
     "Undefined name or method: check spelling, declare the variable, and import the class (e.g. java.util.Scanner)."),
    (r"';' expected|expected\b|reached end of file|class, interface, enum, or record expected",
     "Syntax error: check semicolons and matching braces. javac reports the line number above."),
    (r"incompatible types",
     "Type mismatch: convert between int, double, and String explicitly where needed."),
    (r"nosuchelementexception",
     "The program reads more input than the test provides. Check how many values the exercise expects."),
    (r"exception in thread",
     "Runtime exception: check array indexes, division, and null references."),
    (r"timed out",
     "Too slow or looping forever: check the loop condition and any loop that never changes its variable."),
    (r"wrong|incorrect|not correct|mismatch",
     "Wrong output: compare expected and actual text. CodeLab checks case and spacing exactly, so check capitalization, punctuation, and spaces."),
]

ACCEPT_RE = re.compile(r"\bcorrect!?\b", re.I)
REJECT_RE = re.compile(r"\b(incorrect|not correct|wrong|error)\b", re.I)


COMPILE_HEADING = re.compile(r"Compilation\s+Error\(s\)\s+for\b", re.I)
_NOISE = {"", "Click to collapse.", "Print Results", "Content Support", "Compiler Errors",
          "Our Code (in grey)", "Your Code (bolded, in white)",
          "Use the up or down arrow keys to change the height."}


def grade(result_text: str) -> str:
    """'correct', 'rejected', 'compile_error' or 'unclear'. Only the verdict part is read, not the echoed code."""
    head = result_text.split("Your Submission", 1)[0]
    if COMPILE_HEADING.search(head):
        return "compile_error"
    if re.search(r"incorrect|not correct|wrong|Logical\s+Error|Run-?time\s+Error", head, re.I):
        return "rejected"
    if re.search(r"\bcorrect!", head, re.I):
        return "correct"
    return "unclear"


def first_explanation(result_text: str) -> str:
    """The first useful lines of CodeLab's feedback: its first explanation and, for a compile error,
    the first compiler error. Enough to act on without the full page text."""
    head = result_text.split("Your Submission", 1)[0]
    lines = [l.strip() for l in head.splitlines()]
    if COMPILE_HEADING.search(head):
        start = next(i for i, l in enumerate(lines) if COMPILE_HEADING.search(l))
        explanation = next((l for l in lines[start + 1:]
                            if l not in _NOISE and not l.startswith("Compilation Error")), "")
        compiler = next((l for l in lines if re.search(r"error:", l)), "")
        parts = [f"CodeLab: {explanation}" if explanation else "CodeLab gave no written explanation"]
        if compiler:
            parts.append(f"Compiler: {compiler}")
        return "\n".join(parts)
    # Logical errors come as a list ("Nothing should be printed to stdout", "Unexpected: System",
    # "You should use: stdin", ...). Keep the whole list: a retry needs every item, not just the first.
    shown = [l for l in lines if l not in _NOISE and not l.startswith("Use the up or down")]
    shown = [l for l in shown if not re.fullmatch(r"(?:Your Submission|Test Case (?:List|Table)).*", l)][:15]
    return "\n".join(shown) if shown else "CodeLab gave no readable feedback"


def looks_accepted(feedback: str) -> bool:
    return bool(ACCEPT_RE.search(feedback)) and not REJECT_RE.search(feedback)


def analyze(feedback: str, local_failures: List[CaseResult]) -> List[str]:
    tips: List[str] = []
    low = feedback.lower()
    for pattern, tip in RULES:
        if re.search(pattern, low) and tip not in tips:
            tips.append(tip)
    for r in local_failures[:3]:
        detail = r.error.splitlines()[0] if r.error else ""
        tips.append(f"Local check fails: expected {r.expected!r}, got {r.actual.strip()!r}"
                    + (f" ({detail})" if detail else "") + ".")
    if not local_failures and feedback.strip() and not looks_accepted(feedback):
        tips.append("Local samples pass but CodeLab rejects the answer: the hidden tests probably cover "
                    "other inputs or the exact output format.")
    if not tips:
        tips.append("No known pattern matched. Read the full feedback text and compare it with the instructions.")
    return tips
