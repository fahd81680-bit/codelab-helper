"""Tests on real data: page text captured from the live lab page, and the real local JDK."""
import tempfile
import unittest
from pathlib import Path

from codelab_assistant.extract import decode_stdout, parse_panel
from codelab_assistant.feedback import analyze, looks_accepted
from codelab_assistant.runner import all_passed, find_jdk, prepare, validate
from codelab_assistant.solver import Solver
from codelab_assistant.store import Store

FIX = Path(__file__).parent / "fixtures"
HELLO = 'System.out.println("Hello, world");'


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def have_jdk() -> bool:
    try:
        find_jdk()
        return True
    except RuntimeError:
        return False


class ParseTests(unittest.TestCase):
    def test_code_exercise_from_live_page_text(self):
        ex = parse_panel(fixture("lab_20503.txt"))
        self.assertEqual(ex.id, "20503")
        self.assertEqual(ex.kind, "code")
        self.assertEqual(ex.title, "20503: 1.4: The hello world program")
        self.assertIn("Write a statement that prints Hello, world", ex.instructions)
        self.assertNotIn("Click to collapse", ex.instructions)
        self.assertEqual(ex.examples, [{"input": "", "output": "Hello, world"}])
        self.assertEqual(ex.sample_count, 1)

    def test_multiple_choice_needs_radio_controls(self):
        radios = {"inputs": [{"type": "radio", "name": "00001-60055_0"}]}
        ex = parse_panel(fixture("lab_60055_choice.txt"), radios)
        self.assertEqual((ex.id, ex.kind, ex.examples), ("60055", "choice", []))

    def test_missing_heading_is_never_multiple_choice(self):
        ex = parse_panel(fixture("lab_60055_choice.txt"))  # text only, no controls
        self.assertEqual(ex.kind, "unknown")

    def test_code_exercise_without_samples_is_code(self):
        text = "Exercise 20504\n, not attempted\nDue: 12/15/26\nInstructions for 20504\nClick to collapse.\n\nWrite a complete main method.\nSubmit\n"
        ex = parse_panel(text)
        self.assertEqual((ex.kind, ex.examples), ("code", []))
        self.assertIn("Write a complete main method.", ex.instructions)

    def test_rejects_text_without_an_exercise(self):
        with self.assertRaises(ValueError):
            parse_panel("Jump to your answer\nStatus counts: 0\nThink Java\nExercises\n20503\n, not attempted")

    def test_invisible_markers_decode(self):
        self.assertEqual(decode_stdout(["Hello,", "•", "world", "↵"]), "Hello, world")


class FeedbackTests(unittest.TestCase):
    def test_graded_page_is_accepted(self):
        text = fixture("lab_20503_graded.txt")
        self.assertIn("Print Results", text)
        self.assertTrue(looks_accepted("Correct!\nThat was great!"))
        self.assertFalse(looks_accepted("Incorrect. Try again."))

    def test_known_java_errors_map_to_hints(self):
        tips = analyze("error: cannot find symbol\n  symbol: variable x", [])
        self.assertTrue(any("Undefined name" in t for t in tips))
        tips = analyze("Exception in thread \"main\" java.util.NoSuchElementException", [])
        self.assertTrue(any("more input" in t for t in tips))


@unittest.skipUnless(have_jdk(), "no JDK available")
class JavaRunnerTests(unittest.TestCase):
    def examples(self, out):
        return [{"input": "", "output": out}]

    def test_statement_answer_is_wrapped_and_passes(self):
        self.assertTrue(all_passed(validate(HELLO + "\n", self.examples("Hello, world"), 5)))

    def test_wrong_output_fails(self):
        res = validate('System.out.println("hi");', self.examples("Hello, world"), 5)
        self.assertFalse(all_passed(res))
        self.assertEqual(res[0].actual.strip(), "hi")

    def test_compile_error_is_reported(self):
        res = validate("int x = ;", self.examples("1"), 5)
        self.assertFalse(res[0].passed)
        self.assertIn("error", res[0].error)

    def test_infinite_loop_times_out(self):
        res = validate("while (true) { }", self.examples("x"), 1)
        self.assertTrue(res[0].timed_out)

    def test_full_class_keeps_its_name(self):
        cls, text = prepare("public class Hello { public static void main(String[] a) { } }")
        self.assertEqual(cls, "Hello")
        self.assertEqual(prepare(HELLO)[0], "Main")


@unittest.skipUnless(have_jdk(), "no JDK available")
class SolverTests(unittest.TestCase):
    class FakeLLM:
        def __init__(self, replies):
            self.replies, self.calls = list(replies), 0

        def complete(self, messages, max_tokens=2000):
            self.calls += 1
            return self.replies.pop(0)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name))
        self.ex = parse_panel(fixture("lab_20503.txt"))
        self.validate = lambda code, ex: validate(code, ex, 5)

    def tearDown(self):
        self._tmp.cleanup()

    def test_llm_repair_then_cache_without_new_requests(self):
        llm = self.FakeLLM(["```java\nSystem.out.println(\"hi\");\n```",
                            f"```java\n{HELLO}\n```"])
        cand = Solver(self.store, self.validate, llm, 2).solve(self.ex)
        self.assertEqual((cand.source, cand.passed, cand.llm_calls), ("llm", True, 2))
        again = Solver(self.store, self.validate, llm, 2).solve(self.ex)
        self.assertEqual(again.source, "cache")
        self.assertEqual(llm.calls, 2)

    def test_llm_budget_is_capped(self):
        llm = self.FakeLLM(['```java\nSystem.out.println("hi");\n```'] * 5)
        cand = Solver(self.store, self.validate, llm, 2).solve(self.ex)
        self.assertEqual(llm.calls, 2)
        self.assertFalse(cand.passed)

    def test_no_llm_no_file_returns_none(self):
        self.assertIsNone(Solver(self.store, self.validate, None).solve(self.ex))


class StoreTests(unittest.TestCase):
    def test_progress_persists(self):
        with tempfile.TemporaryDirectory() as d:
            Store(Path(d)).update_exercise("20503", title="T", status="drafted", attempts=0)
            self.assertEqual(Store(Path(d)).get_exercise("20503")["status"], "drafted")


if __name__ == "__main__":
    unittest.main()
