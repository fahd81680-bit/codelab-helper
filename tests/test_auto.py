"""Simulated-grading tests for the auto loop. No browser, no lab, no submissions.

Pages are built from the real captured text (tests/fixtures). Solving, the sample check, and the
compile check run for real (javac/java); the LLM is a fake returning scripted code.
"""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from codelab_assistant.answer import check_answer
from codelab_assistant.browser import ChangedPage, GradingTimeout
from codelab_assistant.cli import run_auto
from codelab_assistant.extract import entry_problem, parse_panel
from codelab_assistant.feedback import grade
from codelab_assistant.runner import find_jdk, validate
from codelab_assistant.solver import Solver
from codelab_assistant.store import Store
from tests.test_answer import (FULL_CLASS_20505, INSTR_20504, INSTR_20505, METHOD_20504, STATEMENT_20505,
                               bare_page)

FIX = Path(__file__).parent / "fixtures"
GOOD = 'System.out.println("Hello, world");'
BAD = 'System.out.println("nope");'
BROKEN = "int x = ;"
CORRECT = "Print Results\nContent Support\nCorrect!\nThat was great!\nYour Submission\nClick to collapse.\n" + GOOD
REJECTED = "Print Results\nIncorrect. Wrong answer.\nYour Submission\nClick to collapse.\n" + GOOD
TOPIC = "Exercises\n20503\n, not attempted\n20504\n, not attempted\n"


def have_jdk():
    try:
        find_jdk()
        return True
    except RuntimeError:
        return False


def page(ex_id, status="not attempted", samples=True):
    """Work-area text built from the captured 20503 page, with a different id and status."""
    text = (FIX / "lab_20503.txt").read_text(encoding="utf-8")
    text = text.replace("20503", ex_id).replace(", not attempted", f", {status}")
    if not samples:
        text = text.split("Sample Run #", 1)[0] + "Submit\n"
    return text


CHOICES_60055 = ["Machine languages can be used to express algorithms.",
                 "Machine languages can be used to write programs that can run on any machine.",
                 "Machine language consists of zeros and ones.",
                 "Machine language is produced by compilers."]  # from the captured 60055 page


def choice_page(ex_id, marker=""):
    return (f"Exercise {ex_id}\n, not attempted\nDue: 12/15/26\nWhich statement is NOT true:{marker}\n"
            + "\n".join(CHOICES_60055) + "\nSubmit\n")


def controls_for(text):
    """The controls the live page would show for this text (what the snapshot reads)."""
    images = 1 if "figure below" in text else 0
    if "Instructions for" in text:
        return {"ace": True, "ace_value": "", "inputs": [], "images": images}
    if "Which statement" in text:
        labels = [""] * 4 if "UNLABELED" in text else CHOICES_60055
        return {"inputs": [{"type": "radio", "name": "00001-60055_0", "label": l} for l in labels], "images": images}
    if "Files containing" in text:
        return {"inputs": [{"type": "text", "name": "00001-60163_0"}], "images": images}
    return {"inputs": [], "images": images}


def fill_page():
    return (FIX / "fill_60163.txt").read_text(encoding="utf-8")


class FakeBrowser:
    """Scripted lab. Records every submit. A submitted page is marked correct, as the grader does."""

    def __init__(self, pages, results, timeout_ids=()):
        self.pages, self.idx = list(pages), 0
        self.results, self.timeout_ids = dict(results), set(timeout_ids)
        self.submits, self.sent, self.nexts, self.captured = [], [], 0, []

    def panel_text(self):
        return self.pages[self.idx]

    def read_current(self):
        return parse_panel(self.panel_text(), controls_for(self.panel_text()))

    def next_exercise(self):
        self.nexts += 1
        if self.idx + 1 >= len(self.pages):
            raise ValueError("no next page")
        self.idx += 1
        return parse_panel(self.panel_text(), controls_for(self.panel_text()))

    def capture(self, path):
        self.captured.append(str(path))
        return path

    def live_controls(self, text):
        """What the snapshot reads at entry time (tests override this to simulate a changed page)."""
        return controls_for(text)

    def submit(self, ex, answer):
        text = self.panel_text()
        problem = entry_problem(ex, text, self.live_controls(text))  # the same check the browser makes
        if problem:
            raise ChangedPage(problem)
        current = parse_panel(text).id
        self.submits.append(current)
        self.sent.append(answer)  # the exact text that reached the answer control
        if current in self.timeout_ids:
            raise GradingTimeout("No grading result within 45s. The page was left open so you can check it.")
        result = self.results[current]
        if grade(result) == "correct":
            self.pages[self.idx] = self.pages[self.idx].replace(", not attempted", ", correct") \
                                                       .replace(", incorrect", ", correct")
        return result


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def complete(self, messages, max_tokens=2000):
        self.calls += 1
        reply = self.replies[min(self.calls - 1, len(self.replies) - 1)]
        return f"```java\n{reply}\n```"


@unittest.skipUnless(have_jdk(), "no JDK available")
class AutoLoopTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def run_loop(self, browser, *replies, max_submissions=10):
        llm = FakeLLM(*(replies or (GOOD,)))
        solver = Solver(self.store, lambda code, ex: validate(code, ex, 5), llm, 2,
                        check=lambda ex, code: check_answer(ex, code))
        out = io.StringIO()
        with redirect_stdout(out):
            summary = run_auto(browser, solver, self.store, max_submissions, out=print)
        return summary, llm

    def test_happy_path_accepts_each_once_and_stops_at_limit(self):
        b = FakeBrowser([page("20503"), page("20504"), page("20505")],
                        {"20503": CORRECT, "20504": CORRECT, "20505": CORRECT})
        sm, _ = self.run_loop(b, max_submissions=2)
        self.assertEqual(b.submits, ["20503", "20504"])
        self.assertEqual(sm.accepted, ["20503", "20504"])
        self.assertIn("reached the limit", sm.reason)

    def test_no_limit_runs_to_the_end_of_the_lab(self):
        b = FakeBrowser([page("20503"), page("20504"), page("20505")],
                        {"20503": CORRECT, "20504": CORRECT, "20505": CORRECT})
        sm, _ = self.run_loop(b, max_submissions=0)
        self.assertEqual(sm.accepted, ["20503", "20504", "20505"])
        self.assertEqual(sm.reason, "reached the end of the lab")

    def test_already_correct_is_skipped_without_submitting(self):
        b = FakeBrowser([page("20503", status="correct"), page("20504")], {"20504": CORRECT})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20504"])
        self.assertEqual(sm.skipped, ["20503"])
        self.assertEqual(sm.accepted, ["20504"])

    def test_rejected_answer_stops_and_leaves_page_open(self):
        b = FakeBrowser([page("20503"), page("20504")], {"20503": REJECTED})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20503"])
        self.assertEqual(b.nexts, 0)
        self.assertIn("graded 'rejected'", sm.reason)
        self.assertTrue(any(ex == "20503" and why.startswith("graded 'rejected'") for ex, why in sm.attention))

    def test_unclear_result_stops(self):
        b = FakeBrowser([page("20503")], {"20503": "Print Results\nSomething else\nYour Submission\nx"})
        sm, _ = self.run_loop(b)
        self.assertIn("graded 'unclear'", sm.reason)

    def test_multiple_choice_is_answered_with_one_option(self):
        b = FakeBrowser([choice_page("60055"), page("20503")], {"60055": CORRECT, "20503": CORRECT})
        sm, llm = self.run_loop(b, "2", GOOD)
        self.assertEqual(b.sent[0], "2")
        self.assertEqual(sm.accepted, ["60055", "20503"])

    def test_choice_reply_that_is_not_an_option_number_is_not_submitted(self):
        b = FakeBrowser([choice_page("60055"), page("20503")], {"20503": CORRECT})
        sm, _ = self.run_loop(b, "7", "The second one", GOOD)  # out of range, then not a number
        self.assertNotIn("60055", b.submits)
        self.assertTrue(any(ex == "60055" for ex, _ in sm.attention))
        self.assertEqual(sm.accepted, ["20503"])

    def test_unreadable_choices_are_left_untouched(self):
        b = FakeBrowser([choice_page("60055", " UNLABELED"), page("20503")], {"20503": CORRECT})
        sm, llm = self.run_loop(b, GOOD)
        self.assertNotIn("60055", b.submits)
        self.assertIn(("60055", "could not read all the answer choices; nothing submitted"), sm.attention)
        self.assertEqual(sm.accepted, ["20503"])

    def test_choices_that_change_before_entry_are_not_selected(self):
        class Shuffled(FakeBrowser):
            def live_controls(self, text):  # by entry time, the first two choices have swapped places
                c = controls_for(text)
                labels = [CHOICES_60055[1], CHOICES_60055[0]] + CHOICES_60055[2:]
                c["inputs"] = [dict(i, label=l) for i, l in zip(c["inputs"], labels)]
                return c

        b = Shuffled([choice_page("60055")], {"60055": CORRECT})
        sm, _ = self.run_loop(b, "2")
        self.assertEqual(b.sent, [])
        self.assertTrue(any("answer choices changed" in why for _, why in sm.attention))

    def test_sample_failure_is_recorded_and_run_continues(self):
        b = FakeBrowser([page("20503"), page("20504")], {"20504": CORRECT})
        # Both LLM attempts for 20503 fail the sample check (one repair round); 20504 then passes.
        sm, _ = self.run_loop(b, BAD, BAD, GOOD)
        self.assertNotIn("20503", b.submits)
        self.assertTrue(any(ex == "20503" for ex, _ in sm.attention))
        self.assertEqual(sm.accepted, ["20504"])

    def test_grading_timeout_stops_and_leaves_page(self):
        b = FakeBrowser([page("20503"), page("20504")], {}, timeout_ids={"20503"})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20503"])
        self.assertEqual(b.nexts, 0, "a timed-out page must not be navigated away from")
        self.assertIn("No grading result", sm.reason)

    def test_id_not_changing_after_accept_stops(self):
        b = FakeBrowser([page("20503"), page("20503")], {"20503": CORRECT})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20503"])
        self.assertIn("ID did not change", sm.reason)

    def test_topic_page_is_skipped(self):
        b = FakeBrowser([TOPIC, page("20503")], {"20503": CORRECT})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20503"])
        self.assertEqual(sm.accepted, ["20503"])

    def test_incorrect_exercise_gets_one_fresh_answer(self):
        # A previously validated (cached) answer exists. The retry must not reuse it.
        self.store.cache_put(page_key("20503"), GOOD, True, "llm")
        b = FakeBrowser([page("20503", status="incorrect")], {"20503": CORRECT})
        sm, llm = self.run_loop(b)
        self.assertEqual(llm.calls, 1, "a retry asks the LLM for a fresh answer")
        self.assertEqual(b.submits, ["20503"])
        self.assertEqual(sm.accepted, ["20503"])

    def test_incorrect_retry_rejected_again_stops_without_second_submit(self):
        b = FakeBrowser([page("20503", status="incorrect"), page("20504")], {"20503": REJECTED})
        sm, _ = self.run_loop(b)
        self.assertEqual(b.submits, ["20503"])
        self.assertEqual(b.nexts, 0)
        self.assertIn("graded 'rejected'", sm.reason)

    def test_no_sample_exercise_is_submitted_only_after_it_compiles(self):
        b = FakeBrowser([page("20504", samples=False)], {"20504": CORRECT})
        sm, llm = self.run_loop(b, BROKEN, GOOD)
        self.assertEqual(llm.calls, 2, "the second answer is requested after the compile error")
        self.assertEqual(b.submits, ["20504"])
        self.assertEqual(sm.accepted, ["20504"])

    def test_no_sample_exercise_that_never_compiles_is_not_submitted(self):
        b = FakeBrowser([page("20504", samples=False), page("20505")], {"20505": CORRECT})
        # 20504 gets two broken answers; 20505 then gets a good one.
        sm, _ = self.run_loop(b, BROKEN, BROKEN, GOOD)
        self.assertNotIn("20504", b.submits)
        self.assertTrue(any(ex == "20504" and "does not compile" in why for ex, why in sm.attention))
        self.assertEqual(sm.accepted, ["20505"])

    def test_20505_full_class_is_caught_and_the_statement_is_submitted(self):
        b = FakeBrowser([bare_page("20505", INSTR_20505)], {"20505": CORRECT})
        sm, _ = self.run_loop(b, FULL_CLASS_20505, STATEMENT_20505)
        self.assertEqual(len(b.sent), 1)
        self.assertEqual(b.sent[0].strip(), STATEMENT_20505)
        self.assertNotIn("class", b.sent[0])
        self.assertEqual(sm.accepted, ["20505"])

    def test_20505_full_class_twice_is_not_submitted_and_the_run_moves_on(self):
        b = FakeBrowser([bare_page("20505", INSTR_20505), bare_page("20504", INSTR_20504)], {"20504": CORRECT})
        sm, _ = self.run_loop(b, FULL_CLASS_20505, FULL_CLASS_20505, METHOD_20504)
        self.assertEqual(b.submits, ["20504"])
        self.assertTrue(any(ex == "20505" and "class declaration" in why for ex, why in sm.attention))
        self.assertEqual(sm.accepted, ["20504"])

    def test_20504_main_method_is_submitted_as_a_method(self):
        b = FakeBrowser([bare_page("20504", INSTR_20504)], {"20504": CORRECT})
        sm, _ = self.run_loop(b, METHOD_20504)
        self.assertEqual(b.submits, ["20504"])
        self.assertIn("public static void main(String[] args)", b.sent[0])
        self.assertNotIn("class", b.sent[0])
        self.assertEqual(sm.accepted, ["20504"])

    def test_codelab_compile_error_stops_and_shows_its_first_explanation(self):
        compile_text = (FIX / "compile_error_20505.txt").read_text(encoding="utf-8")
        b = FakeBrowser([bare_page("20505", INSTR_20505), bare_page("20504", INSTR_20504)],
                        {"20505": compile_text})
        sm, _ = self.run_loop(b, STATEMENT_20505)
        self.assertEqual(b.submits, ["20505"])
        self.assertEqual(b.nexts, 0, "the page stays on the compile error")
        self.assertIn("compilation error", sm.reason)
        why = dict(sm.attention)["20505"]
        self.assertIn("There is no need for a main method", why)
        self.assertIn("Harness.java:8: error: illegal start of expression", why)
        self.assertIn("There is no need for a main method", sm.text())

    def test_fill_in_question_is_answered_and_graded(self):
        b = FakeBrowser([fill_page()], {"60163": CORRECT})
        sm, llm = self.run_loop(b, "java")
        self.assertEqual(b.sent, ["java"])
        self.assertEqual(sm.accepted, ["60163"])

    def test_page_that_changes_before_entry_is_not_typed_into(self):
        class Drifting(FakeBrowser):
            def submit(self, ex, answer):
                self.pages[self.idx] = bare_page("20505", INSTR_20505)  # the page moves on just before entry
                return super().submit(ex, answer)

        b = Drifting([fill_page()], {"60163": CORRECT})
        sm, _ = self.run_loop(b, "java")
        self.assertEqual(b.sent, [])
        self.assertIn("changed before anything was typed", sm.reason)
        self.assertTrue(any("now shows exercise 20505" in why for ex, why in sm.attention))

    def test_unknown_answer_control_is_left_untouched(self):
        text = "Exercise 20599\n, not attempted\nDue: 12/15/26\nSome question with no box\nSubmit\n"
        b = FakeBrowser([text, page("20503")], {"20503": CORRECT})
        sm, _ = self.run_loop(b)
        self.assertNotIn("20599", b.submits)
        self.assertTrue(any(ex == "20599" and "could not tell how to answer" in why for ex, why in sm.attention))
        self.assertEqual(sm.accepted, ["20503"])

    def test_exercise_with_an_image_is_left_untouched_and_captured(self):
        b = FakeBrowser([bare_page("20599", "Look at the figure below and write a statement that prints its label.")], {})
        sm, llm = self.run_loop(b, GOOD)
        self.assertEqual(b.submits, [])
        self.assertEqual(llm.calls, 0)
        self.assertTrue(any(ex == "20599" and "image" in why and "Screenshot" in why for ex, why in sm.attention))
        self.assertEqual(len(b.captured), 1)

    def test_summary_text_lists_all_three_groups(self):
        b = FakeBrowser([page("20503", status="correct"), choice_page("60055"), page("20504")],
                        {"20504": CORRECT})
        sm, _ = self.run_loop(b)
        text = sm.text()
        self.assertIn("Accepted (1): 20504", text)
        self.assertIn("Skipped, already correct (1): 20503", text)
        self.assertIn("Needs your attention (1):", text)
        self.assertIn("60055", text)


def page_key(ex_id):
    from codelab_assistant.extract import parse_panel as _p
    return _p(page(ex_id)).key


class GradeTests(unittest.TestCase):
    def test_grade_helper(self):
        self.assertEqual(grade(CORRECT), "correct")
        self.assertEqual(grade(REJECTED), "rejected")
        self.assertEqual(grade("Print Results\nSomething"), "unclear")
        self.assertEqual(grade(""), "unclear")


if __name__ == "__main__":
    unittest.main()
