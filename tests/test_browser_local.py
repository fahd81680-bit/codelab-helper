"""Runs the real browser code (snapshot, label reading, choice selection, page check) in a separate
headless Chrome against a local page shaped like CodeLab's form. No network, no CodeLab, and the
user's signed-in Chrome is not touched."""
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

from codelab_assistant.browser import ChangedPage, CodeLabBrowser
from codelab_assistant.config import SiteConfig
from codelab_assistant.extract import parse_panel

CFG = SiteConfig()
CHOICES = ["Machine languages can be used to express algorithms.",
           "Machine languages can be used to write programs that can run on any machine.",
           "Machine language consists of zeros and ones.",
           "Machine language is produced by compilers."]

# Four common ways a choice gets its text, one per option, and a custom-styled (hidden) radio for option 4.
PAGE = f"""<!doctype html><html><body>
<div id="wbOne-tabpanel">
<div>Exercise 60055</div><div>, not attempted</div>
<div>1.3: Programming languages</div><div>Due: 12/15/26</div>
<form><fieldset>
<p>Which statement is NOT true:</p>
<div><input type="radio" id="o1" name="00001-60055_0" value="0"><label for="o1">{CHOICES[0]}</label></div>
<div><label><input type="radio" name="00001-60055_0" value="1">{CHOICES[1]}</label></div>
<div><input type="radio" name="00001-60055_0" value="2" aria-labelledby="t2"><span id="t2">{CHOICES[2]}</span></div>
<div><label class="custom"><input type="radio" name="00001-60055_0" value="3" style="opacity:0;position:absolute;width:0;height:0">
  <span>{CHOICES[3]}</span></label></div>
</fieldset>
<button type="submit" class="btn btn-green" onclick="return false">Submit</button></form>
</div>
<div><input type="radio" name="TC_LAB_TOC_SORT" value="standard"> Standard</div>
</body></html>"""


def chrome_available():
    return Path(CFG.chrome_path).exists()


@unittest.skipUnless(chrome_available(), "Google Chrome not installed")
class LocalBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        html = Path(cls._tmp.name) / "choice.html"
        html.write_text(PAGE, encoding="utf-8")
        cls._pw = sync_playwright().start()
        cls._chrome = cls._pw.chromium.launch(executable_path=CFG.chrome_path, headless=True)
        cls.url = html.as_uri()

    @classmethod
    def tearDownClass(cls):
        cls._chrome.close()
        cls._pw.stop()
        cls._tmp.cleanup()

    def setUp(self):
        self.page = self._chrome.new_page()
        self.page.goto(self.url)
        self.b = CodeLabBrowser(CFG, Path(self._tmp.name))
        self.b._page = self.page  # use the real methods on this local page

    def tearDown(self):
        self.page.close()

    def read(self):
        snap = self.b.snapshot()
        return parse_panel(snap["text"], snap), snap

    def checked(self):
        return self.page.evaluate("() => Array.from(document.querySelectorAll('input[name=\"00001-60055_0\"]')).map(i => i.checked)")

    def test_snapshot_reads_every_label_style_and_ignores_controls_outside_the_exercise(self):
        ex, snap = self.read()
        self.assertEqual(ex.kind, "choice")
        self.assertEqual(ex.options, CHOICES)
        self.assertEqual(ex.instructions, "Which statement is NOT true:")
        self.assertNotIn("TC_LAB_TOC_SORT", [i["name"] for i in snap["inputs"]])

    def test_select_one_option(self):
        ex, _ = self.read()
        self.b._select_choices(ex, "2")
        self.assertEqual(self.checked(), [False, True, False, False])

    def test_select_hidden_custom_styled_option(self):
        ex, _ = self.read()
        self.b._select_choices(ex, "4")
        self.assertEqual(self.checked(), [False, False, False, True])

    def test_changing_the_choice_leaves_only_the_new_one_selected(self):
        ex, _ = self.read()
        self.b._select_choices(ex, "1")
        self.b._select_choices(ex, "3")
        self.assertEqual(self.checked(), [False, False, True, False])

    def test_submit_refuses_when_the_choices_changed(self):
        ex, _ = self.read()
        self.page.evaluate("() => { document.getElementById('t2').innerText = 'Something else.'; }")
        with self.assertRaises(ChangedPage):
            self.b.submit(ex, "3")
        self.assertEqual(self.checked(), [False, False, False, False], "nothing was selected")


if __name__ == "__main__":
    unittest.main()
