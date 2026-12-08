"""Auto run (click the icon): answer, submit, read the grade, retry once with CodeLab's feedback, press Next,
and repeat. Runs against a simulated CodeLab lab in a separate test browser, with a scripted AI."""
import json
import sqlite3
import unittest
from pathlib import Path

from tests import test_extension as base

# A small fake CodeLab: exercises in TOC order, a Next arrow, Submit with grading, and the Work Area tab.
LAB_APP = r"""<!doctype html><html><head>
<script>
window.ace = {edit(el) { return {
  getValue() { return el.dataset.v || ""; },
  setValue(v) { el.dataset.v = v; },
}; }};
const LAB = %(lab)s;
window.submissions = {};
let at = 0, view = "work";
function render() {
  const ex = LAB[at];
  const p = document.getElementById("wbOne-tabpanel");
  const next = at < LAB.length - 1
    ? '<i class="fa fa-arrow-circle-right" data-testid="TC_LAB_WORKBENCH_NEXT" onclick="go()"></i>' : '';
  let html = '<div>Jump to your answer' + next + '</div>';
  if (!ex.id) { p.innerHTML = html + '<div>' + ex.topic + '</div><div>Exercises</div>'; return; }
  html += '<div>Exercise ' + ex.id + '</div><div>, ' + ex.status + '</div><div>Think Java by Downey and Mayfield</div>' +
          '<div>Chapter 1: The way of the program</div><div>' + (ex.section || '1.4: The hello world program') +
          '</div><div>Due: 12/15/26</div>';
  if (view === "results") {
    html += '<div>Print Results</div><div>Content Support</div><div>' + ex.verdict + '</div>' +
            '<div>Your Submission</div><div>' + ex.last + '</div>';
  } else if (ex.kind === "code") {
    html += '<div>Instructions for ' + ex.id + '</div><div>' + ex.text + '</div>' +
            '<button class="btn btn-green" data-testid="TC_LAB_WORKBENCH_SUBMIT_TRADEX" disabled onclick="submitIt()">Submit</button>' +
            '<div class="ace_editor" id="MULTIFILE_SUBMISSION_00001-' + ex.id + '_Test.java_0_ACE_EDITOR" data-v=""></div>' +
            (ex.twoFiles ? '<div class="ace_editor" id="MULTIFILE_SUBMISSION_00001-' + ex.id + '_Other.java_1_ACE_EDITOR" data-v=""></div>' : '');
  } else if (ex.kind === "fill") {
    html += '<div>' + ex.text + '</div><div>blank</div><div><input type="text" name="00001-' + ex.id + '_0"></div>' +
            '<button class="btn btn-green" data-testid="TC_LAB_WORKBENCH_SUBMIT_TRADEX" disabled onclick="submitIt()">Submit</button>';
  } else {
    html += '<div>' + ex.text + '</div>' + ex.options.map((o, i) =>
      '<div><label><input type="radio" name="00001-' + ex.id + '_0" value="' + i + '">' + o + '</label></div>').join('') +
      '<button class="btn btn-green" data-testid="TC_LAB_WORKBENCH_SUBMIT_TRADEX" disabled onclick="submitIt()">Submit</button>';
  }
  p.innerHTML = html;
  const tab = document.querySelector("[data-testid=TC_LAB_WORKBENCH_WORKAREA_LINK]");
  tab.className = view === "work" ? "active workArea tabItem" : "workArea tabItem";
  setTimeout(() => { const b = p.querySelector("button"); if (b) b.disabled = false; }, 1200);
}
function answerNow(ex) {
  if (ex.kind === "code") return document.querySelector(".ace_editor").dataset.v.trim();
  if (ex.kind === "fill") return document.querySelector("input[type=text]").value;
  return String(Array.from(document.querySelectorAll("input[type=radio]")).findIndex(r => r.checked) + 1);
}
function submitIt() {
  const ex = LAB[at];
  ex.last = answerNow(ex);
  (window.submissions[ex.id] = window.submissions[ex.id] || []).push(ex.last);
  document.getElementById("wbOne-tabpanel").innerHTML = "<div>Please wait</div>";
  setTimeout(() => {
    const ok = ex.last === ex.expected;
    ex.status = ok ? "correct" : "incorrect";
    ex.verdict = ok ? "Correct!" : "Incorrect. The value in the answer box is not what was expected.";
    view = "results"; render();
  }, 300);
}
function go() { at++; view = "work"; render(); }
function workArea() { view = "work"; render(); }
document.addEventListener("DOMContentLoaded", render);
</script></head><body>
<ul><li data-testid="TC_LAB_WORKBENCH_WORKAREA_LINK"><a href="#" onclick="workArea(); return false">Work Area</a></li></ul>
<div id="wbOne-tabpanel"></div></body></html>"""

STATEMENT = 'System.out.println("Turing, Alan");'
LAB = [
    {"id": "20503", "kind": "code", "status": "correct", "text": "Write a statement that prints Hello, world.",
     "expected": ""},
    {"id": "20505", "kind": "code", "status": "not attempted", "expected": STATEMENT,
     "text": "Suppose your name was Alan Turing. Write a statement that would print your last name, followed by a "
             "comma, followed by a space and your first name."},
    {"topic": "1.5: Displaying strings"},
    {"id": "60163", "kind": "fill", "status": "not attempted", "expected": ".java",
     "text": "Files containing Java code must end with what \"extension\"?"},
    {"id": "20600", "kind": "code", "status": "not attempted", "twoFiles": True, "expected": "x",
     "text": "Write the two classes below."},
    {"id": "60055", "kind": "choice", "status": "not attempted", "expected": "2", "text": "Which statement is NOT true:",
     "options": ["Machine languages can be used to express algorithms.",
                 "Machine languages can be used to write programs that can run on any machine.",
                 "Machine language consists of zeros and ones.", "Machine language is produced by compilers."]},
]


def lab_page(lab=LAB):
    return LAB_APP % {"lab": json.dumps(lab)}


class AutoRunTests(base.ExtensionHarness):
    RUN = """async () => { const [t] = await chrome.tabs.query({url: 'https://codelab.turingscraft.com/*'});
                           self.__auto = autoRun(t); return t.id; }"""

    def run_auto(self):
        self.sw.evaluate(self.RUN)
        return self.sw.evaluate("() => self.__auto")

    def subs(self):
        return self.page.evaluate("() => window.submissions")

    def sql(self, query, *args):
        con = sqlite3.connect(str(Path(self.tmp.name) / "home" / "codelab.db"))
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()

    def test_works_through_the_lab_submitting_retrying_and_skipping(self):
        # 20505 right first time; 60163 wrong, then fixed using CodeLab's feedback; 60055 choice 2.
        self.open(lab_page(), [f"```java\n{STATEMENT}\n```", "java", ".java", "2"])
        result = self.run_auto()
        self.assertEqual(result["correct"], ["20505", "60163", "60055"], result)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertTrue(result["skipped"][0].startswith("20600: "), result["skipped"])
        self.assertIn("2 code editors", result["skipped"][0])
        self.assertIn("No next exercise", result["ending"])
        subs = self.subs()
        self.assertNotIn("20503", subs)  # already correct: left alone
        self.assertEqual(subs["20505"], [STATEMENT])
        self.assertEqual(subs["60163"], ["java", ".java"])
        self.assertEqual(subs["60055"], ["2"])
        self.assertNotIn("20600", subs)
        retry_prompt = self.replies.with_suffix(".prompts").read_text().splitlines()[-2]
        self.assertIn("CodeLab did not accept the previous answer", retry_prompt)
        self.assertIn("Previous answer:\\njava", retry_prompt)
        self.assertIn("Auto run finished. 3 correct, 1 skipped", self.toast())

        # Everything above is in the database, queryable with SQL.
        con = sqlite3.connect(str(Path(self.tmp.name) / "home" / "codelab.db"))
        rows = con.execute("""SELECT a.exercise_id, a.try_number, a.verdict, a.answer
                              FROM attempts a JOIN runs r ON r.run_id = a.run_id
                              WHERE r.run_id = (SELECT MAX(run_id) FROM runs)
                              ORDER BY a.attempt_id""").fetchall()
        self.assertEqual(rows, [("20505", 1, "correct", STATEMENT), ("60163", 1, "rejected", "java"),
                                ("60163", 2, "correct", ".java"), ("20600", None, "skipped", None),
                                ("60055", 1, "correct", "2")])
        ex = con.execute("SELECT chapter, section, kind, format FROM exercises WHERE exercise_id = '20505'").fetchone()
        self.assertEqual(ex, ("Chapter 1: The way of the program", "1.4: The hello world program", "code", "statement"))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM choices WHERE exercise_id = '60055'").fetchone(), (4,))
        run = con.execute("SELECT correct_count, skipped_count, ended_at IS NOT NULL FROM runs "
                          "ORDER BY run_id DESC LIMIT 1").fetchone()
        self.assertEqual(run, (3, 1, 1))
        # The skipped exercise is recorded with its question, though no draft was ever asked for.
        self.assertEqual(con.execute("SELECT question FROM exercises WHERE exercise_id = '20600'").fetchone(),
                         ("Write the two classes below.",))
        self.assertIn(("20600", "skipped"), con.execute("SELECT exercise_id, last_verdict FROM unfinished").fetchall())
        con.close()

    def test_gives_up_after_two_wrong_tries_and_moves_on(self):
        lab = [LAB[3], LAB[5]]
        self.open(lab_page(lab), ["java", "javac", "2"])
        result = self.run_auto()
        self.assertEqual(result["correct"], ["60055"])
        self.assertIn("60163: not accepted after 2 tries", result["skipped"][0])
        self.assertEqual(self.subs()["60163"], ["java", "javac"])
        rows = self.sql("SELECT verdict, answer, feedback IS NOT NULL FROM attempts WHERE exercise_id = '60163' "
                        "ORDER BY attempt_id DESC LIMIT 3")[::-1]
        self.assertEqual([r[0] for r in rows], ["rejected", "rejected", "skipped"])
        self.assertEqual([r[1] for r in rows], ["java", "javac", None])
        self.assertTrue(all(r[2] for r in rows))  # CodeLab's feedback, then the skip reason
        last = self.sql("SELECT last_verdict, last_reason FROM unfinished WHERE exercise_id = '60163'")
        self.assertEqual(last[0][0], "skipped")
        self.assertIn("not accepted after 2 tries", last[0][1])

    def test_next_run_learns_from_the_last_runs_failures(self):
        lab = [dict(LAB[3], id="60999"), LAB[5]]
        # Run 1: two wrong answers for 60999, so it is skipped; 60055 is answered correctly.
        self.open(lab_page(lab), ["java", "javac", "2"])
        first = self.run_auto()
        self.assertEqual(first["correct"], ["60055"])
        # The entire question area is stored, not only the instructions.
        full = self.sql("SELECT full_text FROM exercises WHERE exercise_id = '60999'")[0][0]
        self.assertIn("Exercise 60999", full)
        self.assertIn("Chapter 1: The way of the program", full)
        self.assertIn('must end with what "extension"?', full)
        # Run 2 on a fresh page: the prompt shows both failed answers and CodeLab's feedback, and it gets it right.
        self.open(lab_page(lab), [".java", "2"])
        second = self.run_auto()
        self.assertEqual(second["correct"], ["60999", "60055"], second)
        prompt = json.loads(self.replies.with_suffix(".prompts").read_text().splitlines()[-2])[-1]["content"]
        self.assertIn("Earlier answers to THIS exercise that did not work", prompt)
        self.assertIn("java", prompt)
        self.assertIn("javac", prompt)
        self.assertIn("CodeLab marked it wrong", prompt)
        self.assertIn("not what was expected", prompt)  # CodeLab's own feedback text
        self.assertIn("Answers CodeLab accepted for other exercises in this section", prompt)  # 60055's answer

    def test_a_draft_refused_by_the_check_is_recorded_with_its_code(self):
        q = 'Assume that the String variable named foreground has already been declared. Assign it the value "red".'
        lab = [{"id": "20816", "kind": "code", "status": "not attempted", "expected": 'foreground = "red";', "text": q}]
        self.open(lab_page(lab), ['```java\nString foreground = "red";\n```'] * 2)
        result = self.run_auto()
        self.assertEqual(result["correct"], [])
        row = self.sql("SELECT verdict, answer, feedback FROM attempts WHERE exercise_id = '20816' "
                       "ORDER BY attempt_id DESC LIMIT 1")[0]
        self.assertEqual(row[0], "skipped")
        self.assertEqual(row[1], 'String foreground = "red";')
        self.assertIn("already declared", row[2])

    def test_scanner_question_bad_draft_is_fixed_before_submitting(self):
        q = ('Assume that name has been declared suitably for storing names. Assume also that stdin is a variable '
             'that references a Scanner object associated with standard input. Write some code that reads a value '
             'into name then prints the message "Greetings, NAMEVALUE!!!" on a line by itself.')
        good = 'name = stdin.next();\nSystem.out.println("Greetings, " + name + "!!!");'
        lab = [{"id": "20971", "kind": "code", "status": "incorrect", "expected": good, "text": q}]
        self.open(lab_page(lab), [f"```java\nString {good}\n```", f"```java\n{good}\n```"])
        result = self.run_auto()
        self.assertEqual(result["correct"], ["20971"], result)
        self.assertEqual(self.subs()["20971"], [good])  # the redeclaring draft never reached CodeLab

    def test_exercise_that_opens_on_its_results_tab(self):
        # Graded wrong earlier: the Results tab is showing, with no answer box until the Work Area is opened.
        lab = [dict(LAB[3], status="incorrect", last="java", verdict="Incorrect.")]
        page = lab_page(lab).replace('let at = 0, view = "work";', 'let at = 0, view = "results";')
        self.open(page, [".java"])
        result = self.run_auto()
        self.assertEqual(result["correct"], ["60163"], result)
        self.assertEqual(self.subs()["60163"], [".java"])

    def test_stop_button_stops_before_submitting(self):
        self.open(lab_page([LAB[1], LAB[3]]), [f"```java\n{STATEMENT}\n```"], delay=2.0)
        self.sw.evaluate(self.RUN)
        self.page.wait_for_selector("#codelab-draft-toast .stop:visible")
        self.page.click("#codelab-draft-toast .stop")
        result = self.sw.evaluate("() => self.__auto")
        self.assertEqual(result["correct"], [])
        self.assertIn("Stopped at exercise 20505", result["ending"])
        self.assertEqual(self.subs(), {})
        stopped = self.sql("SELECT verdict, feedback FROM attempts WHERE exercise_id = '20505' "
                           "ORDER BY attempt_id DESC LIMIT 1")
        self.assertEqual(stopped[0][0], "stopped")

    def test_clicking_the_icon_again_stops_the_run(self):
        self.open(lab_page([LAB[1], LAB[3]]), [f"```java\n{STATEMENT}\n```"], delay=2.0)
        self.sw.evaluate(self.RUN)
        self.page.wait_for_selector("#codelab-draft-toast")
        self.sw.evaluate("() => { for (const r of runs.values()) r.stop = true; }")  # what a second click does
        result = self.sw.evaluate("() => self.__auto")
        self.assertIn("Stopped", result["ending"])
        self.assertEqual(self.subs(), {})


if __name__ == "__main__":
    unittest.main()
