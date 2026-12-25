"""Run: python -m unittest discover tests"""
import copy
import tempfile
import unittest
from pathlib import Path

from hunter import atscheck, cvbuild, links
from hunter.sources import Job
from hunter.tracker import Tracker

MASTER = {
    "name": "Alex Example", "headline": "Support Engineer",
    "summary": "Support engineer with **6+ years** who writes scripts.",
    "competencies": ["Monitoring & Alerting"],
    "experience": [{"title": "Engineer", "company": "Acme", "start": "Jan 2020", "end": "Present",
                    "bullets": ["Onboard staff and automate reports with JavaScript", "Raised uptime from 97% to 99.9%",
                                "Wrote security policies for the group"]}],
    "certifications": ["CCNA - in progress"],
    "skills": {"Platforms": ["Microsoft 365", "Docker"]},
}


class FactCheck(unittest.TestCase):
    def problems(self, change):
        cv = copy.deepcopy(MASTER)
        change(cv)
        return " | ".join(cvbuild.fact_check(cv, MASTER))

    def bullet(self, text):
        return self.problems(lambda cv: cv["experience"][0]["bullets"].append(text))

    def test_unchanged_passes(self):
        self.assertEqual(self.problems(lambda cv: None), "")

    def test_honest_rewording_passes(self):
        def change(cv):
            cv["competencies"] = ["Monitoring and Alerts", "Staff Onboarding", "Report Automation", "Scripting"]
            cv["skills"]["Platforms"] = ["Docker", "M365"]
            cv["summary"] = "Works remotely from GMT+5:45."
        self.assertEqual(self.problems(change), "")

    def test_invented_skill(self):
        self.assertIn("Elasticsearch", self.problems(lambda cv: cv["skills"]["Platforms"].append("Elasticsearch")))
        self.assertIn("Java", self.problems(lambda cv: cv["skills"]["Platforms"].append("Java")))
        self.assertIn("Kafka", self.problems(lambda cv: cv["competencies"].append("Kafka Administration")))

    def test_invented_tool_in_a_bullet(self):
        self.assertIn("kubernetes", self.bullet("Ran services on Kubernetes"))
        self.assertIn("group policy", self.bullet("Managed Group Policy"))

    def test_small_numbers(self):
        self.assertIn("CV: 47", self.bullet("Managed 47 sites"))
        self.assertNotIn("47k", self.bullet("Managed 47 known sites"))
        self.assertIn("47k", self.bullet("Served 47k users"))


class Keywords(unittest.TestCase):
    def test_other_form_is_a_hint_not_a_match(self):
        self.assertFalse(atscheck.has_term("onboarding", atscheck.norm("Onboard staff")))
        self.assertTrue(atscheck.similar_term("onboarding", "Onboard staff"))
        self.assertFalse(atscheck.similar_term("saas", "Onboard staff"))


class Searches(unittest.TestCase):
    def test_searches(self):
        out = links.job_searches({"search": {"keywords": ["network engineer", "IT support", "cloud engineer"], "regions": ["Remote", "Dubai", "Australia"]}})
        self.assertEqual([(r["region"], len(r["links"])) for r in out[:3]], [("Dubai / UAE", 6), ("Australia", 9), ("Remote", 3)])
        visa = [x["url"] for x in out[0]["links"] if x["visa"]]
        self.assertEqual(len(visa), 3)
        self.assertTrue(all("visa+sponsorship" in u and "location=Dubai" in u for u in visa))
        self.assertTrue(all("f_WT=2" in x["url"] and not x["visa"] for x in out[2]["links"]))
        self.assertIn("https://au.seek.com/it-support-visa-sponsorship-jobs", [x["url"] for x in out[1]["links"]])
        self.assertEqual({r["region"] for r in out[3:]}, {"New Zealand", "Singapore", "Malaysia", "Hong Kong", "Thailand", "Philippines", "Indonesia"})


class HandAdded(unittest.TestCase):
    def test_a_search_keeps_jobs_added_by_hand(self):
        with tempfile.TemporaryDirectory() as d:
            t = Tracker(Path(d) / "jobs.db")
            hand = Job("manual", "Support Engineer", "Acme", "https://a.example/1", "London, UK")
            found = Job("greenhouse", "Support Engineer", "Other", "https://b.example/2", "London, UK")
            for job in (hand, found):
                t.upsert(job, 30, [])
            t.prune_unplaced()
            t.forget_new(hand.id)
            self.assertTrue(t.has(hand.id))
            self.assertFalse(t.has(found.id))
            t.db.close()


class PlainText(unittest.TestCase):
    def test_unquoted_colon(self):
        for change in (lambda cv: cv["experience"][0]["bullets"].append({"Handle staff": "accounts"}),
                       lambda cv: cv["competencies"].append({"Cloud": "Azure"})):
            cv = copy.deepcopy(MASTER)
            change(cv)
            with self.assertRaisesRegex(ValueError, "double quotes"):
                cvbuild.check_text(cv)

    def test_broken_yaml_names_the_line(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cv.yaml"
            path.write_text("name: A\nsummary: one: two\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cv.yaml, line 2"):
                cvbuild.load(path)


if __name__ == "__main__":
    unittest.main()
