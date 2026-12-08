"""Solution sourcing: cache -> hand-written file -> LLM (capped, one repair round).

Every candidate passes the gate (format rules + compile check in CodeLab's context) before it
counts as a solution. Exercises with samples must also pass the samples. Exercises without
samples count as solved once the gate passes.
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from .answer import (CLASS, EXPRESSION, METHOD, PROGRAM, STATEMENT, expected_format, given_names,
                     runnable_source)
from .extract import Exercise
from .runner import CaseResult, all_passed
from .store import Store

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
FENCE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)
FORMAT_HINT = {
    STATEMENT: "Reply with only the statement(s) that go inside main. Do not write a class, a method, or import lines.",
    EXPRESSION: "Reply with only the expression itself: no semicolon, no declaration, no statement.",
    METHOD: "Reply with only the complete method, including its signature. Do not write a class or import lines.",
    PROGRAM: "Reply with the complete class, including its main method.",
    CLASS: "Reply with only the complete class definition.",
}
# How CodeLab grades, from its own feedback ("There is no need to declare ...", "Writing a class is not
# appropriate ...", "variable drivingAge is already defined").
CODELAB_RULES = (
    "You answer CodeLab exercises for an introductory Java course (Think Java). CodeLab compiles your answer "
    "inside its own code. Rules:\n"
    "- Variables, objects and methods the question says are given, declared, or already exist are declared by "
    "CodeLab. Use them; never declare them again.\n"
    "- Write exactly the kind of code asked for: a statement, an expression, a method, a class, or a program. "
    "Never add a class, a main method, or imports unless the question asks for them.\n"
    "- Output must match the question exactly, including spacing, punctuation, capitalization and newlines.\n"
    "- To read input, use the Scanner variable the question names (such as stdin). Never create a new Scanner.\n"
    "- Don't use try/catch or try-with-resources unless the question asks; the question handles exceptions. "
    "Close files and writers by calling close() yourself (close() also flushes a PrintWriter).\n"
    "- Prefer the simplest classes the question names: PrintWriter for writing files, Scanner for reading them.\n"
    "- A method the question says is defined in the same class is called by its name alone, e.g. "
    "printTodaysDate(); or printStars(n); never this.method(), ClassName.method(), or a new object. Don't define "
    "that method yourself. Cast an argument when its type doesn't match the parameter (printStars((int) x);).\n"
    "- Print only what the question asks you to print. If it only asks you to read or assign a value, print nothing.\n"
    "- Use only what an introductory course has covered when a simpler construct works.")


def extract_code(reply: str) -> str:
    m = FENCE.search(reply)
    return (m.group(1) if m else reply).strip() + "\n"


class LLMClient:
    """Minimal OpenAI Chat Completions client over urllib (no SDK)."""

    def __init__(self, api_key: str, model: str, timeout: float = 90.0):
        self.api_key, self.model, self.timeout = api_key, model, timeout

    def complete(self, messages: list, max_tokens: int = 2000) -> str:
        body = json.dumps({"model": self.model, "max_completion_tokens": max_tokens, "messages": messages}).encode("utf-8")
        req = urllib.request.Request(
            OPENAI_URL, data=body, method="POST",
            headers={"content-type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.load(resp)
        return data["choices"][0]["message"]["content"]


def answer_from_reply(ex: Exercise, reply: str) -> str:
    """The text to submit: the code block for code, or the bare text for a fill-in answer."""
    if ex.kind == "fill":
        m = FENCE.search(reply)
        text = (m.group(1) if m else reply).strip()
        if len(ex.answer_names) > 1:
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            return "\n".join(re.sub(r"^(?:\[?answer box \d+\]?|\d+[.):])\s*", "", l, flags=re.I).strip("\"'").strip()
                             for l in lines)
        return text.strip("\"'").strip()
    if ex.kind == "choice":  # leading option number(s), e.g. '2', '2) ...', or '1, 3'
        m = FENCE.search(reply)
        text = (m.group(1) if m else reply).strip()
        nums = re.match(r"^\s*(\d+(?:\s*,\s*\d+)*)", text)
        return ",".join(x.strip() for x in nums.group(1).split(",")) if nums else text
    return extract_code(reply)


def build_prompt(ex: Exercise) -> str:
    prompt = _question_prompt(ex)
    if ex.history:  # lessons from earlier runs: failed answers and CodeLab's feedback, accepted answers nearby
        prompt += "\n\nWhat earlier attempts showed:\n" + ex.history
    if ex.feedback:  # a retry: CodeLab graded an earlier answer and did not accept it
        prompt += ("\n\nCodeLab did not accept the previous answer. Write a corrected answer in the same reply "
                   "format.\n" + ex.feedback)
    return prompt


def _question_prompt(ex: Exercise) -> str:
    if ex.kind == "choice":
        options = "\n".join(f"{i}. {o}" for i, o in enumerate(ex.options, 1))
        how = ("Reply with only the numbers of every correct option, separated by commas." if ex.multi
               else "Reply with only the number of the one correct option.")
        return (f"Answer this multiple-choice question. {how}\n\n"
                f"Exercise {ex.title}\n\n{ex.instructions}\n\nOptions:\n{options}")
    if ex.kind == "fill":
        if len(ex.answer_names) > 1:
            return (f"Answer this question. It has {len(ex.answer_names)} answer boxes, marked [answer box 1], "
                    "[answer box 2], and so on. Reply with exactly one line per box, in order, containing only "
                    "the text for that box: no numbering, no quotes, no explanation.\n\n"
                    f"Exercise {ex.title}\n\n{ex.instructions}")
        return ("Answer this question. Reply with only the text that goes in the answer box: no quotes, "
                "no explanation.\n\n" f"Exercise {ex.title}\n\n{ex.instructions}")
    hint = FORMAT_HINT.get(expected_format(ex.instructions), "Reply with only the code the instructions ask for.")
    parts = ["Solve this Java exercise. Reply with one ```java code block and nothing else. " + hint,
             f"Exercise {ex.title}\n\n{ex.instructions}"]
    given = given_names(ex.instructions)
    if given:
        parts.append("Already declared by CodeLab (do not declare): " + ", ".join(given))
    for i, e in enumerate(ex.examples, 1):
        parts.append(f"Sample run {i} output (exact):\n{e['output']}")
    if ex.starter.strip():
        parts.append(f"Code already in the answer box:\n{ex.starter}")
    return "\n\n".join(parts)


def repair_prompt(results: List[CaseResult], problem: str = "") -> str:
    lines = []
    if problem:
        lines.append(f"The answer cannot be submitted: {problem}")
    if results:
        lines.append("The program failed these local checks:")
        for r in [r for r in results if not r.passed][:3]:
            lines.append(f"Input:\n{r.input[:300]}\nExpected output:\n{r.expected[:300]}\nGot:\n{r.actual[:300]}"
                         + (f"\nCompiler or runtime error:\n{r.error[-400:]}" if r.error else "")
                         + ("\n(timed out)" if r.timed_out else ""))
    lines.append("Reply with the full corrected answer in one ```java code block and nothing else.")
    return "\n\n".join(lines)


@dataclass
class Candidate:
    code: str
    source: str
    results: List[CaseResult] = field(default_factory=list)
    llm_calls: int = 0
    compiled: bool = False  # the gate passed: the text fits the question and compiles in CodeLab's context
    problem: str = ""  # why this text may not be submitted; empty if it may

    @property
    def passed(self) -> bool:
        """Ready to submit: no problem, and the samples pass (or, with no samples, the gate passed)."""
        if self.problem or not self.compiled:
            return False
        return all_passed(self.results) if self.results else True


class Solver:
    def __init__(self, store: Store, validate: Callable[[str, list], List[CaseResult]],
                 llm: Optional[object], max_llm_calls: int = 2,
                 check: Optional[Callable[[Exercise, str], Tuple[bool, str]]] = None):
        self.store, self.validate, self.llm, self.max_llm_calls = store, validate, llm, max_llm_calls
        self.check = check  # (exercise, code) -> (ok, reason). None means no gate (tests only).

    def gate(self, ex: Exercise, code: str) -> Tuple[bool, str]:
        return (True, "") if self.check is None else self.check(ex, code)

    def _judge(self, ex: Exercise, code: str, source: str, calls: int = 0) -> Candidate:
        ok, reason = self.gate(ex, code)
        if not ok:
            return Candidate(code, source, [], calls, compiled=False, problem=reason)
        program = runnable_source(ex, code)  # None when the sample can't be checked here
        results = self.validate(program, ex.examples) if program else []
        return Candidate(code, source, results, calls, compiled=True)

    def solve(self, ex: Exercise, fresh: bool = False) -> Optional[Candidate]:
        """fresh=True skips the cache, so a retry gets a new answer instead of the one that was rejected."""
        cached = None if fresh else self.store.cache_get(ex.key)
        if cached and cached.get("validated"):
            cand = self._judge(ex, cached["code"], "cache")
            if cand.passed:
                return cand  # a cached answer that no longer fits the format is not reused

        manual = self.store.home / "solutions" / f"{ex.id}.java"
        if manual.exists():
            return self._judge(ex, manual.read_text(encoding="utf-8"), "manual")

        if self.llm is None:
            return None
        messages = [{"role": "system", "content": CODELAB_RULES}, {"role": "user", "content": build_prompt(ex)}]
        best: Optional[Candidate] = None
        calls = 0
        while calls < self.max_llm_calls:
            reply = self.llm.complete(messages)
            calls += 1
            best = self._judge(ex, answer_from_reply(ex, reply), "llm", calls)
            if best.passed:
                break
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": repair_prompt(best.results, best.problem)}]
        self.store.cache_put(ex.key, best.code, best.passed, "llm")
        return best
