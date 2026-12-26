"""Run: python -m unittest discover tests"""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hunter import atscheck, cvbuild, links, matcher, sources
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
        self.assertEqual([(r["region"], len(r["links"])) for r in out[:3]], [("Dubai / UAE", 20), ("Australia", 15), ("Remote", 5)])
        visa = [x["url"] for x in out[0]["links"] if x["visa"]]
        linkedin = [u for u in visa if "linkedin" in u]
        self.assertEqual((len(linkedin), len(visa)), (3, 4))  # and DevOps Hunt
        self.assertTrue(all("visa+sponsorship" in u and "location=Dubai" in u for u in linkedin))
        self.assertIn("https://visasponsor.jobs/jobs?country=AU&keywords=IT+support", [x["url"] for x in out[1]["links"] if x["visa"]])
        self.assertIn("Bayt: IT support", [x["text"] for x in out[0]["links"]])
        self.assertTrue(all(("f_WT=2" in x["url"] or "devopshunt.com/jobs/remote" in x["url"]) and not x["visa"] for x in out[2]["links"]))
        self.assertIn("https://au.seek.com/it-support-visa-sponsorship-jobs", [x["url"] for x in out[1]["links"]])
        self.assertEqual({r["region"] for r in out[3:-1]}, {"New Zealand", "Singapore", "Malaysia", "Hong Kong", "Thailand", "Philippines", "Indonesia"})


class Feeds(unittest.TestCase):
    def feed(self, results, fn, *args):
        with mock.patch.object(sources, "_get") as get:
            get.return_value.json.return_value = results
            return list(fn(*args)), get.call_args[0][1]

    def test_singapore_drops_pay_too_low_for_a_visa_and_loose_matches(self):
        def ad(title, low, top):
            return {"title": title, "salary": {"minimum": low, "maximum": top, "type": {"salaryType": "Monthly"}}, "postedCompany": {"name": "Acme"},
                    "metadata": {"jobDetailsUrl": f"https://mcf.example/{title}/{top}", "newPostingDate": "2026-12-25"}, "skills": [{"skill": "Linux"}]}
        jobs, _ = self.feed({"results": [ad("Network Engineer", 7000, 9000), ad("Network Engineer", 4000, 5000), ad("Sales Manager", 9000, 12000),
                                         {**ad("Network Engineer II", 0, 0), "salary": None}]}, sources.mycareersfuture, "network engineer")
        self.assertEqual([j.title for j in jobs], ["Network Engineer", "Network Engineer II"])
        self.assertEqual((jobs[0].company, jobs[0].location, jobs[0].posted, jobs[0].remote), ("Acme", "Singapore", "2026-12-25", False))
        self.assertIn("Pay: S$7,000-9,000 a month", jobs[0].description)
        self.assertIn("Singpass", jobs[1].description)

    def test_one_site_cannot_bury_the_others(self):
        def job(source, n):
            return Job(source, f"Engineer {n}", "Acme", f"https://{source}.example/{n}", posted=f"2026-12-{n:02}")
        scored = [(job("mycareersfuture", 1), 50, []), (job("mycareersfuture", 2), 90, []), (job("mycareersfuture", 3), 50, []), (job("lever", 1), 30, [])]
        kept, dropped = matcher.cap_source(scored, "mycareersfuture", 2)
        self.assertEqual([j.title for j, *_ in kept], ["Engineer 2", "Engineer 3", "Engineer 1"])
        self.assertEqual([j.posted for j, *_ in dropped], ["2026-12-01"])

    def test_smartrecruiters_opens_only_ads_in_your_regions(self):
        listed = {"content": [{"id": "1", "name": "IT Engineer", "location": {"fullLocation": "Austin, United States"}},
                              {"id": "2", "name": "IT Engineer", "location": {"fullLocation": "Auckland, New Zealand"}}]}
        with mock.patch.object(sources, "_get") as get:
            get.return_value.json.side_effect = [listed, {"postingUrl": "https://s.example/2"}]
            jobs = list(sources.smartrecruiters("acme", ["IT"], ["New Zealand"]))
        self.assertEqual([(j.url, j.location) for j in jobs], [("https://s.example/2", "Auckland, New Zealand")])

    def test_lever_ads_include_their_requirements(self):
        ad = {"text": "Support Engineer", "hostedUrl": "https://l.example/1", "categories": {"location": "Brisbane"}, "descriptionPlain": "About us.",
              "lists": [{"text": "What we need", "content": "<li>BGP &amp; MPLS</li><li>CCNA</li>"}], "additionalPlain": "We sponsor visas."}
        with mock.patch.object(sources, "_get") as get:
            get.return_value.json.return_value = [ad, {"text": "Bare", "hostedUrl": "https://l.example/2"}]
            full, bare = sources.lever("acme")
        self.assertEqual(full.description, "About us.\nWhat we need: BGP & MPLS CCNA\nWe sponsor visas.")
        self.assertEqual(bare.description, "")

    def test_devopshunt_reads_only_its_feed(self):
        item = "<item><title>Cloud Engineer</title><link>https://www.devopshunt.com/jobs/{}</link><pubDate>Thu, 24 Dec 2026 06:00:00 +0000</pubDate><description>Acme &#183; Sydney, NSW, Australia</description></item>"
        with mock.patch.object(sources, "_get") as get:
            get.return_value.content = f"<rss><channel>{item.format(1)}{item.format(2)}</channel></rss>".encode()
            jobs = list(sources.devopshunt("in/australia"))
        self.assertEqual(get.call_args[0], ("https://www.devopshunt.com/jobs/in/australia", {"format": "rss"}))
        self.assertEqual([(j.title, j.company, j.location, j.posted, j.remote) for j in jobs], [("Cloud Engineer", "Acme", "Sydney, NSW, Australia", "2026-12-24", False)])
        self.assertTrue(links.matches(jobs[0], "Australia"))

    def test_himalayas_keeps_jobs_open_to_the_home_country(self):
        ads = {"jobs": [{"title": "Network Engineer", "guid": "https://h.example/1", "locationRestrictions": ["India", "Nepal"]},
                        {"title": "Network Engineer", "guid": "https://h.example/2", "locationRestrictions": []}]}
        jobs, params = self.feed(ads, sources.himalayas, "network engineer", "Nepal")
        self.assertEqual(params["country"], "Nepal")
        self.assertTrue(all(links.matches(j, "Remote") for j in jobs))
        self.assertEqual(self.feed(ads, sources.himalayas, "network engineer")[1]["worldwide"], "true")


class VisaWording(unittest.TestCase):
    def status(self, text):
        return matcher.visa_status(Job("lever", "Engineer", "Acme", "https://a.example/1", description=text))

    def test_preferring_people_without_a_visa_need_is_not_an_offer(self):
        self.assertEqual(self.status("OKX will be prioritising applicants who have a current right to work in Singapore, and do not require "
                                     "OKX's sponsorship of a visa. Who We Are"), "")
        self.assertEqual(self.status("This role is open to visa sponsorship and relocation assistance.")[:4], "visa")
        self.assertIn("visa", self.status("You do not need to live here yet. We offer visa sponsorship."))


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
