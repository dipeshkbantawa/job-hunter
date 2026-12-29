"""Gmail check: only job mail, read-only, nothing private kept, and no status changed without a click."""
import base64
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from hunter import dashboard, mailbox
from hunter.tracker import Tracker

ROWS = [{"id": i, "company": c, "title": t, "status": s, "url": ""} for i, c, t, s in (
    ("a1", "NORTHWIND SINGAPORE PTE. LTD.", "Infrastructure Specialist", "applied"), ("m1", "fibrelane", "Network Operations Engineer", "applied"),
    ("m2", "fibrelane", "Technical Support Lead", "applied"), ("d1", "zu", "Service Desk Technician", "assessment"),
    ("b1", "coinly", "IT Support Engineer", "applied"), ("i1", "chatly", "Technical Support Engineer", "applied"),
    ("s1", "SINGAPORE RIVER ENSEMBLE COMPANY LIMITED", "IT Lead", "evaluated"))]


def raw(sender, subject, text="", markup="", when=None, i="x1", **headers):
    part = lambda kind, body: {"mimeType": kind, "body": {"data": base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")}}
    return {"id": i, "internalDate": str(int((when or datetime.now()).timestamp() * 1000)),
            "payload": {"mimeType": "multipart/alternative", "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
                        + [{"name": k.replace("_", "-"), "value": v} for k, v in headers.items()],
                        "parts": [part("text/plain", text)] * bool(text) + [part("text/html", markup)] * bool(markup)}}


def read(*a, **k):
    return mailbox.understand(mailbox.parse(raw(*a, **k)), ROWS)


class Sorting(unittest.TestCase):
    def kind(self, kind, jobs, *a, **k):
        got = read(*a, **k)
        self.assertIsNotNone(got, a)
        self.assertEqual((got["kind"], got["jobs"]), (kind, jobs), got)
        return got

    def test_replies(self):
        ats = "Northwind <no-reply@teamtailor-mail.com>"
        got = self.kind("interview", ["a1"], ats, "Your application", "Hi Alex,\n\nWe would like to invite you to an interview on 5 May.")
        self.assertEqual(got["suggest"], "interview")
        self.kind("rejected", ["a1"], "HR <hr@northwind.com.sg>", "Infrastructure Specialist", "Thank you for applying. We have decided to move forward with other candidates.")
        self.kind("rejected", ["a1"], ats, "Your application", "Thank you for your interest. Unfortunately, we will not be moving forward with your application.")
        self.kind("assessment", ["d1"], "zu Careers <x@workflow.mail.em2.cloud.oracle.com>", "Next step", "As a candidate, please complete the online assessment by Friday.")
        self.kind("offer", ["a1"], "HR <hr@northwind.com.sg>", "Your application", "We are pleased to offer you the position.")
        self.assertEqual(self.kind("reply", ["a1"], "Mei <mei@northwind.com.sg>", "Your application", "Do you hold a driving licence?")["suggest"], "responded")

    def test_a_receipt_that_mentions_later_steps_is_only_a_receipt(self):
        got = self.kind("received", ["a1"], "Northwind <no-reply@teamtailor-mail.com>", "Thank you for your application",
                        "We have received your application.\n\nIf you are shortlisted, we will invite you to an interview. Only shortlisted candidates will "
                        "be contacted.\n\nOur team will review your application and contact you to arrange an interview.")
        self.assertEqual((got["suggest"], got["handled"]), ("", True))
        got = self.kind("received", ["s1"], "HR <careers@sre.com.sg>", "Your application", "We have received your application.")
        self.assertEqual(got["suggest"], "applied")

    def test_two_jobs_at_one_company(self):
        self.kind("rejected", ["m2"], "Fibrelane <no-reply@hire.lever.co>", "Your application to Fibrelane",
                  "Thanks for applying to the Technical Support Lead role. We regret to inform you that it is filled.")
        self.kind("rejected", ["m1", "m2"], "Fibrelane <no-reply@hire.lever.co>", "Your application to Fibrelane", "We regret to inform you that you were not selected.")

    def test_codes_are_found_but_never_kept(self):
        got = self.kind("verify", ["i1"], "Chatly <no-reply@us.greenhouse-mail.io>", "483920 is the security code for your application to Chatly", "Code: 483920")
        self.assertNotIn("483920", json.dumps(got))
        self.kind("verify", ["a1"], "Northwind <no-reply@teamtailor-mail.com>", "Verify your email", "Click the link to complete your application.")

    def test_other_mail_is_left_alone(self):
        for sender, subject, text in (
                ("Coinly <do-not-reply@coinly.com>", "Your Coinly verification code", "Your verification code is 123456."),
                ("Coinly <news@coinly.com>", "Trade the new position", "Open a futures position today."),
                ("Shop Support <help@chatly-mail.com>", "Your order", "We answered your question."),
                ("Boutique <info@boutique.fr>", "Le prix du jour", "Candidate du mois"),
                ("ADP <no-reply@adp.com>", "Your payslip is ready", "View your payslip."),
                ("Friend <a@gmail.com>", "Dinner", "About my interview last week"),
                ("LinkedIn <messages-noreply@linkedin.com>", "You have a new message", "Hello")):
            self.assertIsNone(read(sender, subject, text), subject)
        self.assertIsNone(read("Tips <x@tips.com>", "Ace your interview", "Buy now", List_Unsubscribe="<x>"))

    def test_applications_sent_through_a_site(self):
        got = self.kind("rejected", [], "LinkedIn <jobs-noreply@linkedin.com>", "Your application to Network Engineer at Acme Tech",
                        "Your update from Acme Tech\nhttps://www.linkedin.com/help?trk=eml-email_jobs_application_rejected_01")
        self.assertEqual((got["company"], got["why"]), ("Acme Tech", "Network Engineer"))
        got = self.kind("received", [], "SEEK Applications <noreply@s.seek.com.au>", "Your application was successfully submitted",
                        "Hi Alex, your application for L2 Engineer was successfully\nsubmitted to Beta Talent\n%%x%%\nseek")
        self.assertEqual((got["company"], got["why"], got["handled"]), ("Beta Talent", "L2 Engineer", True))
        self.assertIsNone(read("SEEK Applications <noreply@s.seek.com.au>", "Alex, new activity in jobs you applied for", "Hi"))

    def test_wordings_seen_in_real_mail(self):
        ats = "zu Careers <x@workflow.mail.em2.cloud.oracle.com>"
        self.kind("assessment", ["d1"], ats, "Next Steps", "You'll soon receive an invitation to complete a short, AI chat based interview.")
        self.assertNotIn(read(ats, "zu - Thanks for completing your interview.", "Thanks for completing your chat interview.\n\nPowered by Sapia.ai")["kind"],
                         ("assessment", "interview"))
        self.kind("unfinished", ["d1"], ats, "Complete your application for Service Desk Technician", "Thank you for your interest.")
        self.kind("rejected", [], "Gamma <gamma@candidates.workablemail.com>", "Job Application Notification",
                  "Unfortunately, on this occasion your skills and experience were not aligned with the position.")
        self.assertIsNone(read("Weekly <ia@comms.example.org>", "$9b stolen from Coinly | hiring news", "Candidates and careers.", List_Unsubscribe="<x>"))

    def test_an_older_application_to_the_same_company(self):
        rows = [{**ROWS[3], "applied_at": datetime.now().isoformat()}]
        msg = lambda days: mailbox.parse(raw("zu Careers <x@taleo.net>", "Your application", "Thank you for applying.", when=datetime.now() - timedelta(days=days)))
        self.assertEqual(mailbox.understand(msg(2), rows)["jobs"], ["d1"])
        self.assertEqual(mailbox.understand(msg(60), rows)["jobs"], [])
        new = [{**ROWS[3], "status": "new"}]
        self.assertEqual(mailbox.understand(msg(2), new)["jobs"], [])  # a job not looked at yet must be named

    def test_a_personal_address_is_flagged(self):
        got = read("Northwind HR <northwind.hr@gmail.com>", "Interview invitation", "We would like to invite you to an interview.")
        self.assertIn("personal gmail.com address", got["warn"])


LINKEDIN = """Your job alert for system administrator in Singapore

System Administrator
Acme Pte Ltd
Singapore

View job: https://www.linkedin.com/comm/jobs/view/4123456789?trackingId=abc&otpToken=SECRET

---------------------------------------------------------
Pastry Chef
Cake Co
Singapore
View job: https://www.linkedin.com/comm/jobs/view/4123456790/?refId=x
"""
SEEK = """<html><style>p{}</style><body><a href="https://email.s.seek.com.au/uni/x?u=1">Network Engineer</a><p>Beta Pty Ltd</p><p>Sydney NSW</p>
<p>$90,000 a year</p><a href="https://email.s.seek.com.au/uni/y">View job</a><a href="http://evil.example/job/99999">Systems Engineer</a>
<a href="https://email.s.seek.com.au/unsubscribe?x">System administrator unsubscribe page</a></body></html>"""


class Alerts(unittest.TestCase):
    def test_linkedin_text(self):
        site = mailbox.ALERTS[0]
        got = mailbox.alert_jobs(mailbox.parse(raw("LinkedIn <jobalerts-noreply@linkedin.com>", "jobs", LINKEDIN)), site)
        self.assertEqual(got, [("System Administrator", "Acme Pte Ltd", "Singapore", "https://www.linkedin.com/jobs/view/4123456789/"),
                               ("Pastry Chef", "Cake Co", "Singapore", "https://www.linkedin.com/jobs/view/4123456790/")])

    def test_linkedin_html_card(self):
        link = "https://www.linkedin.com/comm/jobs/view/4123456789?otpToken=SECRET"
        markup = f'<a href="{link}"><img alt="Acme"></a><a href="{link}">Help Desk Technician</a><p>Acme · Singapore (On-site)</p><p>3 connections</p>'
        got = mailbox.alert_jobs(mailbox.parse(raw("LinkedIn <jobalerts-noreply@linkedin.com>", "jobs", "", markup)), mailbox.ALERTS[0])
        self.assertEqual(got, [("Help Desk Technician", "Acme", "Singapore (On-site)", "https://www.linkedin.com/jobs/view/4123456789/")])

    def test_seek_html(self):
        site = next(a for a in mailbox.ALERTS if a[0] == "Seek")
        got = mailbox.alert_jobs(mailbox.parse(raw("SEEK <noreply@s.seek.com.au>", "jobs", "", SEEK)), site)
        self.assertEqual(got, [("Network Engineer", "Beta Pty Ltd", "Sydney NSW", "https://email.s.seek.com.au/uni/x?u=1")])

    def test_seek_text_has_job_numbers_and_skips_applied_jobs(self):
        site = next(a for a in mailbox.ALERTS if a[0] == "Seek")
        text = """logo
[https://bx.cloud.seek.com.au/a/serpLogo]
Network Engineer
Beta Pty Ltd
Sydney NSW
 * Great team
[https://au.seek.com/job/96240001?token=SECRET&tracking=x]
logo
[https://bx.cloud.seek.com.au/b/serpLogo]
Systems Engineer
Gamma
Reviewing applications
[https://seekcdn.com/icon.png]
Applied on 2 D e c
[https://au.seek.com/job/96240002?tracking=x]
"""
        got = mailbox.alert_jobs(mailbox.parse(raw("SEEK <noreply@s.seek.com.au>", "jobs", text, SEEK)), site)
        self.assertEqual(got, [("Network Engineer", "Beta Pty Ltd", "Sydney NSW", "https://www.seek.com.au/job/96240001")])


class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.ok, self.text = data, status, status < 400, json.dumps(data)

    def json(self):
        return self.data


class Off:
    ok, status_code, text = False, 403, '{"error": {"details": [{"reason": "SERVICE_DISABLED"}]}}'

    def json(self):
        return {"error": {"message": "off"}}


class Busy(Off):
    text = '{"error": {"message": "Quota exceeded for quota metric", "errors": [{"reason": "rateLimitExceeded"}]}}'


class Checking(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.tracker = Tracker(self.root / "data" / "jobs.db")
        for r in ROWS:
            self.tracker.db.execute("INSERT INTO jobs (id, title, company, status, url, score) VALUES (?,?,?,?,?,50)", (r["id"], r["title"], r["company"], r["status"], r["url"]))
        self.tracker.db.commit()
        self.cfg = {"_root": self.root, "profile": {}, "search": {"keywords": ["system administrator", "network engineer"], "regions": ["Singapore", "Australia"], "max_age_days": 14}}
        self.mail, self.posts, self.grant = {}, [], mailbox.SCOPE
        for target in (mock.patch.object(mailbox.requests, "get", self.get), mock.patch.object(mailbox.requests, "post", self.post),
                       mock.patch.object(mailbox, "PACE", 0),
                       mock.patch.object(mailbox, "_toast", lambda cfg, *a: self.toasts.append(a))):
            target.start()
            self.addCleanup(target.stop)
        self.toasts, self.off = [], False

    def tearDown(self):
        self.tracker.db.close()
        self.dir.cleanup()

    def get(self, url, params=None, headers=None, timeout=0):
        self.assertTrue(url.startswith(mailbox.API))
        self.assertEqual(headers, {"Authorization": "Bearer short"})
        path = url[len(mailbox.API):]
        if self.off:
            return Off()
        if path == "profile":
            return Answer({"emailAddress": "alex@example.com"})
        if path == "messages":
            return Answer({"messages": [{"id": i} for i in self.mail]})
        return Answer(self.mail[path.split("/")[1]])

    def post(self, url, data=None, timeout=0):
        self.posts.append((url, data))
        return Answer({"access_token": "short", "refresh_token": "LASTING", "scope": self.grant}) if url == mailbox.TOKEN else Answer({})

    def connect(self):
        url = mailbox.begin("123-abc.apps.googleusercontent.com", "GOCSPX-secret_value", "http://127.0.0.1:8765/")
        asked = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        return asked, mailbox.finish(self.root, asked["state"], "CODE")

    def test_connecting(self):
        asked, address = self.connect()
        self.assertEqual((asked["scope"], asked["code_challenge_method"], address), (mailbox.SCOPE, "S256", "alex@example.com"))
        kept = (self.root / mailbox.FILE).read_text()
        if mailbox.os.name == "nt":
            for secret in ("LASTING", "GOCSPX", base64.b64encode(b"LASTING").decode()[:8]):
                self.assertNotIn(secret, kept)
        self.assertEqual(mailbox._keys(self.root)["refresh_token"], "LASTING")
        with self.assertRaisesRegex(ValueError, "too old"):  # the answer works once
            mailbox.finish(self.root, asked["state"], "CODE")

    def test_refused_or_unticked(self):
        url = mailbox.begin("123-abc.apps.googleusercontent.com", "GOCSPX-secret_value", "http://127.0.0.1:8765/")
        with self.assertRaisesRegex(ValueError, "chose not to"):
            mailbox.finish(self.root, parse_qs(urlparse(url).query)["state"][0], "", "access_denied")
        self.grant = "openid"
        with self.assertRaisesRegex(ValueError, "Gmail box ticked"):
            self.connect()
        self.assertFalse((self.root / mailbox.FILE).exists())

    def test_sign_in_is_kept_while_the_gmail_api_is_off(self):
        self.off = True
        self.assertEqual(self.connect()[1], "")
        with self.assertRaisesRegex(ValueError, "switched off"):
            mailbox.check(self.cfg, self.tracker)
        shown = mailbox.screen(self.root, self.tracker)
        self.assertTrue(shown["connected"])
        self.assertTrue(shown["fix"].endswith("gmail.googleapis.com?project=123"))
        self.off = False
        mailbox.check(self.cfg, self.tracker)
        shown = mailbox.screen(self.root, self.tracker)
        self.assertEqual((shown["address"], shown["error"], shown["fix"]), ("alex@example.com", "", ""))

    def test_a_locked_file_never_loses_the_sign_in(self):
        self.connect()
        real, tries = mailbox.Path.read_text, []

        def locked(path, *a, **k):
            tries.append(path)
            if len(tries) < (3 if self.brief else 99):
                raise PermissionError(13, "in use")
            return real(path, *a, **k)
        with mock.patch.object(mailbox.files.time, "sleep"), mock.patch.object(mailbox.Path, "read_text", locked):
            self.brief = True
            mailbox._save(self.root, error="x")
            tries.clear()
            self.brief = False
            with self.assertRaises(PermissionError):
                mailbox._save(self.root, error="y")
        self.assertEqual(mailbox._keys(self.root)["refresh_token"], "LASTING")

    def test_start_over(self):
        self.connect()
        self.mail = {"3": raw("LinkedIn <jobalerts-noreply@linkedin.com>", "New jobs", LINKEDIN, i="3"),
                     "5": raw("Chatly <no-reply@us.greenhouse-mail.io>", "Security code", "Code: 483920", when=datetime.now() - timedelta(days=3), i="5")}
        self.assertEqual(mailbox.check(self.cfg, self.tracker)["jobs"], 1)
        self.assertEqual([r[0] for r in self.tracker.db.execute("SELECT handled FROM mail WHERE kind='verify'")], [1])  # the code has run out
        mailbox.start_over(self.cfg, self.tracker)
        self.assertEqual(self.tracker.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], len(ROWS))
        self.assertEqual(mailbox.check(self.cfg, self.tracker)["jobs"], 1)

    def test_waits_when_google_says_slow_down(self):
        good = Answer({"emailAddress": "alex@example.com"})
        with mock.patch.object(mailbox.time, "sleep") as sleep:
            with mock.patch.object(mailbox.requests, "get", side_effect=[Busy(), Busy(), good]) as get:
                self.assertIs(mailbox._ask("short", "profile"), good)
            self.assertEqual(get.call_count, 3)
            self.assertTrue({2, 20} <= {c.args[0] for c in sleep.call_args_list})
            with mock.patch.object(mailbox.requests, "get", return_value=Busy()), self.assertRaisesRegex(ValueError, "limiting how fast"):
                mailbox._ask("short", "profile")

    def test_check(self):
        self.connect()
        old = datetime.now() - timedelta(days=20)
        self.mail = {m["id"]: m for m in (
            raw("Northwind <no-reply@teamtailor-mail.com>", "Your application", "SECRET BODY.\n\nWe would like to invite you to an interview.", i="1"),
            raw("Fibrelane <no-reply@hire.lever.co>", "Your application to Fibrelane", "We regret to inform you that you were not selected.", when=old, i="2"),
            raw("LinkedIn <jobalerts-noreply@linkedin.com>", "New jobs", LINKEDIN, i="3"), raw("Shop <a@shop.com>", "Private subject", "x", i="4"))}
        self.assertEqual(mailbox.check(self.cfg, self.tracker), {"emails": 2, "jobs": 1})
        self.assertEqual([t[0] for t in self.toasts], ["NORTHWIND SINGAPORE PTE. LTD.: interview", "1 new job from your alert emails"])  # nothing for old mail
        job = self.tracker.db.execute("SELECT * FROM jobs WHERE source='linkedin alert'").fetchall()
        self.assertEqual([(j["title"], j["url"], j["status"]) for j in job], [("System Administrator", "https://www.linkedin.com/jobs/view/4123456789/", "new")])
        dump = "\n".join(self.tracker.db.iterdump())
        for private in ("SECRET", "Private subject", "a@shop.com"):
            self.assertNotIn(private, dump)
        self.assertEqual(self.tracker.get("a1")["status"], "applied")  # reading never changes a status
        self.toasts.clear()
        self.assertEqual(mailbox.check(self.cfg, self.tracker), {"emails": 0, "jobs": 0})
        self.assertEqual(self.toasts, [])
        with self.assertRaisesRegex(ValueError, "which job"):
            mailbox.settle(self.tracker, "1", "m1", "interview")
        self.assertEqual(mailbox.waiting(self.tracker), 2)
        mailbox.settle(self.tracker, "1", "a1", "interview")
        self.assertEqual((self.tracker.get("a1")["status"], mailbox.waiting(self.tracker)), ("interview", 1))
        mailbox.disconnect(self.root, self.tracker)
        self.assertEqual(self.posts[-1], (mailbox.REVOKE, {"token": "LASTING"}))
        self.assertEqual((mailbox.screen(self.root, self.tracker)["items"], (self.root / mailbox.FILE).exists()), ([], False))

    def test_a_withdrawn_key_is_reported_once(self):
        self.connect()
        with mock.patch.object(mailbox.requests, "post", lambda *a, **k: Answer({"error": "invalid_grant"}, 400)):
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "Connect Gmail again"):
                    mailbox.check(self.cfg, self.tracker)
        self.assertEqual(len(self.toasts), 1)
        self.assertIn("Connect Gmail again", mailbox.screen(self.root, self.tracker)["error"])

    def test_searches_ask_only_for_job_mail(self):
        for q in mailbox.queries(ROWS, datetime.now(), True):
            self.assertRegex(q, r"^after:\d+ -from:me \{(?:(?:from|subject):.+)\}$")
        self.assertIn('from:"northwind"', " ".join(mailbox.queries(ROWS, datetime.now(), True)))


class Page(unittest.TestCase):
    def test_answer_from_google_must_match(self):
        with tempfile.TemporaryDirectory() as d:
            tracker = Tracker(Path(d) / "data" / "jobs.db")
            tracker.db.close()
            tracker.db = sqlite3.connect(str(Path(d) / "data" / "jobs.db"), check_same_thread=False)
            tracker.db.row_factory = sqlite3.Row
            server = HTTPServer(("127.0.0.1", 0), dashboard.make_handler({"_root": Path(d), "search": {}, "profile": {}}, tracker, "tok"))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                class Stay(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, *a):
                        return None
                with mock.patch.object(mailbox.requests, "post") as post, self.assertRaises(urllib.error.HTTPError) as got:
                    urllib.request.build_opener(Stay).open(base + "/?state=forged&code=x")
                got.exception.close()
                self.assertFalse(post.called)
                self.assertIn("#mail-error=", got.exception.headers["Location"])
                with self.assertRaises(urllib.error.HTTPError) as refused:  # no token
                    urllib.request.urlopen(urllib.request.Request(base + "/api/mail-off", b"{}", method="POST"))
                refused.exception.close()
                self.assertEqual(refused.exception.code, 403)
                self.assertFalse(json.load(urllib.request.urlopen(base + "/api/mail"))["connected"])
            finally:
                server.shutdown()
                server.server_close()
                tracker.db.close()

    def test_the_dashboard_starts_and_stops_with_its_mail_watch(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(mailbox, "watch") as watch, \
                mock.patch.object(dashboard.HTTPServer, "serve_forever", side_effect=KeyboardInterrupt):
            tracker = Tracker(Path(d) / "data" / "jobs.db")
            with self.assertRaises(KeyboardInterrupt):
                dashboard.serve({"_root": Path(d), "search": {}, "profile": {}}, tracker, 18765, False)
            tracker.db.close()
            self.assertTrue(watch.call_args.args[1].is_set())

    def test_the_watch_checks_mail_and_reminds(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(mailbox, "check") as check, mock.patch.object(mailbox.assessments, "remind") as remind, \
                mock.patch.dict(mailbox._running, clear=True):
            Tracker(Path(d) / "data" / "jobs.db").db.close()
            mailbox._save(Path(d), keys="x")
            stop = mock.Mock(wait=mock.Mock(side_effect=[False, False, True]))
            mailbox.watch({"_root": Path(d)}, stop)
            self.assertEqual((check.call_count, remind.call_count), (1, 2))  # mail once in 10 minutes, reminders every round


if __name__ == "__main__":
    unittest.main()
