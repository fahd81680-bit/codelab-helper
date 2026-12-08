"""Offline tests for the answer format check. No browser and no submissions.

20505 is the statement case and 20504 the main-method case. The instruction text is copied from
the saved progress file. The page layout is built the same way as the captured pages, minus the
sample block, since neither exercise has a sample run.
"""
import tempfile
import unittest
from pathlib import Path

from codelab_assistant.answer import (METHOD, PROGRAM, STATEMENT, check_answer, expected_format, given_declarations,
                                      given_names,
                                      submission_problem)
from codelab_assistant.extract import classify, entry_problem, parse_panel
from codelab_assistant.feedback import first_explanation, grade
from codelab_assistant.runner import find_jdk
from codelab_assistant.solver import Solver, answer_from_reply, build_prompt
from codelab_assistant.store import Store

FIX = Path(__file__).parent / "fixtures"
INSTR_20503 = ("Write a statement that prints Hello, world to  the screen.\nAdditional Notes: Regarding your code's "
               "standard output, CodeLab will check for case errors and will check whitespace (tabs, spaces, "
               "newlines) exactly except that it will ignore all trailing whitespace.")
INSTR_20504 = ("Write a complete main method that prints Hello, world to the screen.\nAdditional Notes: Regarding "
               "your code's standard output, CodeLab will check for case errors but will ignore whitespace (tabs, "
               "spaces, newlines) altogether.")
INSTR_20505 = ("Suppose your name was Alan Turing. Write a statement that would print your last name, followed by a "
               "comma, followed by a space, your first name, and then a newline.\nAdditional Notes: Regarding your "
               "code's standard output, CodeLab will check for case errors and will check whitespace (tabs, spaces, "
               "newlines) exactly.")
INSTR_20515 = ("Write a complete program whose class name is Hello and that displays Hello, world on the screen.\n"
               "Additional Notes:\nYour class should be named Hello.")

# The full-class answer CodeLab rejected for 20505 (from the Your Submission block of that run).
FULL_CLASS_20505 = ('public class Main {\n\n    public static void main(String[] args) {\n\n'
                    '        System.out.println("Turing, Alan");\n\n    }\n\n}\n')
# The saved 20503 draft: a full class for a question that asks for a statement.
SAVED_DRAFT_20503 = ('public class Main {\n    public static void main(String[] args) {\n'
                     '        System.out.println("Hello, world");\n    }\n}\n')
STATEMENT_20505 = 'System.out.println("Turing, Alan");'
INSTR_20591 = ("Given an int variable drivingAge that has already been declared, write a statement that assigns "
               "the value 17 to drivingAge.")
METHOD_20504 ='public static void main(String[] args) {\n    System.out.println("Hello, world");\n}'


def bare_page(ex_id, instructions, status="not attempted"):
    """A work-area text for an exercise with no sample run."""
    return (f"Exercise {ex_id}\n, {status}\nThink Java by Downey and Mayfield\n"
            f"Chapter 1: The way of the program\n1.4: The hello world program\nDue: 12/15/26\n"
            f"Instructions for {ex_id}\nClick to collapse.\n\n{instructions}\n\n"
            "Use the up or down arrow keys to change the height.\nSubmit\nHistory:\n(No Submissions)\n")


def exercise(ex_id, instructions):
    return parse_panel(bare_page(ex_id, instructions))


def have_jdk():
    try:
        find_jdk()
        return True
    except RuntimeError:
        return False


class FormatRuleTests(unittest.TestCase):
    def test_expected_format_from_instructions(self):
        self.assertEqual(expected_format(INSTR_20503), STATEMENT)
        self.assertEqual(expected_format(INSTR_20505), STATEMENT)
        self.assertEqual(expected_format(INSTR_20504), METHOD)
        self.assertEqual(expected_format(INSTR_20515), PROGRAM)

    def test_non_breaking_spaces_in_the_stored_text_are_read(self):
        # The stored 20504 text has U+00A0 between "main" and "method" (from the live page).
        stored = INSTR_20504.replace("main method", "main method")
        self.assertEqual(expected_format(stored), METHOD)

    def test_no_cue_means_statement_and_the_first_named_format_wins(self):
        self.assertEqual(expected_format("Print the number of days in a year."), STATEMENT)
        self.assertEqual(expected_format("Write a statement. Write a complete main method."), STATEMENT)
        self.assertIsNone(expected_format("  "))

    def test_live_questions_without_the_word_statement(self):
        # 20816, 20524 and 20814 as they appeared on the live page (2026-12-07).
        self.assertEqual(expected_format('Assume that the String variable named foreground has already been '
                                         'declared. Assign it the value "red".'), STATEMENT)
        self.assertEqual(expected_format("Declare an integer variable named degreesCelsius."), STATEMENT)
        self.assertEqual(expected_format('Write the declaration of a String variable named foreground and '
                                         'initialize it to "black".'), STATEMENT)
        self.assertEqual(expected_format("Write the definition of a method twice that returns twice its argument."), METHOD)
        self.assertEqual(expected_format("Write the header for a method named max that takes two ints."), METHOD)

    def test_a_method_mentioned_inside_a_statement_question_is_not_a_method_question(self):
        self.assertEqual(expected_format("Write a statement that calls the method sqrt."), STATEMENT)

    def test_statement_rejects_full_class_from_20505_run(self):
        problem = submission_problem(STATEMENT, FULL_CLASS_20505, INSTR_20505)
        self.assertIn("class declaration", problem)

    def test_statement_rejects_method_declaration_and_modifiers(self):
        self.assertIn("public, private or static", submission_problem(STATEMENT, "public int x = 1;"))
        self.assertIn("method declaration", submission_problem(STATEMENT, "void f() { }"))

    def test_keywords_inside_strings_and_comments_are_ignored(self):
        code = 'System.out.println("static class void f(");  // public class Main'
        self.assertEqual(submission_problem(STATEMENT, code), "")

    def test_method_must_have_main_and_no_class(self):
        self.assertIn("does not contain", submission_problem(METHOD, "public static void helper() { }", INSTR_20504))
        self.assertEqual(submission_problem(METHOD, "public static int twice(int x) { return 2 * x; }",
                                            "Write a method named twice that returns twice its argument."), "")
        self.assertIn("no method definition", submission_problem(METHOD, "int x = 2;", "Write a method named twice."))
        self.assertIn("class declaration", submission_problem(METHOD, "class A { " + METHOD_20504 + " }"))
        self.assertEqual(submission_problem(METHOD, METHOD_20504), "")

    def test_program_needs_named_class_and_main(self):
        good = 'class Hello {\n public static void main(String[] args) { System.out.println("Hello, world"); }\n}'
        self.assertEqual(submission_problem(PROGRAM, good, INSTR_20515), "")
        self.assertIn("named Hello", submission_problem(PROGRAM, good.replace("Hello", "Other"), INSTR_20515))

    def test_imports_are_rejected_for_statements_and_methods(self):
        self.assertIn("import", submission_problem(STATEMENT, "import java.util.*;\nSystem.out.println(1);"))


INSTR_20643 = ("printTodaysDate is a method that accepts no arguments and returns no value. Write a statement that "
               "calls printTodaysDate. <EXAMPLE>\nAssume that printTodaysDate is defined in the same class that calls it.")
INSTR_21155 = ("printStars is a method that accepts a single int argument and returns no value. It prints as many stars "
               "as indicated by its argument.\nGiven a variable x of type double that has been given a value, write a "
               "statement that invokes printStars passing x as an argument.\nAssume that printStars is defined in the "
               "same class that calls it.\nAdditional Notes:\nx should not be modified")
INSTR_MAX = ("max is a method that accepts two int arguments and returns the value of the larger one. Two int variables, "
             "population1 and population2, have already been declared and initialized. Write an expression whose value "
             "is the larger of the two. Assume max is defined in the same class.")


@unittest.skipUnless(have_jdk(), "no JDK available")
class CompileInContextTests(unittest.TestCase):
    def test_20643_calling_a_method_defined_in_the_same_class(self):
        ok, reason = check_answer(exercise("20643", INSTR_20643), "printTodaysDate();\n")
        self.assertTrue(ok, reason)
        ok, _ = check_answer(exercise("20643", INSTR_20643), "this.printTodaysDate();\n")
        self.assertFalse(ok)

    def test_21155_argument_must_match_the_described_parameter_type(self):
        ok, reason = check_answer(exercise("21155", INSTR_21155), "printStars((int) x);\n")
        self.assertTrue(ok, reason)
        ok, reason = check_answer(exercise("21155", INSTR_21155), "printStars(x);\n")
        self.assertFalse(ok)
        self.assertIn("lossy conversion", reason)

    def test_a_method_whose_return_type_is_unclear_is_still_callable(self):
        ok, reason = check_answer(exercise("1", INSTR_MAX), "max(population1, population2)\n")
        self.assertTrue(ok, reason)

    def test_method_stubs_are_read_from_the_wording(self):
        from codelab_assistant.answer import given_methods
        self.assertEqual(given_methods(INSTR_20643), {"printTodaysDate": "\tstatic void printTodaysDate() {}\n"})
        self.assertEqual(given_methods(INSTR_21155), {"printStars": "\tstatic void printStars(int p0) {}\n"})
        self.assertEqual(given_names(INSTR_21155), ["x"])

    def test_20505_statement_passes(self):
        ok, reason = check_answer(exercise("20505", INSTR_20505), STATEMENT_20505 + "\n")
        self.assertTrue(ok, reason)

    def test_20505_full_class_draft_is_caught_before_submission(self):
        ok, reason = check_answer(exercise("20505", INSTR_20505), FULL_CLASS_20505)
        self.assertFalse(ok)
        self.assertIn("class declaration", reason)

    def test_statement_syntax_error_is_reported_from_the_harness(self):
        ok, reason = check_answer(exercise("20505", INSTR_20505), 'System.out.println("Turing, Alan")')
        self.assertFalse(ok)
        self.assertIn("does not compile", reason)

    def test_20504_method_passes(self):
        ok, reason = check_answer(exercise("20504", INSTR_20504), METHOD_20504)
        self.assertTrue(ok, reason)

    def test_saved_20503_draft_is_refused_for_reuse(self):
        ok, reason = check_answer(exercise("20503", INSTR_20503), SAVED_DRAFT_20503)
        self.assertFalse(ok)
        self.assertIn("class declaration", reason)

    def test_20591_given_variable_is_used_not_redeclared(self):
        ex = exercise("20591", INSTR_20591)
        ok, reason = check_answer(ex, "drivingAge = 17;")
        self.assertTrue(ok, reason)
        ok, reason = check_answer(ex, "int drivingAge = 17;")
        self.assertFalse(ok)
        self.assertIn("already declared", reason)

    def test_21150_given_variables_after_a_comma_and_an_assumed_class(self):
        instr = ("Assume the availability of a class named Arithmetic that provides a static method, add, that "
                 "accepts two int arguments and returns their sum.\nTwo int variables, euroSales and asiaSales, have "
                 "already been declared and initialized. Another int variable, eurasiaSales, has already been "
                 "declared.\nWrite a statement that calls add to compute the sum of euroSales and asiaSales and "
                 "that stores this value in eurasiaSales.")
        ex = exercise("21150", instr)
        ok, reason = check_answer(ex, "eurasiaSales = Arithmetic.add(euroSales, asiaSales);")
        self.assertTrue(ok, reason)
        ok, reason = check_answer(ex, "int eurasiaSales = Arithmetic.add(euroSales, asiaSales);")
        self.assertFalse(ok)
        self.assertIn("eurasiaSales is already declared", reason)

    def test_expression_is_checked_as_a_value(self):
        ex = exercise("20808", "Write an expression whose value is the sum of 3 and 4.")
        self.assertTrue(check_answer(ex, "3 + 4")[0])
        self.assertIn("semicolon", check_answer(ex, "3 + 4;")[1])

    def test_class_definition_needs_the_named_class(self):
        ex = exercise("20900", "Write the definition of a class named Counter that has an int field count.")
        self.assertTrue(check_answer(ex, "class Counter {\n  int count;\n}")[0])
        self.assertFalse(check_answer(ex, "class Other {\n  int count;\n}")[0])

    def test_empty_instructions_are_refused(self):
        ok, reason = check_answer(exercise("20599", ""), "int x = 1;")
        self.assertFalse(ok)
        self.assertIn("unclear", reason)

    def test_20816_20524_20814_answers(self):
        ex = exercise("20816", 'Assume that the String variable named foreground has already been declared. '
                               'Assign it the value "red".')
        self.assertTrue(check_answer(ex, 'foreground = "red";')[0])
        self.assertFalse(check_answer(ex, 'String foreground = "red";')[0])
        self.assertTrue(check_answer(exercise("20524", "Declare an integer variable named degreesCelsius."),
                                     "int degreesCelsius;")[0])
        self.assertTrue(check_answer(exercise("20814", 'Write the declaration of a String variable named foreground '
                                                       'and initialize it to "black".'), 'String foreground = "black";')[0])

    def test_scanner_questions_20969_20971_20972(self):
        # As they appeared on the live page (2026-12-07), where earlier drafts redeclared name or made a Scanner.
        q69 = ("Write a statement that reads a word from standard input into firstWord. Assume that firstWord. has "
               "already been declared as a String variable. Assume also that stdin is a variable that references a "
               "Scanner object associated with standard input.")
        q71 = ('Assume that name has been declared suitably for storing names (like "Amy", "Fritz" and "Moustafa"). '
               "Assume also that stdin is a variable that references a Scanner object associated with standard "
               "input. Write some code that reads a value into name then prints the message \"Greetings, "
               "NAMEVALUE!!!\" on a line by itself where NAMEVALUE is replaced the value that was read into name.")
        ok69 = check_answer(exercise("20969", q69), "firstWord = stdin.next();")
        self.assertTrue(ok69[0], ok69[1])
        bad = check_answer(exercise("20969", q69), "firstWord = new java.util.Scanner(System.in).next();")
        self.assertIn("don't create a new Scanner", bad[1])
        good = 'name = stdin.next();\nSystem.out.println("Greetings, " + name + "!!!");'
        self.assertTrue(check_answer(exercise("20972", q71), good)[0])
        redeclared = check_answer(exercise("20971", q71), "String " + good)
        self.assertFalse(redeclared[0])
        self.assertIn("name is already declared", redeclared[1])

    def test_given_variables_from_the_chapter_3_and_5_run(self):
        # 2026-12-07: "of type boolean" was read as a variable named boolean, which blocked every draft.
        q63 = ("Given two variables, isEmpty of type boolean, indicating whether a class roster is empty or not, and "
               "numberOfCredits of type int, containing the number of credits for a class, write an expression that "
               "evaluates to true if the class roster is empty or the class is exactly three credits.")
        self.assertEqual(given_declarations(q63), {"isEmpty": "boolean isEmpty = false;",
                                                   "numberOfCredits": "int numberOfCredits = 0;"})
        ok = check_answer(exercise("20563", q63), "isEmpty || numberOfCredits == 3")
        self.assertTrue(ok[0], ok[1])
        # The variable the answer must declare is not a given one.
        q96 = ("Given an initialized String variable outfile, write a statement that declares a PrintWriter reference "
               "variable named output and initializes it to a reference to a newly created PrintWriter object "
               "associated with a file whose name is given by outfile.")
        self.assertEqual(given_names(q96), ["outfile"])
        ok = check_answer(exercise("21196", q96), "PrintWriter output = new PrintWriter(outfile);")
        self.assertTrue(ok[0], ok[1])
        # A given object of any class is declared, so its methods compile.
        qpw = ("Given a PrintWriter reference variable named output that has already been declared, write a "
               "statement that writes the word Hello to it.")
        self.assertEqual(given_declarations(qpw), {"output": "PrintWriter output = null;"})
        self.assertTrue(check_answer(exercise("21197", qpw), 'output.println("Hello");')[0])
        q11 = ("You are given a String variable named file. It contains the name of a one-line file. Write a sequence "
               "of statements that make an exact copy of the file.")
        self.assertEqual(given_names(q11), ["file"])

    def test_wrong_type_guess_does_not_block_a_good_answer(self):
        q = "Given a variable named total that has already been declared as a String, write a statement that adds 5 to total."
        # Read as String; if CodeLab really made it an int, the answer must not be refused for our guess.
        ok = check_answer(exercise("20000", q), "total += 5;")
        self.assertTrue(ok[0], ok[1])

    def test_method_header_question(self):
        ex = exercise("21000", "Write the header for a method named max that accepts two int parameters and returns an int.")
        ok, reason = check_answer(ex, "public static int max(int a, int b)")
        self.assertTrue(ok, reason)
        self.assertFalse(check_answer(ex, "public static int max(int a, int b) { return a; }")[0])


class GradingTextTests(unittest.TestCase):
    def test_logical_errors_are_rejected_with_the_whole_list(self):
        text = ("Print Results\nContent Support\nLogical Error(s) for 20969\nClick to collapse.\n"
                "Nothing should be printed to stdout\nUnexpected: System\nUnexpected: Scanner\nUnexpected: println\n"
                "You should use: stdin\nsee test-case information below\n"
                "Use the up or down arrow keys to change the height.\nYour Submission\nClick to collapse.\nx")
        self.assertEqual(grade(text), "rejected")
        why = first_explanation(text)
        self.assertIn("Nothing should be printed to stdout", why)
        self.assertIn("You should use: stdin", why)

    def setUp(self):
        self.text = (FIX / "compile_error_20505.txt").read_text(encoding="utf-8")

    def test_compile_error_is_its_own_verdict(self):
        self.assertEqual(grade(self.text), "compile_error")

    def test_first_explanation_and_first_compiler_error(self):
        explanation = first_explanation(self.text).splitlines()
        self.assertEqual(explanation[0], "CodeLab: There is no need for a main method. Just write a statement, "
                                         "not a method, class or program.")
        self.assertEqual(explanation[1], "Compiler: Harness.java:8: error: illegal start of expression")

    def test_other_rejections_still_read_as_rejected(self):
        self.assertEqual(grade("Print Results\nIncorrect. Wrong answer.\nYour Submission\nx"), "rejected")


class SolverGateTests(unittest.TestCase):
    """The gate is the format check plus the compile check. The LLM is a fake."""

    class FakeLLM:
        def __init__(self, *replies):
            self.replies, self.calls, self.seen = list(replies), 0, []

        def complete(self, messages, max_tokens=2000):
            self.calls += 1
            self.seen.append(messages[-1]["content"])
            return f"```java\n{self.replies[min(self.calls - 1, len(self.replies) - 1)]}\n```"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name))
        self.ex = exercise("20505", INSTR_20505)

    def tearDown(self):
        self._tmp.cleanup()

    def solver(self, llm):
        return Solver(self.store, lambda code, examples: [], llm, 2, check=lambda ex, code: check_answer(ex, code))

    @unittest.skipUnless(have_jdk(), "no JDK available")
    def test_cached_full_class_for_a_statement_question_is_not_reused(self):
        self.store.cache_put(self.ex.key, FULL_CLASS_20505, True, "llm")
        llm = self.FakeLLM(STATEMENT_20505)
        cand = self.solver(llm).solve(self.ex)
        self.assertEqual(llm.calls, 1, "the cached answer is ignored because it fails the format check")
        self.assertEqual(cand.source, "llm")
        self.assertTrue(cand.passed)
        self.assertEqual(cand.code.strip(), STATEMENT_20505)

    @unittest.skipUnless(have_jdk(), "no JDK available")
    def test_repair_round_tells_the_model_what_was_wrong(self):
        llm = self.FakeLLM(FULL_CLASS_20505, STATEMENT_20505)
        cand = self.solver(llm).solve(self.ex)
        self.assertTrue(cand.passed)
        self.assertIn("class declaration", llm.seen[-1])

    @unittest.skipUnless(have_jdk(), "no JDK available")
    def test_manual_file_that_fails_the_format_is_not_passed(self):
        (self.store.home / "solutions").mkdir(exist_ok=True)
        (self.store.home / "solutions" / "20505.java").write_text(FULL_CLASS_20505, encoding="utf-8")
        cand = self.solver(None).solve(self.ex)
        self.assertFalse(cand.passed)
        self.assertIn("class declaration", cand.problem)


FILL_CONTROLS_60163 = {"inputs": [{"type": "text", "name": "00001-60163_0"}], "ace": False}
ACE_CONTROLS = {"ace": True, "ace_value": "", "inputs": []}


class ReaderTests(unittest.TestCase):
    """The reader decides how to answer from the controls on the page, not from a heading."""

    def test_kind_comes_from_controls(self):
        self.assertEqual(classify({"ace": True, "inputs": []}, False), "code")
        self.assertEqual(classify({"inputs": [{"type": "text", "name": "00001-60163_0"}]}, False), "fill")
        self.assertEqual(classify({"inputs": [{"type": "radio", "name": "00001-60055_0"}]}, False), "choice")
        self.assertEqual(classify({"inputs": []}, False), "unknown")
        two_boxes = {"inputs": [{"type": "text", "name": "00001-1_0"}, {"type": "text", "name": "00001-1_1"}]}
        self.assertEqual(classify(two_boxes, False), "fill")  # several blanks

    def test_no_controls_and_no_heading_is_unknown_not_choice(self):
        self.assertEqual(classify(None, False), "unknown")

    def test_60163_question_and_answer_box_as_captured_on_the_page(self):
        text = (FIX / "fill_60163.txt").read_text(encoding="utf-8")
        ex = parse_panel(text, FILL_CONTROLS_60163)
        self.assertEqual(ex.kind, "fill")
        self.assertEqual(ex.instructions, 'Files containing Java code must end with what "extension"? [answer box].')
        self.assertEqual(ex.answer_name, "00001-60163_0")
        self.assertEqual(ex.feedback, "")
        self.assertNotIn("blank", ex.instructions)

    def test_feedback_from_an_earlier_attempt_is_kept_apart(self):
        text = (FIX / "fill_60163.txt").read_text(encoding="utf-8").replace(
            "Submit\n", "Submit\nPrint Results\nIncorrect.\nYour Submission\njava\n")
        ex = parse_panel(text, FILL_CONTROLS_60163)
        self.assertEqual(ex.instructions, 'Files containing Java code must end with what "extension"? [answer box].')
        self.assertTrue(ex.feedback.startswith("Print Results"))
        self.assertIn("Incorrect.", ex.feedback)

    def test_20504_and_20505_read_as_code_with_an_editor(self):
        for ex_id, instructions in (("20504", INSTR_20504), ("20505", INSTR_20505)):
            ex = parse_panel(bare_page(ex_id, instructions), ACE_CONTROLS)
            self.assertEqual(ex.kind, "code")
            self.assertIn(instructions.split("\n")[0], ex.instructions)

    def test_entry_is_refused_when_the_page_moved_on(self):
        text = (FIX / "fill_60163.txt").read_text(encoding="utf-8")
        ex = parse_panel(text, FILL_CONTROLS_60163)
        self.assertEqual(entry_problem(ex, text, FILL_CONTROLS_60163), "")
        other = bare_page("20505", INSTR_20505)
        self.assertIn("now shows exercise 20505", entry_problem(ex, other, ACE_CONTROLS))
        self.assertIn("answer control changed", entry_problem(ex, text, {"inputs": []}))
        other_box = {"inputs": [{"type": "text", "name": "00001-60163_1"}]}
        self.assertIn("answer box is not on the page", entry_problem(ex, text, other_box))

    def test_fill_answer_must_be_one_line(self):
        ex = parse_panel((FIX / "fill_60163.txt").read_text(encoding="utf-8"), FILL_CONTROLS_60163)
        self.assertEqual(check_answer(ex, "java"), (True, ""))
        self.assertFalse(check_answer(ex, "")[0])
        self.assertFalse(check_answer(ex, "java\nclass")[0])


CHOICES_60055 = ["Machine languages can be used to express algorithms.",
                 "Machine languages can be used to write programs that can run on any machine.",
                 "Machine language consists of zeros and ones.",
                 "Machine language is produced by compilers."]


def radios(labels, kind="radio"):
    return {"inputs": [{"type": kind, "name": "00001-60055_0", "label": l} for l in labels]}


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.text = (FIX / "lab_60055_choice.txt").read_text(encoding="utf-8")
        self.ex = parse_panel(self.text, radios(CHOICES_60055))

    def test_choice_question_from_the_captured_page(self):
        self.assertEqual(self.ex.kind, "choice")
        self.assertEqual(self.ex.instructions, "Which statement is NOT true:")  # choices are kept apart
        self.assertEqual(self.ex.options, CHOICES_60055)
        self.assertEqual(self.ex.answer_name, "00001-60055_0")
        self.assertFalse(self.ex.multi)

    def test_checkboxes_allow_several_answers(self):
        ex = parse_panel(self.text, radios(CHOICES_60055, "checkbox"))
        self.assertTrue(ex.multi)
        self.assertEqual(check_answer(ex, "1,3"), (True, ""))

    def test_two_groups_of_choices_are_unknown(self):
        two = {"inputs": [{"type": "radio", "name": "00001-1_0", "label": "a"},
                          {"type": "radio", "name": "00001-1_1", "label": "b"}]}
        self.assertEqual(classify(two, False), "unknown")

    def test_choice_answer_must_be_one_listed_option(self):
        self.assertEqual(check_answer(self.ex, "2"), (True, ""))
        self.assertFalse(check_answer(self.ex, "5")[0])
        self.assertFalse(check_answer(self.ex, "0")[0])
        self.assertFalse(check_answer(self.ex, "1,2")[0])  # radio buttons take one
        self.assertFalse(check_answer(self.ex, "the second")[0])

    def test_unreadable_labels_are_refused(self):
        ex = parse_panel(self.text, radios(["", "", "", ""]))
        self.assertIn("could not all be read", check_answer(ex, "2")[1])

    def test_reply_parsing(self):
        self.assertEqual(answer_from_reply(self.ex, "2"), "2")
        self.assertEqual(answer_from_reply(self.ex, "2) Machine languages can be used to write programs"), "2")
        self.assertEqual(answer_from_reply(self.ex, "```\n3\n```"), "3")
        self.assertEqual(answer_from_reply(self.ex, "1, 3"), "1,3")

    def test_prompt_lists_numbered_options(self):
        prompt = build_prompt(self.ex)
        self.assertIn("1. Machine languages can be used to express algorithms.", prompt)
        self.assertIn("4. Machine language is produced by compilers.", prompt)
        self.assertIn("only the number of the one correct option", prompt)

    def test_changed_choices_are_caught_before_entry(self):
        self.assertEqual(entry_problem(self.ex, self.text, radios(CHOICES_60055)), "")
        swapped = [CHOICES_60055[1], CHOICES_60055[0]] + CHOICES_60055[2:]
        self.assertIn("answer choices changed", entry_problem(self.ex, self.text, radios(swapped)))

    def test_cache_key_differs_when_choices_differ(self):
        other = parse_panel(self.text, radios(CHOICES_60055[:3] + ["Something else."]))
        self.assertNotEqual(self.ex.key, other.key)


if __name__ == "__main__":
    unittest.main()
