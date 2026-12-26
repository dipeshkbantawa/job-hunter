"""Sites that need an account: what is kept, what is refused, and where automated tools must stay out."""
import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from unittest import mock

import yaml

from hunter import accounts, browser, dashboard, jd, sites
from hunter.tracker import Tracker

NAUKRI = "https://www.naukrigulf.com/"
CV = """name: Alex Example
headline: IT Manager
email: alex@example.com
phone: "+977 9800000000"
experience:
  - {title: IT Manager, company: Example Ltd, start: May 2025, end: Present, bullets: [Ran support]}
"""


class Rules(unittest.TestCase):
    def test_which_sites_are_done_by_hand(self):
        for url in (NAUKRI + "job-1", "https://np.linkedin.com/jobs/1", "https://ae.indeed.com/x"):
            self.assertIn("ban automated tools", accounts.by_hand(url))
        for url in ("https://au.seek.com/job/1", "https://www.seek.co.nz/job/1", "https://www.bayt.com/en/", "https://sg.jobstreet.com/"):
            self.assertIn("haven't been checked", accounts.by_hand(url))
            self.assertFalse(accounts.banned(url))
        for url in ("https://boards.greenhouse.io/seek/jobs/1", "https://help-wanted.com/", "https://careers.example.com/indeed", ""):
            self.assertEqual(accounts.by_hand(url), "")

    def test_ads_on_banned_sites_are_never_read(self):
        with mock.patch.object(jd.requests, "get") as get, mock.patch.object(jd, "_browser_html") as page:
            post = jd.fetch(NAUKRI + "job-1")
        self.assertFalse(get.called or page.called)
        self.assertEqual((post.live, post.text), ("unknown", ""))
        self.assertIn("paste", post.reason)

    def test_a_banned_site_cannot_be_checked_for_new_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError, "Job site"):
                sites.add(Path(d), "Naukrigulf", NAUKRI, "Employer", "Dubai", True)
            sites.add(Path(d), "Naukrigulf", NAUKRI, "Job site")

    def test_update_cv_uses_your_own_browser(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(browser, "_context") as own, mock.patch.object(browser.webbrowser, "open") as opened, \
                mock.patch("builtins.input", return_value=""), mock.patch("builtins.print"):
            browser.update_cv_sites({"_root": Path(d), "career_sites": [{"name": "Naukrigulf", "url": NAUKRI}]}, Path("cv.pdf"))
        self.assertFalse(own.called)
        opened.assert_called_once_with(NAUKRI)

    def test_apply_queue_never_fills_a_by_hand_job(self):
        row = {"id": "x", "title": "IT", "company": "Acme", "score": 1, "url": NAUKRI + "job-1"}
        page = mock.MagicMock(url="https://boards.greenhouse.io/other/jobs/9")  # still open from the job before
        with tempfile.TemporaryDirectory() as d, mock.patch.object(browser, "_context") as own, mock.patch.object(browser.webbrowser, "open") as opened, \
                mock.patch.object(browser, "autofill") as fill, mock.patch("builtins.input", side_effect=["", "q"]), mock.patch("builtins.print"):
            own.return_value.pages = [page]
            browser.apply_queue({"_root": Path(d)}, [row], mock.MagicMock(), Path("cv.pdf"))
        self.assertFalse(fill.called or page.goto.called)
        opened.assert_called_once()


class Saved(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_a_password_cannot_be_saved(self):
        for wrong in ({"email": "Hunter2!secret"}, {"sign_in": "hunter2"}, {"cv_updated": "2999-01-01"}, {"cv_updated": "hunter2"}):
            with self.assertRaises(ValueError):
                accounts.save(self.root, NAUKRI, {"has": True, **wrong})
        accounts.save(self.root, NAUKRI, {"has": True, "email": "a@example.com", "sign_in": "Google", "password": "hunter2"})
        self.assertNotIn("hunter2", (self.root / accounts.FILE).read_text(encoding="utf-8"))

    def test_save_find_and_remove(self):
        accounts.save(self.root, "https://uae.dubizzle.com/en/my-job-profile/", {"has": True, "email": "a@example.com"})
        listed = [{"url": "https://uae.dubizzle.com/en/my-job-profile/"}, {"url": "https://www.other.co.kr/"}]
        self.assertEqual(accounts.for_job(self.root, listed, "https://dubai.dubizzle.com/jobs/1")["email"], "a@example.com")
        self.assertEqual(accounts.for_job(self.root, listed, "https://example.com/jobs/1"), {})
        accounts.save(self.root, "https://www.other.co.kr/", {"has": True})
        self.assertEqual(accounts.for_job(self.root, listed, "https://www.third.co.kr/1"), {})
        accounts.save(self.root, "https://uae.dubizzle.com/en/my-job-profile/", {"has": False})
        self.assertEqual(list(accounts.load(self.root)), ["https://www.other.co.kr/"])

    @unittest.skipUnless(os.name == "nt", "Windows permissions")
    def test_sign_ins_folder_is_locked(self):
        folder = self.root / "browser-profile"
        (folder / "Default").mkdir(parents=True)
        (folder / "Default" / "Cookies").write_text("x")
        self.assertTrue(accounts.lock(folder))
        self.assertTrue(accounts.lock(folder))
        for path in (folder, folder / "Default" / "Cookies"):
            names = subprocess.run(["icacls", str(path)], capture_output=True, text=True, errors="replace").stdout
            self.assertEqual(names.count(":("), 2, names)  # you and Windows
        self.assertEqual((folder / "Default" / "Cookies").read_text(), "x")


class Dashboard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        (root / "cv.yaml").write_text(CV, encoding="utf-8")
        (root / "cv.pdf").write_bytes(b"%PDF-1.4")
        folder = root / "applications" / "job1-acme"
        folder.mkdir(parents=True)
        (folder / "answers.md").write_text("## Why this company?\nIt runs networks.\n\n## Salary?\nTODO\n", encoding="utf-8")
        (root / "data").mkdir()
        (root / "data" / "apply-answers.yaml").write_text(yaml.safe_dump({"answers": {"adult": "Yes"}, "work_countries": ["Nepal"]}), encoding="utf-8")
        cfg = {"_root": root, "profile": {"resume": "cv.pdf"}, "search": {}, "career_sites": [{"name": "Naukrigulf", "url": NAUKRI}]}
        ready = threading.Event()

        def run():  # SQLite connections stay on their own thread
            tracker = Tracker(root / "data" / "jobs.db")
            tracker.db.execute("INSERT INTO jobs (id, title, company, url, status, notes, score) VALUES ('job1', 'IT Engineer', 'Acme', ?, 'evaluated', '', 10)", (NAUKRI + "job-1",))
            tracker.db.commit()
            self.server = HTTPServer(("127.0.0.1", 0), dashboard.make_handler(cfg, tracker, "t"))
            ready.set()
            self.server.serve_forever()
            tracker.db.close()
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        ready.wait(10)
        self.addCleanup(lambda: (self.server.shutdown(), thread.join(5), self.server.server_close()))

    def call(self, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", json.dumps(body).encode() if body is not None else None, {"X-Token": "t"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as ex:
            return ex.code, json.load(ex)

    def test_accounts_and_apply_by_hand(self):
        code, out = self.call("/api/account", {"url": NAUKRI, "has": True, "email": "alex@example.com", "sign_in": "Password", "cv_updated": "2026-01-02"})
        self.assertEqual((code, out["email"]), (200, "alex@example.com"))
        self.assertEqual(self.call("/api/account", {"url": "https://unknown.example/", "has": True})[0], 400)
        self.assertEqual(self.call("/api/account", {"url": NAUKRI, "has": True, "email": "my password"})[0], 400)
        data = self.call("/api/data")[1]
        self.assertEqual((data["sites"][0]["account"]["cv_updated"], bool(data["sites"][0]["by_hand"]), bool(data["jobs"][0]["by_hand"])), ("2026-01-02", True, True))
        kit = self.call("/api/by-hand?id=job1")[1]
        self.assertEqual(kit["answers"], [["Why this company?", "It runs networks."]])  # the unfinished one is left out
        self.assertEqual((kit["account"]["email"], kit["files"][0]["name"], kit["files"][0]["kind"]), ("alex@example.com", "cv.pdf", ""))
        self.assertIn(["Email", "alex@example.com"], kit["details"])
        self.assertIn(["Countries where you may work without a visa", "Nepal"], kit["standard"])
        code, out = self.call("/api/apply-start", {"id": "job1"})
        self.assertEqual(code, 400)
        self.assertIn("Apply by hand", out["error"])
        code, out = self.call("/api/add", {"url": NAUKRI + "job-2"})
        self.assertEqual(code, 400)
        self.assertIn("Paste job description", out["error"])


if __name__ == "__main__":
    unittest.main()
