"""Autofill on a local page: it fills the form and never submits it."""
import tempfile
import unittest
from pathlib import Path

from hunter.browser import autofill

FORM = """<form onsubmit="document.title='SUBMITTED'; return false">
<label>Full name *<input name="candidate.name" required></label>
<label>Email address *<input type="email" name="candidate.email" required></label>
<label>Phone number *<input type="tel" name="candidate.phone"></label>
<label>CV or resume *<input type="file" name="candidate.cv"></label>
<label>Cover letter<input type="file" name="candidate.coverletterfile"></label>
<label>Cover Letter*<textarea name="jobapp_cover_letter"></textarea></label>
<label>Why do you want this job?<textarea name="why"></textarea></label>
<label>Where are you currently based?<input name="q1"></label>
<label><input type="checkbox" name="consent"> I agree</label>
<button type="submit">Submit</button></form>"""


class Autofill(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
        except ImportError:
            self.skipTest("Playwright is not installed")
        self.addCleanup(self.pw.stop)
        try:
            browser = self.pw.chromium.launch()
        except Exception as ex:
            self.skipTest(f"No browser: {ex}")
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.set_content(FORM)

    def value(self, name):
        return self.page.locator(f"[name='{name}']").input_value()

    def test_fills_and_never_submits(self):
        with tempfile.TemporaryDirectory() as d:
            cv, cover = Path(d) / "cv.pdf", Path(d) / "letter.pdf"
            cv.write_bytes(b"cv")
            cover.write_bytes(b"letter")
            autofill(self.page, {"full_name": "Alex Example", "email": "a@example.com", "phone": "1"}, cv, cover,
                     {"Where are you currently based?": "Nepal"}, "Dear team,\nHello")
        self.assertEqual(self.value("candidate.name"), "Alex Example")
        self.assertEqual(self.value("candidate.email"), "a@example.com")
        self.assertTrue(self.value("candidate.cv").endswith("cv.pdf"))
        self.assertTrue(self.value("candidate.coverletterfile").endswith("letter.pdf"))
        self.assertEqual(self.value("jobapp_cover_letter"), "Dear team,\nHello")
        self.assertEqual(self.value("q1"), "Nepal")
        self.assertEqual(self.value("why"), "")
        self.assertFalse(self.page.locator("[name=consent]").is_checked())
        self.assertNotEqual(self.page.title(), "SUBMITTED")

    def test_letter_box_stays_empty_without_a_letter(self):
        autofill(self.page, {"full_name": "Alex Example"})
        self.assertEqual(self.value("jobapp_cover_letter"), "")


if __name__ == "__main__":
    unittest.main()
