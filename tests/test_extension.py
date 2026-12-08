"""End-to-end tests of the CodeLab Draft extension: the real extension in a separate test Chromium (never
your own Chrome), real native messaging to the real helper code, a scripted AI instead of OpenAI, and
simulated CodeLab pages served at the CodeLab address. Nothing goes to the network.

Covers: fill-in with no "Instructions for" heading (60163), statement (20505) vs main method (20504),
multiple choice, an existing answer (ask before replacing), moving to another exercise or editing the
answer while the draft is being written, and pages the helper must refuse."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import base64
import shutil

from codelab_assistant.install_helper import HELPER_MODULES, HOST_NAME, extension_id

PROJECT = Path(__file__).resolve().parent.parent
EXTENSION = PROJECT / "extension"
LAB = "https://codelab.turingscraft.com/lab"

FAKE_ACE = """<script>
window.ace = {edit(el) { return {
  getValue() { return el.dataset.v || ""; },
  setValue(v) { el.dataset.v = v; el.querySelector('.lines').textContent = v || "Type your solution here..."; },
}; }};
</script>"""

HEADER = ["Jump to your answer", "Exercise {id}", ", not attempted", "Think Java by Downey and Mayfield",
          "Chapter 1: The way of the program", "1.4: The hello world program", "Due: 12/15/26"]


def page_html(ex_id, body, extra=""):
    head = "".join(f"<div>{line.format(id=ex_id)}</div>" for line in HEADER)
    return (f"<!doctype html><html><head>{FAKE_ACE}</head><body><div id='wbOne-tabpanel'>{head}{body}"
            f"<button class='btn btn-green' onclick='return false'>Submit</button></div>{extra}</body></html>")


def code_page(ex_id, instructions, current="", editor="id='brace-editor' class='ace_editor'", extra=""):
    return page_html(ex_id, (
        f"<div>Instructions for {ex_id}</div><div>Click to collapse.</div><div>{instructions}</div>"
        "<div>History:</div><div>(No Submissions)</div>" + extra +
        f"<div {editor} data-v='{current}'><textarea class='ace_text-input'></textarea><div>1</div>"
        f"<div class='lines'>{current or 'Type your solution here...'}</div></div>"))


# The live 20504/20506 layout (seen 2026-12-07): the editor is named after a file, and a file picker sits beside it.
MULTIFILE = "id='MULTIFILE_SUBMISSION_00001-20506_Hello.java_0_ACE_EDITOR' class=' ace_editor ace-monokai ace_dark CodeEditor'"
FILE_PICKER = "<div><input type='text' id='react-select-11-input'></div>"
INSTR_20506 = ("Suppose your name was George Gershwin. Write a complete main method that would print your last name, "
               "followed by a comma, followed by a space and your first name.")
MAIN_20506 = 'public static void main(String[] args) {\n    System.out.println("Gershwin, George");\n}'


FILL_60163 = page_html("60163", (
    "<div>Files containing Java code must end with what \"extension\"?</div>"
    "<div><label for='b' style='position:absolute;left:-9999px'>blank</label></div>"
    "<div><input id='b' type='text' name='00001-60163_0'></div><div>.</div>"))

INSTR_20505 = ("Suppose your name was Alan Turing. Write a statement that would print your last name, "
               "followed by a comma, followed by a space and your first name.")
INSTR_20504 = "Write a complete main method that prints Hello, world to the screen."
STATEMENT = 'System.out.println("Turing, Alan");'
MAIN = 'public static void main(String[] args) {\n    System.out.println("Hello, world");\n}'
FULL_CLASS = 'public class Main {\n  public static void main(String[] args) {\n    ' + STATEMENT + '\n  }\n}'

CHOICES = ["Machine languages can be used to express algorithms.",
           "Machine languages can be used to write programs that can run on any machine.",
           "Machine language consists of zeros and ones.",
           "Machine language is produced by compilers."]
CHOICE_60055 = page_html("60055", "<div>Which statement is NOT true:</div>" + "".join(
    f"<div><label><input type='radio' name='00001-60055_0' value='{i}'>{c}</label></div>"
    for i, c in enumerate(CHOICES)), extra="<input type='radio' name='TC_LAB_TOC_SORT'>")


class ExtensionHarness(unittest.TestCase):
    """Starts the test browser with the extension and the scripted helper. No tests of its own."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        cls.replies = tmp / "replies.json"
        profile = tmp / "profile"
        (profile / "NativeMessagingHosts").mkdir(parents=True)
        (tmp / "home").mkdir()
        # The extension's ID as Chrome derives it from the manifest key; the helper only admits that ID.
        manifest = json.loads((EXTENSION / "manifest.json").read_text())
        cls.ext_id = extension_id(base64.b64decode(manifest["key"]))
        # Like the real installer: copy the helper out of Desktop (macOS keeps Chrome's programs out of it)
        # and run it with the system Python and the standard library only.
        pkg = tmp / "helper" / "codelab_assistant"
        pkg.mkdir(parents=True)
        for name in HELPER_MODULES:
            shutil.copy2(PROJECT / "codelab_assistant" / name, pkg / name)
        (tmp / "helper" / "tests").mkdir()
        shutil.copy2(PROJECT / "tests" / "fake_native_host.py", tmp / "helper" / "tests" / "fake_native_host.py")
        wrapper = tmp / "host.sh"
        wrapper.write_text(f'#!/bin/sh\nexport CODELAB_FAKE_REPLIES="{cls.replies}" CODELAB_HOME="{tmp / "home"}"\n'
                           f'exec /usr/bin/python3 "{tmp / "helper/tests/fake_native_host.py"}" 2>>"{tmp / "host.err"}"\n')
        wrapper.chmod(0o755)
        (profile / "NativeMessagingHosts" / f"{HOST_NAME}.json").write_text(json.dumps({
            "name": HOST_NAME, "description": "test", "path": str(wrapper), "type": "stdio",
            "allowed_origins": [f"chrome-extension://{cls.ext_id}/"]}))
        cls.pw = sync_playwright().start()
        cls.ctx = cls.pw.chromium.launch_persistent_context(
            str(profile), channel="chromium", headless=True,
            args=[f"--disable-extensions-except={EXTENSION}", f"--load-extension={EXTENSION}"])
        cls.html = ""
        cls.ctx.route("https://codelab.turingscraft.com/**",
                      lambda route: route.fulfill(status=200, content_type="text/html", body=cls.html))
        cls.sw = cls.ctx.service_workers[0] if cls.ctx.service_workers else cls.ctx.wait_for_event("serviceworker")

    @classmethod
    def tearDownClass(cls):
        err = Path(cls.tmp.name) / "host.err"
        if err.exists(): print(err.read_text()[-3000:])
        cls.ctx.close()
        cls.pw.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.page = self.ctx.new_page()
        self.dialogs = []
        self.accept_dialog = True

        def on_dialog(d):
            self.dialogs.append(d.message)
            d.accept() if self.accept_dialog else d.dismiss()
        self.page.on("dialog", on_dialog)

    def tearDown(self):
        self.page.close()

    def open(self, html, replies, delay=0.0):
        type(self).html = html
        self.replies.write_text(json.dumps({"replies": replies, "delay": delay}))
        self.page.goto(LAB)

    START = """async () => { const [t] = await chrome.tabs.query({url: 'https://codelab.turingscraft.com/*'});
                             self.__run = draftForTab(t); return t.id; }"""

    def click_icon(self):
        self.sw.evaluate(self.START)
        return self.sw.evaluate("() => self.__run")

    def toast(self):
        return self.page.locator("#codelab-draft-toast").inner_text() if \
            self.page.locator("#codelab-draft-toast").count() else ""

    def editor(self):
        return self.page.evaluate("() => ace.edit(document.querySelector('.ace_editor')).getValue()")


class ExtensionTests(ExtensionHarness):
    """Draft only (right-click > Draft this question only): fills in, never submits."""

    def test_extension_id_matches_the_helper_registration(self):
        self.assertTrue(self.sw.url.startswith(f"chrome-extension://{self.ext_id}/"), self.sw.url)

    def test_fill_in_without_instructions_heading_60163(self):
        self.open(FILL_60163, ["```\n.java\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.page.input_value("input[name='00001-60163_0']"), ".java")
        self.assertIn("Draft ready for exercise 60163", self.toast())
        prompt = self.replies.with_suffix(".prompts").read_text().splitlines()[-1]
        self.assertIn('must end with what \\"extension\\"? [answer box].', prompt)

    def test_statement_20505_gets_a_statement_even_after_a_full_class_draft(self):
        self.open(code_page("20505", INSTR_20505), [f"```java\n{FULL_CLASS}\n```", f"```java\n{STATEMENT}\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.editor().strip(), STATEMENT)
        self.assertEqual(self.dialogs, [])

    def test_method_20504_gets_a_main_method(self):
        self.open(code_page("20504", INSTR_20504), [f"```java\n{MAIN}\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.editor().strip(), MAIN)

    def test_20506_file_named_editor_is_found(self):
        self.open(code_page("20506", INSTR_20506, editor=MULTIFILE, extra=FILE_PICKER), [f"```java\n{MAIN_20506}\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.editor().strip(), MAIN_20506)

    def test_two_file_editors_are_refused(self):
        two = code_page("20507", INSTR_20506, editor=MULTIFILE,
                        extra="<div class='ace_editor' data-v=''><div class='lines'></div></div>")
        self.open(two, [f"```java\n{MAIN_20506}\n```"])
        result = self.click_icon()
        self.assertFalse(result["ok"])
        self.assertIn("2 code editors", self.toast())

    def test_statement_draft_is_refused_for_the_method_question(self):
        self.open(code_page("20504", INSTR_20504), [f"```java\n{STATEMENT}\n```"] * 2)
        result = self.click_icon()
        self.assertFalse(result["ok"])
        self.assertEqual(self.editor(), "")
        self.assertIn("Nothing was filled in", self.toast())

    def test_choice_is_selected_not_submitted(self):
        self.open(CHOICE_60055, ["2"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        checked = self.page.eval_on_selector_all("input[name='00001-60055_0']", "els => els.map(e => e.checked)")
        self.assertEqual(checked, [False, True, False, False])
        self.assertIn("Selected choice 2", self.toast())

    def test_existing_answer_is_kept_when_you_say_no(self):
        self.accept_dialog = False
        self.open(code_page("20505", INSTR_20505, current="my own work"), [f"```java\n{STATEMENT}\n```"])
        result = self.click_icon()
        self.assertFalse(result["ok"])
        self.assertEqual(len(self.dialogs), 1)
        self.assertIn("already has an answer", self.dialogs[0])
        self.assertEqual(self.editor(), "my own work")

    def test_existing_answer_is_replaced_when_you_say_yes(self):
        self.open(code_page("20505", INSTR_20505, current="my own work"), [f"```java\n{STATEMENT}\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.editor().strip(), STATEMENT)

    def test_moving_to_another_exercise_while_waiting_changes_nothing(self):
        self.open(code_page("20505", INSTR_20505), [f"```java\n{STATEMENT}\n```"], delay=1.5)
        self.sw.evaluate(self.START)
        self.page.wait_for_selector("#codelab-draft-toast")
        self.page.wait_for_timeout(400)
        self.page.evaluate("""() => { for (const d of document.querySelectorAll('#wbOne-tabpanel div'))
                                        if (d.textContent === 'Exercise 20505') d.textContent = 'Exercise 20504'; }""")
        result = self.sw.evaluate("() => self.__run")
        self.assertFalse(result["ok"])
        self.assertIn("You moved from exercise 20505 to 20504", self.toast())
        self.assertEqual(self.editor(), "")

    def test_editing_the_answer_while_waiting_keeps_your_edit(self):
        self.open(code_page("20505", INSTR_20505), [f"```java\n{STATEMENT}\n```"], delay=1.5)
        self.sw.evaluate(self.START)
        self.page.wait_for_selector("#codelab-draft-toast")
        self.page.wait_for_timeout(400)
        self.page.evaluate("() => ace.edit(document.querySelector('.ace_editor')).setValue('typing...')")
        result = self.sw.evaluate("() => self.__run")
        self.assertFalse(result["ok"])
        self.assertIn("You changed the answer", self.toast())
        self.assertEqual(self.editor(), "typing...")

    def test_reading_status_is_shown_while_working(self):
        self.open(code_page("20505", INSTR_20505), [f"```java\n{STATEMENT}\n```"], delay=1.5)
        self.sw.evaluate(self.START)
        self.page.wait_for_selector("#codelab-draft-toast")
        self.assertRegex(self.toast(), "Reading question|Writing a draft")
        self.sw.evaluate("() => self.__run")

    def test_page_with_no_answer_control_is_left_untouched(self):
        self.open(page_html("70000", "<div>Read the chapter and continue.</div>"), ["x"])
        result = self.click_icon()
        self.assertFalse(result["ok"])
        self.assertIn("couldn't find the answer control", self.toast())

    def test_decorative_image_does_not_block_the_draft(self):
        html = code_page("20600", "Write a statement that prints Turing, Alan.<img src='data:,'>")
        self.open(html, [f"```java\n{STATEMENT}\n```"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.editor().strip(), STATEMENT)

    def test_20816_assignment_without_the_word_statement(self):
        instr = 'Assume that the String variable named foreground has already been declared. Assign it the value "red".'
        self.open(code_page("20816", instr, editor=MULTIFILE), ['```java\nString foreground = "red";\n```',
                                                                '```java\nforeground = "red";\n```'])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.editor().strip(), 'foreground = "red";')

    def test_two_blanks_are_both_filled(self):
        html = page_html("60200", (
            "<div>A Java source file ends in</div><div>blank</div><div><input type='text' name='00001-60200_0'></div>"
            "<div>and compiled files end in</div><div>blank</div><div><input type='text' name='00001-60200_1'></div><div>.</div>"))
        self.open(html, ["1. .java\n2. .class"])
        result = self.click_icon()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.page.input_value("input[name='00001-60200_0']"), ".java")
        self.assertEqual(self.page.input_value("input[name='00001-60200_1']"), ".class")
        prompt = self.replies.with_suffix(".prompts").read_text().splitlines()[-1]
        self.assertIn("[answer box 1]", prompt)
        self.assertIn("[answer box 2]", prompt)


if __name__ == "__main__":
    unittest.main()
