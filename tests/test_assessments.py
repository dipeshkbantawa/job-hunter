"""AI interviews and tests: found in job mail, with the right deadline, and reminded about once."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from hunter import assessments, mailbox
from hunter.tracker import Tracker
from tests.test_mailbox import raw

NOW = datetime.now().replace(microsecond=0)
AI = "zu Careers <zucareers@zu.example>"


class Assessments(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.tracker = Tracker(Path(self.dir.name) / "data" / "jobs.db")
        self.tracker.db.execute("INSERT INTO jobs (id, title, company, status, url, score, applied_at) VALUES ('d1','Service Desk Technician','zu','assessment','',50,?)",
                                (NOW.isoformat(),))
        self.tracker.db.commit()
        self.toasts, self.n = [], 0
        p = mock.patch.object(mailbox, "_toast", lambda cfg, *a: self.toasts.append(a))
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tracker.db.close()
        self.dir.cleanup()

    def mail(self, subject, text, ago=0.0, sender=AI):
        self.n += 1
        msg = mailbox.parse(raw(sender, subject, text, when=NOW - timedelta(hours=ago), i=f"m{self.n}"))
        what = mailbox.understand(msg, [dict(r) for r in self.tracker.db.execute("SELECT * FROM jobs")])
        self.assertIsNotNone(what, subject)
        assessments.note(self.tracker, msg, what)

    def items(self):
        return assessments.screen(self.tracker)["items"]

    def test_from_invitation_to_review(self):
        self.mail("zu - Thanks for applying! Next step", "Start your AI chat interview, within the first 24 hours where possible.", 72)
        [t] = self.items()
        self.assertEqual((t["type"], t["state"], t["due"], t["job"]), ("AI chat interview", "due", "", "d1"))
        self.mail("zu - Don't miss out. 24hrs left.", "Your opportunity to complete the chat interview is closing in 48 hours.", 10)
        [t] = self.items()
        self.assertEqual(t["due"], (NOW + timedelta(hours=14)).isoformat(timespec="minutes"))  # the earlier of the two
        self.mail("zu - Thanks for completing your interview.", "Thanks for completing your chat interview.", 5)
        self.assertEqual([t["state"] for t in self.items()], ["done"])
        self.mail("zu - your insights", "Thanks for completing your online chat interview. This isn't the result of your interview.", 4)
        self.assertEqual([t["state"] for t in self.items()], ["done"])
        self.mail("Your application", "We regret to inform you that you were not selected.", 1)
        [t] = self.items()
        self.assertEqual((t["state"], t["result"]), ("reviewed", "Rejection"))
        self.assertEqual(assessments.waiting(self.tracker), 0)

    def test_an_earlier_one_at_the_same_company_stays_apart(self):
        self.mail("zu - Thanks for applying! Next step", "Start your chat interview.", 24 * 60)
        self.mail("zu - Thanks for applying! Next step", "Start your chat interview.", 2)
        self.assertEqual(sorted(t["state"] for t in self.items()), ["due", "missed"])

    def test_starting_is_not_completing(self):
        self.mail("zu - Thanks for applying!", "Start your chat interview.", 30)
        self.mail("zu - Thanks for starting your interview", "Thanks for taking the time to start your online interview. Back to my chat interview.", 20)
        self.assertEqual([t["state"] for t in self.items()], ["due"])

    def test_reading_again_keeps_what_was_marked(self):
        self.mail("zu - Thanks for applying!", "Start your chat interview.", 30)
        assessments.add(self.tracker, "Acme", "Online test")
        assessments.forget(self.tracker)
        self.assertEqual([t["company"] for t in self.items()], ["Acme"])

    def test_the_title_picks_the_job_and_tips_are_not_a_reply(self):
        self.tracker.db.execute("INSERT INTO jobs (id, title, company, status, url, score) VALUES ('d2','Network Engineer - zu Careers','zu','responded','',50)")
        self.mail("Your application for Network Engineer - Next Steps", "Complete a short AI chat based interview.", 3)
        self.assertEqual([t["job"] for t in self.items()], ["d2"])
        msg = mailbox.parse(raw(AI, "Your zu insights", "Thanks for completing your online chat interview. As a candidate, here are your insights."))
        got = mailbox.understand(msg, [dict(r) for r in self.tracker.db.execute("SELECT * FROM jobs")])
        self.assertEqual((got["kind"], got["suggest"]), ("received", ""))

    def test_deadlines(self):
        at = datetime(2026, 12, 20, 10, 0)
        for subject, text, due in (("Expires in 24hrs", "", "2026-12-21T10:00"), ("Test", "Please complete the assessment within 3 days.", "2026-12-23T10:00"),
                                   ("Test", "Please submit it by Friday, 8 January.", "2027-01-08T23:59"), ("Test", "Deadline: January 5th, 2027", "2027-01-05T23:59"),
                                   ("Test", "It takes 24 hours to get insights. Do it within the first 24 hours where possible.", ""), ("Test", "Closed on 1 December.", "")):
            self.assertEqual(assessments.deadline(subject, text, at), due, (subject, text))

    def test_reminders_come_once_each(self):
        due = NOW + timedelta(hours=20)
        assessments.add(self.tracker, "", "Online test", due.isoformat(), "d1")
        for now, count in ((NOW - timedelta(hours=9), 0), (NOW, 1), (NOW, 1), (due - timedelta(hours=2), 2), (due - timedelta(hours=1), 2), (due + timedelta(hours=1), 2)):
            assessments.remind({}, self.tracker, now)
            self.assertEqual(len(self.toasts), count, now)
        self.assertIn("zu: Online test due by", self.toasts[0][0])
        [t] = self.items()
        assessments.mark(self.tracker, t["id"], "date", (NOW + timedelta(hours=30)).isoformat())  # a new deadline starts again
        assessments.remind({}, self.tracker, NOW + timedelta(hours=10))
        self.assertEqual(len(self.toasts), 3)
        assessments.mark(self.tracker, t["id"], "done")
        assessments.remind({}, self.tracker, NOW + timedelta(hours=29))
        self.assertEqual(len(self.toasts), 3)

    def test_marking_by_hand(self):
        with self.assertRaisesRegex(ValueError, "company"):
            assessments.add(self.tracker, " ", "Online test")
        assessments.add(self.tracker, "Acme", "Video interview")
        number = self.items()[0]["id"]
        assessments.mark(self.tracker, number, "reviewed", result="Second interview")
        self.assertEqual((self.items()[0]["state"], self.items()[0]["result"]), ("reviewed", "Second interview"))
        assessments.mark(self.tracker, number, "due")
        self.assertEqual(self.items()[0]["state"], "due")
        with self.assertRaisesRegex(ValueError, "2026-12-30"):
            assessments.mark(self.tracker, number, "date", "Friday")


if __name__ == "__main__":
    unittest.main()
