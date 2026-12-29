"""Self apply on local practice forms: it fills them, and sends only the exact answers the candidate reviewed, once."""
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hunter import browser, myanswers, selfapply
from hunter.jd import Posting
from hunter.selfapply import NEXT, SUBMIT, SUCCESS, classify, form_url, pick, saved_files
from hunter.tracker import Tracker

CV = """name: Alex Kumar Example
headline: IT Manager
location: Lalitpur, Nepal
email: alex@example.com
phone: "+977 9800000000"
linkedin: linkedin.com/in/alex
summary: Support engineer with 6+ years of experience.
experience:
  - {title: IT Manager, company: Example Ltd, start: May 2025, end: Present, bullets: [Ran support]}
"""
# One page: search dropdown, Yes/No buttons, radios, consent, personal and secret questions.
ONE = """<form id=f novalidate><label for=n>Full name*</label><input id=n name=name required>
<label for=e>Email*</label><input id=e type=email name=email autocomplete=new-password required>
<label for=c>Location (City)*</label><div class=select__control><span class=slot></span><input id=c role=combobox aria-autocomplete=list></div><div id=list></div>
<div role=group aria-labelledby=rl><div id=rl>Resume/CV*</div><button type=button>Attach</button><label for=r>Attach</label><input id=r type=file name=resume></div>
<div class=q><p>Do you need a visa?*</p><div class=yn><button type=button>Yes</button><button type=button>No</button><input type=checkbox name=visa style="display:none"></div></div>
<fieldset><legend>How did you hear about us?</legend><label><input type=radio name=h value=1>Friend</label><label><input type=radio name=h value=2>Job board</label></fieldset>
<label for=s>Notice</label><select id=s name=notice><option value="">Select</option><option>30 days</option><option>60 days</option></select>
<label for=ref>Referrer name</label><input id=ref name=ref>
<label for=g>Gender</label><input id=g name=gender>
<label for=p>Account password</label><input id=p type=password name=pw>
<input name=trap tabindex=-1 style="position:absolute;left:-9999px">
<label><input type=checkbox id=ok name=ok required>I agree to the <a href="https://example.com/privacy">privacy notice</a> *</label>
<div id=err role=alert></div><button type=submit>Submit application</button></form>
<footer><button type=button>Send</button></footer><script>
const places=['Lalitpur, Uttar Pradesh, India','Patan, Bagmati Province, Nepal'],c=document.getElementById('c'),list=document.getElementById('list');
c.oninput=()=>{list.replaceChildren(...(c.value.toLowerCase().startsWith('lalit')?places:c.value==='Kathmandu'?['Kathmandu, Bagmati Province, Nepal','Kathmandu, Ohio, United States']:[]).map(t=>{const d=document.createElement('div');d.setAttribute('role','option');d.textContent=t;
 d.onclick=()=>{document.querySelector('.slot').innerHTML='<span class=select__single-value></span>';document.querySelector('.select__single-value').textContent=t;c.value='';list.replaceChildren();};return d;}));};
if(MODE==='slow'){const show=c.oninput;let wait;c.oninput=()=>{clearTimeout(wait);list.innerHTML='<div role=status>Loading...</div>';wait=setTimeout(show,5000);};}
c.onkeydown=e=>{if(e.key==='Escape')list.replaceChildren();};
if(MODE==='taken')document.getElementById('r').onchange=e=>{const g=e.target.closest('[role=group]'),name=e.target.files[0].name;g.innerHTML='<div>Resume/CV*</div><p></p><button type=button>Remove file</button>';g.querySelector('p').textContent=name;};
if(MODE==='notice')document.getElementById('err').textContent='We use cookies';
document.querySelectorAll('.yn button').forEach(b=>b.onclick=()=>{document.querySelectorAll('.yn button').forEach(x=>x.className='');b.className='_active_x1';});
document.getElementById('f').onsubmit=e=>{e.preventDefault();const v=id=>document.getElementById(id);
 if(MODE==='code'&&!v('sc')){v('err').insertAdjacentHTML('beforebegin','<p>A verification code was sent to alex@example.com. To submit your application, enter the 8-character code to confirm you are a human.</p><label for=sc>Security code</label><input id=sc>');v('err').textContent='This field is required.';return;}
 if(MODE==='code'&&v('sc').value!=='12345678'){v('err').textContent='Incorrect code';return;}
 if(!v('ok').checked){v('err').textContent='Please accept the privacy notice';return;}
 fetch('/count',{method:'POST',body:JSON.stringify({name:v('n').value,city:document.querySelector('.slot').textContent,cv:v('r')?.files[0]?.name,visa:document.querySelector('._active_x1')?.textContent})})
 .then(()=>{if(MODE==='notice')return;document.body.innerHTML=MODE==='silent'?'<p>Hmm.</p>':'<h1>Application submitted!</h1>';});};
</script>"""
# Two pages built from web components, as SmartRecruiters does.
TWO = """<div id=app></div><script>
class Box extends HTMLElement{connectedCallback(){const t=this.getAttribute('kind'),r=this.attachShadow({mode:'open'});
 r.innerHTML=t==='file'?'<p>Choose a file or drop it here</p><input type=file style="display:none">':t==='area'?'<textarea></textarea>':t==='check'?'<input type=checkbox style="opacity:0;position:absolute"><i>o</i>':'<input>';}}
customElements.define('x-box',Box);const app=document.getElementById('app');
const one=()=>{app.innerHTML='<h2>Easy Apply</h2><x-box kind=text label="First name*"></x-box><x-box kind=text label="Email*"></x-box><section><h2>Resume</h2><x-box kind=file></x-box></section>'+
 '<x-box kind=area label="Message to the Hiring Team"></x-box><button onclick="two()">Next</button>';};
const two=()=>{app.innerHTML='<h2>Preliminary questions</h2><x-box kind=check label="I confirm everything is true*"></x-box><button onclick="done()">Submit</button>';};
const done=()=>fetch('/count',{method:'POST',body:'{}'}).then(()=>{history.pushState({},'','/success');app.innerHTML='All good';});one();
</script>"""
FIRST = """<label for=e>Email Address</label><input id=e type=email required><label><input type=checkbox required>I agree with the terms and conditions</label><button>NEXT</button>"""
PIN = """<div id=box><p>Enter the code we sent to your email.</p><label for=pin-code-1>Verification code</label>""" + "".join(
    f"<input id=pin-code-{i} class=pin maxlength=1>" for i in range(1, 7)) + """<button onclick="if([...document.querySelectorAll('.pin')].map(e=>e.value).join('')==='246810')
document.getElementById('box').innerHTML='<label for=e>Email</label><input id=e type=email><label for=w>Why us?</label><textarea id=w></textarea><button>Next</button>'">Verify</button></div>"""
JOBS = """<h1>Jobs</h1><h2>Filter jobs</h2><label for=k>Keywords</label><input id=k type=search><label for=l>Location</label><select id=l><option value="">Choose</option>
<option>Seoul</option></select><label><input type=checkbox>Remote</label><button>Search jobs</button>"""
# A job page with a sign-up box over it, as Paycom does. Its email boxes are marked as passwords.
ACCOUNT = """<h1>IT Technician</h1><button type=button>Apply</button><div role=dialog aria-modal=true><label for=a>Legal First Name*</label><input id=a required>
<label for=b>Email Address*</label><input id=b name=email autocomplete=new-password required><label for=c>Confirm Email*</label><input id=c name=confirmEmail autocomplete=new-password required>
<label for=d>PIN*</label><input id=d autocomplete=new-password><button type=button onclick="fetch('/count',{method:'POST',body:'{}'})">Continue To Application</button></div>"""
LOGIN = """<form><label>Email<input type=email name=email></label><label>Password<input type=password name=pw></label>
<label><input type=checkbox name=rememberme>Remember me</label><button>Continue</button></form>"""
PAY = """<form><label>Full name<input name=name></label><label>Email<input name=email></label><label>CV<input type=file name=cv></label>
<label>Card number<input name=card></label><button>Submit application</button></form>"""


class Rules(unittest.TestCase):
    def test_the_browser_keeps_its_sandbox(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("hunter.accounts.lock", return_value=True):
            p = mock.MagicMock()
            browser._context(p, {"_root": Path(d)})
        self.assertIs(p.chromium.launch_persistent_context.call_args.kwargs["chromium_sandbox"], True)

    def test_buttons(self):
        for text in ("Submit", "Submit application", "Send application", "Apply", "Submit Application", "Apply for this job"):
            self.assertTrue(SUBMIT.search(text), text)
        for text in ("Apply with LinkedIn", "Submit feedback.", "Upload File", "Apply With Indeed", "Next", "Send me job alerts"):
            self.assertFalse(SUBMIT.search(text), text)
        self.assertTrue(NEXT.search("Save and continue"))
        self.assertFalse(NEXT.search("Continue with Google"))

    def test_confirmation_text(self):
        self.assertTrue(SUCCESS.search("Your application for X has been submitted successfully. Application submitted!"))
        self.assertTrue(SUCCESS.search("Thank you for applying."))
        self.assertFalse(SUCCESS.search("Thank you for your interest in us. Submit application"))

    def test_pick(self):
        options = [{"text": "Yes, I do"}, {"text": "No, I don't"}, {"text": "Not sure"}]
        self.assertEqual(pick("No", options), "No, I don't")
        self.assertEqual(pick("Maybe", options), "")
        self.assertEqual(pick("30 days", [{"text": "30 days"}, {"text": "30 days or more"}]), "30 days")

    def test_home_city(self):
        self.assertEqual(selfapply.home_city("Lalitpur", ["Lalitpur, Uttar Pradesh, India", "Patan, Bagmati Province, Nepal"], "Nepal"), "")
        self.assertEqual(selfapply.home_city("Kathmandu", ["Kathmandu, Bagmati Province, Nepal"], ""), "")
        self.assertEqual(selfapply.home_city("Springfield", ["Springfield, Ohio, USA", "Springfield, Texas, USA"], "USA"), "")  # two: the candidate chooses

    def test_care(self):
        care = lambda label: classify({"label": label})
        self.assertEqual(care("What gender do you identify as?"), "personal")
        self.assertEqual(care("Passport number"), "secret")
        self.assertEqual(care("Security code"), "secret")
        self.assertEqual(care("Card number"), "payment")
        for plain in ("Years of experience", "Message", "Current company", "Languages"):
            self.assertEqual(care(plain), "", plain)

    def test_one_tick_is_enough_in_a_list(self):
        box = lambda value="", group="os[]": {"kind": "checkbox", "group": group, "required": True, "value": value}
        required = lambda fields: selfapply.one_needed(fields) or [f["required"] for f in fields]
        self.assertEqual(required([box(), box(), box()]), [True, False, False])
        self.assertEqual(required([box(), box("yes")]), [False, False])
        self.assertEqual(required([box(group="terms"), box(group="privacy")]), [True, True])  # separate consents all count

    def test_files_left_from_an_earlier_application(self):
        ours = ["Alex_Example_Service_Desk_CV.pdf", "Alex_Example_Cover_Letter_du.pdf"]
        page = "Supporting Documents\nEngineer_Fixed_Access_Alex.docx\nREMOVE RESUME\nEngineer Carrier Contact Cen…\nRemove cover letter\nLink 1"
        self.assertEqual(saved_files(page, ours), ["Engineer_Fixed_Access_Alex.docx", "Engineer Carrier Contact Cen…"])
        self.assertEqual(saved_files("Alex_Example_Service_Desk_CV.pdf\nREMOVE RESUME\nAlex_Example_Cover_Let…\nREMOVE COVER LETTER", ours), [])
        self.assertEqual(saved_files("Skills\nRemove\nPrivacy notice.pdf\nSubmit", ours), [])

    def test_form_url(self):
        self.assertEqual(form_url("https://jobs.ashbyhq.com/acme/123?x=1"), "https://jobs.ashbyhq.com/acme/123/application")
        self.assertEqual(form_url("https://jobs.lever.co/acme/123/apply"), "https://jobs.lever.co/acme/123/apply")
        self.assertEqual(form_url("https://acme.recruitee.com/o/engineer"), "https://acme.recruitee.com/o/engineer/c/new")
        self.assertEqual(form_url("https://example.com/jobs/1"), "https://example.com/jobs/1")
        oracle = "https://abc.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/12"
        self.assertEqual(form_url(oracle), oracle + "/apply/email")
        self.assertEqual(form_url(oracle + "/apply/email"), oracle + "/apply/email")

    def test_employer_forms(self):
        class Reply:
            def __init__(self, data): self.data = data
            def json(self): return self.data
        job = lambda i, title, url: {"id": i, "title": title, "absolute_url": url, "location": {"name": "Remote"}}
        boards = {"https://boards-api.greenhouse.io/v1/boards/acme/jobs": Reply({"jobs": [
            job(1, "Cloud Engineer", "https://job-boards.greenhouse.io/acme/jobs/1"), job(2, "Senior Cloud Engineer", "https://job-boards.greenhouse.io/acme/jobs/2"),
            job(3, "IT Admin", "https://acme.com/careers?gh_jid=3")]})}
        with mock.patch.object(selfapply.sources, "_get", side_effect=lambda url, params=None: boards[url]):
            find = lambda title, company="Acme Technologies, Inc.": [f["url"] for f in selfapply.employer_forms(title, company)]
            self.assertEqual(find("Cloud Engineer"), ["https://job-boards.greenhouse.io/acme/jobs/1"])
            self.assertEqual(find("IT Admin"), ["https://job-boards.greenhouse.io/embed/job_app?for=acme&token=3"])
            self.assertEqual(find("Engineer"), [])
            self.assertEqual(find("Cloud Engineer", "Acme Bank"), [])  # another company
        self.assertTrue(selfapply.is_listing("https://jobicy.com/jobs/1"))
        self.assertFalse(selfapply.is_listing("https://notjobicy.com/jobs/1"))

    def test_saved_answers(self):
        mine = {"answers": {"gender": "Male", "race": "South Asian", "veteran": "No", "transgender": "No", "know_someone": "No", "worked_there": "No", "heard": "Job board"},
                "work_countries": ["Nepal"], "accept_privacy": False, "remembered": {}}
        job = {"company": "Acme", "url": "https://weworkremotely.com/remote-jobs/acme-1"}

        def said(label, *options, kind="", **more):
            f = {"label": label, "kind": kind or ("combobox" if options else "text"), "options": [{"text": o} for o in options], "value": "", "care": "", **more}
            f["care"] = classify(f)
            return myanswers.answer(f, {**mine, **more.get("mine", {})}, job)[0]
        self.assertEqual(said("Are you legally eligible to work in Bulgaria on an ongoing basis?"), "No")
        self.assertEqual(said("Are you authorized to work in Nepal?", "Yes", "No"), "Yes")
        self.assertEqual(said("Will you require sponsorship to work in Canada?", "Yes", "No"), "Yes")
        self.assertEqual(said("Are you authorized to work in the US without sponsorship?", "Yes", "No"), "No")
        self.assertEqual(said("Are you authorized to work for us in this location?", "Yes", "No"), "")  # no country named
        self.assertEqual(said("Are you authorized to work in the UK or Ireland?", "Yes", "No"), "")
        self.assertEqual(said("Do you know anyone who works at Acme?", kind="textarea"), "No")
        self.assertEqual(said("Have you ever worked at Acme as an employee?", "Yes - Former Employee", "Yes - Former Intern", "No - Never employed"), "No - Never employed")
        self.assertEqual(said("Have you previously worked with Kubernetes?", "Yes", "No"), "")
        self.assertEqual(said("I identify my gender as:", "Man", "Woman", "Non-binary", "I don't wish to answer"), "Man")
        self.assertEqual(said("I identify as transgender:", "Yes", "No", "I don't wish to answer"), "No")
        self.assertEqual(said("Race", "Asian (Not Hispanic or Latino)", "White"), "Asian (Not Hispanic or Latino)")
        self.assertEqual(said("Race", "East Asian", "South Asian", "White"), "South Asian")
        self.assertEqual(said("Veteran Status", "I am not a protected veteran", "I identify as one or more of the classifications of a protected veteran"), "I am not a protected veteran")
        self.assertEqual(said("Are you Hispanic/Latino?", "Yes", "No"), "")  # not answered in My answers
        self.assertEqual(said("How did you hear about us?", "Google", "We Work Remotely", "Job Board"), "We Work Remotely")
        self.assertEqual(said("How did you hear about us?", "Google", "Job Board"), "Job Board")
        notice = ("Applicant Privacy Notice", "I acknowledge receipt of the Applicant Privacy Notice")
        self.assertEqual(said(*notice), "")
        yes = {"mine": {"accept_privacy": True}}
        self.assertEqual(said(*notice, **yes), notice[1])
        self.assertEqual(said("I have read the privacy notice", kind="checkbox", **yes), "yes")
        for not_yours in ("I certify this is true and accept the privacy policy", "Keep me in the talent community under the privacy policy", "I agree to use only my own words"):
            self.assertEqual(said(not_yours, kind="checkbox", **yes), "", not_yours)

    def test_questions_in_korean_with_english_beside_them(self):
        mine = {"answers": {"nationality": "Nepalese, Nepali, Nepal", "relatives": "No", "korea_official": "No", "korea_veteran": "No"},
                "work_countries": ["Nepal"], "accept_privacy": True, "refuse_optional": True, "remembered": {}}
        job = {"company": "coupang", "url": "https://www.coupang.jobs/en/jobs/1"}

        def field(label, english, *options, required=True):
            f = {"label": label, "help": english, "kind": "combobox" if options else "text", "options": [{"text": o} for o in options], "value": "", "desc": "", "required": required}
            return {**f, "care": classify(f)}
        said = lambda *a: myanswers.answer(field(*a), mine, job)[0]
        yes_no = ("네 / Yes", "아니오/No")
        self.assertEqual(said("1. 국적이 어떻게 되십니까?", "1. What is your nationality?", "South Korea", "Nepal", "Niger"), "Nepal")
        self.assertEqual(said("2. 비자가 필요합니까?", "2. Do you require a visa to legally work in Korea?", *yes_no), "네 / Yes")
        relatives = ("1. 친인척이 전혀 없습니다.", "1. I understand that working with Relatives in the group can potentially create conflicts of interest. " + "Such a situation requires approval. " * 6
                     + "I hereby confirm that I DO NOT have any Relatives working in any company within the Coupang Group;", "예 없습니다 / True", "아니오 있습니다 / False")
        self.assertEqual(said(*relatives), "예 없습니다 / True")
        mine["answers"]["relatives"] = "Yes"
        self.assertEqual(said(*relatives), "아니오 있습니다 / False")
        self.assertEqual(said("1. 취업심사대상자에 해당합니까?", "1. Are you a person subject to employment screening?", "해당 없음 / Not Applicable", "해당함 / Yes, I require employment screening"), "해당 없음 / Not Applicable")
        self.assertEqual(said("2. 동의합니다.", "2. If you are a person subject to employment screening, do you agree?", "동의함 / Agree", "동의하지 않음 / Do Not Agree"), "")
        veteran = ("대상자(보훈)에 해당하십니까?", "Are you eligible under the Act on Persons of Distinguished Service to the State?", *yes_no)
        self.assertEqual((said(*veteran), field(*veteran)["care"]), ("아니오/No", "personal"))
        self.assertEqual(said("개인정보를 수집합니다.", "We collect minimal personal information to assist you.", "확인 / Acknowledged"), "확인 / Acknowledged")
        self.assertEqual(said("Document Policy", "", "확인\xa0/ Acknowledged"), "확인\xa0/ Acknowledged")
        self.assertEqual(said("I certify that my answers are true", "", "Acknowledged"), "")  # a declaration, not a notice
        optional = ("5. (선택) 채용알림", "5. (Optional) We will send recruitment notifications.", "동의함 / Agree to receive them", "동의하지 않음 / Do not agree to receive them")
        self.assertEqual(said(*optional), optional[3])
        self.assertFalse(myanswers.rememberable(field(*optional)))
        required = ("1. (필수) 배경 조회", "1. (Required) Your name is collected for background and reference checks.", "동의함 / Agree")
        self.assertEqual(said(*required), "")
        kit = {"mine": mine, "job": job, "answers": {}, "letter": "", "cover": None, "values": {"full_name": "Alex Doe"}}
        self.assertEqual(selfapply.suggest(field("- 친인척의 이름 / Name of Relative(s):", ""), kit)[0], "")
        self.assertEqual(selfapply.suggest(field("이름 / Name", ""), kit)[0], "Alex Doe")
        self.assertEqual(myanswers.english(field("How did you hear about us?", "Pick one")), "")

    def test_saving_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            myanswers.save(root, {"answers": {"gender": "Male", "junk": "x"}, "work_countries": "nepal, uk"})
            field = lambda label, value="", **more: {"label": label, "kind": "text", "options": [], "value": value, "care": "", **more}
            myanswers.remember(root, "Acme", [field("Why Acme?", "Because"), field("Password", "x", care="secret"), field("I agree to the terms", "Yes")])
            mine = myanswers.load(root)
            self.assertEqual((mine["answers"], mine["work_countries"]), ({"gender": "Male"}, ["Nepal", "United Kingdom"]))
            self.assertEqual(mine["remembered"], {"why the company": "Because"})
            self.assertEqual(myanswers.answer(field("Why Beta Corp?"), mine, {"company": "Beta Corp", "url": ""})[0], "Because")
            self.assertEqual(myanswers.answer(field("Why Beta Corp now?"), mine, {"company": "Beta Corp", "url": ""})[0], "")
            for bad in ({"answers": {"gender": "Other"}}, {"work_countries": "Atlantis"}):
                with self.assertRaises(ValueError):
                    myanswers.save(root, bad)


class Forms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sent, cls.seen, cls.mode = [], [], ""
        outer = cls

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, body):
                body = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.seen.append(self.path)
                page = {"/one": ONE, "/two": TWO, "/pay": PAY, "/login": LOGIN, "/account": ACCOUNT, "/jobs": JOBS, "/first": FIRST, "/pin": PIN}.get(self.path, "<p>A job ad</p><a href=/one>Apply</a>")
                self.reply(f"<script>const MODE='{outer.mode}'</script>" + page)

            def do_POST(self):
                outer.sent.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                self.reply("ok")

        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        cls.site.server_close()

    def setUp(self):
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            self.skipTest("Playwright is not installed")
        type(self).sent, type(self).seen, type(self).mode = [], [], ""
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "cv.yaml").write_text(CV, encoding="utf-8")
        self.cv, self.folder = self.root / "Alex_CV.pdf", self.root / "applications" / "job"
        self.cv.write_bytes(b"%PDF-1.4")
        self.folder.mkdir(parents=True)
        self.tracker = Tracker(self.root / "data" / "jobs.db")
        self.addCleanup(self.tracker.db.close)
        self.cfg = {"_root": self.root, "profile": {"notice_period": "30 days"}}
        self.applying = selfapply.SelfApply(self.cfg, launch=self.launch)
        self.addCleanup(self.stop)

    def launch(self, p, cfg):
        try:
            self.context = p.chromium.launch_persistent_context(str(self.root / "browser"), headless=True)
        except Exception:
            self.context = p.chromium.launch_persistent_context(str(self.root / "browser"), headless=True, channel="chrome")
        return self.context

    def stop(self):
        now = self.applying.current
        if now and now.open:
            now.queue.put(("close", {}))
            now.thread.join(15)

    def start(self, path):
        self.tracker.db.execute("INSERT OR IGNORE INTO jobs (id, title, company, url, status, notes) VALUES ('job1', 'IT Manager', 'Acme', ?, 'evaluated', '')",
                                (f"http://127.0.0.1:{self.site.server_port}{path}",))
        self.tracker.db.commit()
        row = self.tracker.db.execute("SELECT * FROM jobs").fetchone()
        self.applying.start(self.tracker, row, self.folder, self.cv, None)
        return self.wait()

    def wait(self):
        end = time.time() + 60
        while time.time() < end:
            s = self.applying.current.snapshot()
            if s["state"] not in ("opening", "busy", "sending"):
                return s
            time.sleep(0.05)
        self.fail("Self apply did not finish the step")

    def do(self, action, **args):
        self.applying.current.do(action, **args)
        return self.wait()

    def field(self, s, label):
        return next(f for f in s["fields"] if f["label"].startswith(label))

    def status(self):
        return self.tracker.db.execute("SELECT status FROM jobs").fetchone()[0]

    def filled_one(self):
        (self.folder / "answers.md").write_text("## Do you need a visa?\nNo\n", encoding="utf-8")
        s = self.start("/one")
        s = self.do("fill", values={self.field(s, "Location")["id"]: "Patan, Bagmati Province, Nepal", self.field(s, "I agree")["id"]: "yes"})
        return s

    def test_fills_what_it_knows_and_nothing_else(self):
        (self.folder / "answers.md").write_text("## Do you need a visa?\nNo\n", encoding="utf-8")
        s = self.start("/one")
        self.assertEqual(s["state"], "ready", s["message"])
        value = lambda label: self.field(s, label)["value"]
        self.assertEqual(value("Full name"), "Alex Kumar Example")
        self.assertEqual(value("Email"), "alex@example.com")
        self.assertEqual(value("Resume/CV"), "Alex_CV.pdf")
        self.assertEqual(value("Do you need a visa?"), "No")
        self.assertEqual(value("Notice"), "30 days")
        for untouched in ("Referrer name", "Gender", "Account password", "How did you hear", "I agree"):
            self.assertEqual(value(untouched), "", untouched)
        city = self.field(s, "Location")  # two places share the name: never guessed
        self.assertEqual(city["value"], "")
        self.assertIn("Patan, Bagmati Province, Nepal", city["options"])
        self.assertEqual(self.field(s, "Gender")["care"], "personal")
        self.assertEqual(self.field(s, "Account password")["care"], "secret")
        self.assertEqual(self.field(s, "I agree")["links"][0]["url"], "https://example.com/privacy")
        self.assertFalse([f for f in s["fields"] if "trap" in f["label"]])
        self.assertEqual(s["buttons"]["submit"], "Submit application")
        self.assertEqual(self.sent, [])

    def test_a_cv_the_site_has_taken_is_shown_and_recorded(self):
        type(self).mode = "taken"  # Greenhouse removes the upload box and shows the file's name
        s = self.filled_one()
        self.assertFalse([f for f in s["fields"] if f["kind"] == "file"])
        self.assertEqual(([name for _, name in s["taken"]], s["old_files"]), (["Alex_CV.pdf"], []))
        s = self.do("review")
        self.assertIn("Alex_CV.pdf", [r["value"] for r in s["review"]["rows"]])
        self.assertEqual(self.do("send", review=s["review"]["code"])["state"], "sent")
        self.assertIn("Alex_CV.pdf", (self.folder / "submitted.md").read_text(encoding="utf-8"))

    def test_picks_the_city_in_your_own_country(self):
        (self.root / "cv.yaml").write_text(CV.replace("Lalitpur", "Kathmandu"), encoding="utf-8")
        self.assertEqual(self.field(self.start("/one"), "Location")["value"], "Kathmandu, Bagmati Province, Nepal")

    def test_a_job_search_page_is_not_a_form(self):
        self.assertEqual(self.start("/jobs")["state"], "needs_form")
        for _ in range(2):
            s = self.do("read")
            self.assertEqual((s["state"], s["fields"]), ("needs_form", []))
            self.assertIn("isn't an application form", s["message"])

    def test_a_form_that_starts_with_the_email_alone(self):
        self.assertEqual(self.start("/first")["state"], "needs_form")  # on an unknown site it could be a newsletter
        self.do("open", url=self.applying.current.job["url"])
        with mock.patch("hunter.selfapply.form_url", side_effect=lambda u: u + "#form"):
            s = self.do("open", url=self.applying.current.job["url"])
        self.assertEqual((s["state"], self.field(s, "Email")["value"], self.field(s, "I agree")["value"]), ("ready", "alex@example.com", ""))

    def test_types_the_emailed_code_the_candidate_pastes(self):
        type(self).mode = "code"
        self.filled_one()
        s = self.do("review")
        self.do("send", review=s["review"]["code"])
        s = self.do("code", text="not a code!")
        self.assertEqual((s["state"], self.sent), ("unclear", []))
        s = self.do("code", text="1234 5678")
        self.assertEqual((s["state"], len(self.sent), self.status()), ("sent", 1, "applied"), s["message"])
        self.assertNotIn("12345678", (self.folder / "submitted.md").read_text(encoding="utf-8") + json.dumps(s))

    def test_a_code_does_not_send_a_form_that_changed_after_the_review(self):
        type(self).mode = "code"
        self.filled_one()
        s = self.do("review")
        self.do("send", review=s["review"]["code"])
        app = self.applying.current
        app._do_tamper = lambda: (app.page.fill("#n", "Someone Else"), app._set("unclear"))
        app.queue.put(("tamper", {}))
        time.sleep(1)
        s = self.do("code", text="12345678")
        self.assertEqual((s["state"], self.sent, self.status()), ("unclear", [], "evaluated"))
        self.assertIn("changed", s["message"])

    def test_types_a_sign_in_code_one_character_per_box(self):
        self.start("/pin")
        s = self.do("read")
        self.assertEqual((s["want_code"], s["state"]), (6, "ready"), s["message"])
        s = self.do("code", text="123")
        self.assertIn("wants 6 characters", s["message"])
        s = self.do("code", text="246810")
        self.assertEqual((s["want_code"], self.field(s, "Email")["value"]), (0, "alex@example.com"), s["message"])

    def test_a_closed_job_opens_no_window(self):
        gone = Posting("", live="closed", reason="Greenhouse says the job no longer exists")
        with mock.patch("hunter.selfapply.ask_job_system", return_value=gone):
            s = self.start("/one")
        self.assertEqual((s["state"], self.status()), ("closed", "discarded"))
        self.assertIn("This job has closed", s["message"])
        self.assertFalse(hasattr(self.applying.current, "ctx"))

    def test_waits_for_a_slow_city_search(self):
        type(self).mode = "slow"
        (self.root / "cv.yaml").write_text(CV.replace("Lalitpur", "Kathmandu"), encoding="utf-8")
        self.assertEqual(self.field(self.start("/one"), "Location")["value"], "Kathmandu, Bagmati Province, Nepal")

    def test_sends_once_after_review(self):
        s = self.filled_one()
        self.assertEqual(self.field(s, "Location")["value"], "Patan, Bagmati Province, Nepal")
        s = self.do("review", values={self.field(s, "Gender")["id"]: "private answer"})
        self.assertEqual(s["state"], "review", s["message"])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.do("send", review="wrong")["state"], "ready")  # a wrong code sends nothing
        self.assertEqual(self.sent, [])
        s = self.do("review")
        s = self.do("send", review=s["review"]["code"])
        self.assertEqual(s["state"], "sent", s["message"])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Patan", self.sent[0])
        self.assertEqual(self.status(), "applied")
        saved = (self.folder / "submitted.md").read_text(encoding="utf-8")
        self.assertIn("Alex Kumar Example", saved)
        self.assertNotIn("private answer", saved)
        with self.assertRaises(ValueError):
            self.applying.current.do("review")
        row = self.tracker.db.execute("SELECT * FROM jobs").fetchone()
        with self.assertRaises(ValueError):  # and never twice to the same job
            self.applying.start(self.tracker, row, self.folder, self.cv, None)

    def test_a_change_after_review_stops_the_send(self):
        s = self.do("review") if self.filled_one() else None
        code = s["review"]["code"]
        app = self.applying.current
        app._do_tamper = lambda: (app.page.fill("#n", "Someone Else"), app._set("review"))
        app.queue.put(("tamper", {}))
        time.sleep(1.5)
        s = self.do("send", review=code)
        self.assertEqual(s["state"], "ready")
        self.assertIn("changed after your review", s["message"])
        self.assertEqual(self.sent, [])

    def test_refused_form_can_be_corrected(self):
        s = self.start("/one")
        s = self.do("review")
        s = self.do("send", review=s["review"]["code"])
        self.assertEqual(s["state"], "ready", s["message"])
        self.assertIn("Please accept the privacy notice", s["message"])
        self.assertEqual((self.sent, self.status()), ([], "evaluated"))
        s = self.do("review", values={self.field(s, "I agree")["id"]: "yes"})
        self.assertEqual(self.do("send", review=s["review"]["code"])["state"], "sent")
        self.assertEqual(len(self.sent), 1)

    def test_waits_for_the_candidate_to_type_an_emailed_code(self):
        type(self).mode = "code"
        self.filled_one()
        s = self.do("review")
        s = self.do("send", review=s["review"]["code"])
        self.assertEqual((s["state"], self.sent, self.status()), ("unclear", [], "evaluated"))
        self.assertIn("Paste the newest one", s["message"])
        self.assertEqual(s["want_code"], 1)
        with self.assertRaises(ValueError):
            self.applying.current.do("send", review="again")
        self.applying.current._do_type = lambda: (self.applying.current.page.fill("#sc", "12345678"), self.applying.current.page.click("text=Submit application"))
        self.applying.current.queue.put(("type", {}))  # what the candidate does in the browser window
        end = time.time() + 20
        while time.time() < end and self.applying.current.snapshot()["state"] != "sent":
            time.sleep(0.1)
        self.assertEqual((self.applying.current.snapshot()["state"], len(self.sent), self.status()), ("sent", 1, "applied"))
        self.assertTrue((self.folder / "submitted.md").exists())

    def test_no_confirmation_is_never_clicked_again(self):
        type(self).mode = "silent"
        self.filled_one()
        s = self.do("review")
        s = self.do("send", review=s["review"]["code"])
        self.assertEqual(s["state"], "unclear")
        self.assertEqual(self.status(), "evaluated")
        for action in ("review", "send", "fill", "next"):
            with self.assertRaises(ValueError):
                self.applying.current.do(action)
        self.assertEqual(self.do("read")["state"], "unclear")
        self.assertEqual(len(self.sent), 1)

    def test_an_old_notice_is_not_a_refusal(self):
        type(self).mode = "notice"
        self.filled_one()
        s = self.do("review")
        s = self.do("send", review=s["review"]["code"])
        self.assertEqual((s["state"], len(self.sent)), ("unclear", 1), s["message"])  # so it can't be sent twice

    def test_two_pages_of_web_components(self):
        s = self.start("/two")
        self.assertEqual(self.field(s, "First name")["value"], "Alex")
        self.assertEqual(self.field(s, "Email")["value"], "alex@example.com")
        self.assertEqual(next(f for f in s["fields"] if f["kind"] == "file")["value"], "Alex_CV.pdf")
        self.assertEqual(s["buttons"], {"next": "Next", "submit": ""})
        s = self.do("next", values={self.field(s, "Message")["id"]: "Hello"})
        box = self.field(s, "I confirm everything is true")
        self.assertEqual((s["page"], box["kind"], box["value"], box["required"]), (2, "checkbox", "", True))
        s = self.do("review", values={box["id"]: "yes"})
        rows = {r["label"]: r["value"] for r in s["review"]["rows"]}
        self.assertEqual(rows["Message to the Hiring Team"], "Hello")
        self.assertEqual(rows["I confirm everything is true"], "Ticked")
        self.assertEqual(self.do("send", review=s["review"]["code"])["state"], "sent")
        self.assertEqual(len(self.sent), 1)

    def test_payment_forms_and_missing_forms(self):
        s = self.start("/pay")
        s = self.do("review")
        self.assertEqual(s["state"], "ready")
        self.assertIn("payment", s["message"])
        self.assertEqual(self.do("close")["state"], "closed")

    def test_a_job_ad_without_a_form_waits_for_the_candidate(self):
        s = self.start("/ad")
        self.assertEqual(s["state"], "needs_form")
        self.assertIn("Read the form", s["message"])

    def test_a_sign_in_page_is_not_the_form(self):
        s = self.start("/login")
        self.assertEqual((s["state"], s["fields"]), ("needs_form", []))
        self.assertEqual(self.do("read")["state"], "needs_form")
        self.assertIn("sign-in page", self.applying.current.snapshot()["message"])
        self.assertIn("web address", self.do("open", url="javascript:alert(1)")["message"])
        s = self.do("open", url=f"http://127.0.0.1:{self.site.server_port}/one")  # the employer's form, pasted in
        self.assertEqual((s["state"], self.field(s, "Email")["value"]), ("ready", "alex@example.com"))

    def test_a_listing_site_is_not_opened(self):
        with mock.patch("hunter.selfapply.is_listing", side_effect=lambda u: u.endswith("/ad")), mock.patch("hunter.selfapply.employer_forms", return_value=[]):
            s = self.start("/ad")
            self.assertEqual(s["state"], "needs_form")
            self.assertIn("employer's own form", s["message"])
            self.assertNotIn("/ad", self.seen)
            s = self.do("open", url=f"http://127.0.0.1:{self.site.server_port}/one")  # the employer's form, pasted in
        self.assertEqual((s["state"], self.field(s, "Email")["value"]), ("ready", "alex@example.com"))

    def test_a_sign_up_box_is_left_to_the_candidate(self):
        for s in (self.start("/account"), self.do("read")):
            self.assertEqual((s["state"], s["fields"], s["buttons"]), ("needs_form", [], {"next": "", "submit": ""}))
            self.assertIn("create an account", s["message"])
        now = self.applying.current
        self.do("review")
        self.assertEqual((now.review, now.clicked, self.sent), (None, False, []))

    def test_uses_and_remembers_saved_answers(self):
        myanswers.save(self.root, {"answers": {"gender": "Male", "heard": "Job board"}, "accept_privacy": True})
        s = self.start("/one")
        self.assertEqual(s["state"], "ready", s["message"])
        value = lambda label: self.field(s, label)["value"]
        self.assertEqual((value("Gender"), value("How did you hear"), value("I agree")), ("Male", "Job board", "yes"))
        self.assertEqual((value("Referrer name"), value("Account password")), ("", ""))
        ref = self.field(s, "Referrer name")
        s = self.do("fill", values={ref["id"]: "Sam"}, remember=[ref["id"], self.field(s, "Account password")["id"]])
        self.assertEqual((s["message"], value("Referrer name")), ("Answers are in the form.", "Sam"))
        self.assertEqual(myanswers.load(self.root)["remembered"], {"referrer name": "Sam"})
        self.assertEqual(self.sent, [])

    def test_refuses_sites_that_ban_automation(self):
        self.tracker.db.execute("INSERT INTO jobs (id, title, company, url, status) VALUES ('j2', 'X', 'Y', 'https://www.linkedin.com/jobs/view/1', 'new')")
        row = self.tracker.db.execute("SELECT * FROM jobs WHERE id='j2'").fetchone()
        with self.assertRaises(ValueError):
            self.applying.start(self.tracker, row, self.folder, self.cv, None)


if __name__ == "__main__":
    unittest.main()
