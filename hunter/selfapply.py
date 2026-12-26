"""Self apply: fill a job's application form in a visible browser, driven from the dashboard, without Claude.

One application at a time. Nothing is sent until the candidate has reviewed the final answers in the dashboard and
clicked Send there: `review` freezes the answers and hands out a one-use code, and `send` refuses to click if the
code is wrong or anything on the form changed since. Checkboxes (consents, declarations) are never ticked unless the
candidate ticks them, or turned on "accept privacy notices" in My answers. Personal questions are only answered with what
the candidate saved there (myanswers.py). Passwords and ID or card numbers are never read or typed, and CAPTCHAs are left
to the candidate in the browser window.

Playwright's sync API must stay on one thread, so a worker thread owns the browser and takes commands from a queue.
"""
import queue
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import accounts, myanswers, profilekit, sources
from .jd import _ats_api as ask_job_system
from .browser import FIELD_RULES, _context, _profile_values, hand_only, letter_text, match_answer, parse_answers

SCAN_JS = Path(__file__).with_name("formscan.js").read_text(encoding="utf-8")
OPTIONS_JS = """() => { const out = []; (function walk(r) { for (const e of r.querySelectorAll('*')) {
  if (e.getAttribute('role') === 'option' && e.getClientRects().length) {
    if (!e.hasAttribute('data-jh')) { window.__jhNext = (window.__jhNext || Math.floor(Math.random() * 1e6) * 1000) + 1; e.setAttribute('data-jh', 'opt' + window.__jhNext); }
    out.push({id: e.getAttribute('data-jh'), text: e.innerText.replace(/\\s+/g, ' ').trim()}); }
  if (e.shadowRoot) walk(e.shadowRoot); } })(document); return out.slice(0, 400); }"""

LOADING_JS = """() => [...document.querySelectorAll('[class*=menu], [class*=loading], [role=listbox], [role=status]')]
  .some(e => e.getClientRects().length && /^\\s*(loading|searching)/i.test(e.innerText))"""

CAPTCHA = re.compile(r"recaptcha|hcaptcha|captcha-delivery|challenges\.cloudflare|arkoselabs", re.I)
SKIP_FRAMES = re.compile(CAPTCHA.pattern + r"|linkedin\.com|doubleclick|googletagmanager|facebook\.com", re.I)
# Only answered from what the candidate saved in My answers, and not written to submitted.md.
PERSONAL = re.compile(r"gender|pronoun|\brace\b|racial|ethnic|hispanic|latin[oex]?\b|disabilit|veteran|\bsexual|orientation|lgbt|"
                      r"transgender|religio|marital|date of birth|birth ?date|\bdob\b|\bage\b|health|medical|pregnan|distinguished service", re.I)
# Typed by the candidate in the browser window only, never through the dashboard.
SECRET = re.compile(r"password|passcode|(verification|security) code|one.?time code|passport (no|num)|social security|\bssn\b|"
                    r"national id|citizenship (no|num)|tax (id|file)|\biban\b|bank account|account number|routing", re.I)
PAYMENT = re.compile(r"card number|\bcvv\b|\bcvc\b|expiry date|card holder", re.I)
NOT_ME = re.compile(r"refer|relative|relationship|spouse|\bfather|\bmother|\bparent|guardian|emergency|manager|supervisor|recruiter|preferred|pronounce|how did you|sponsor|agency", re.I)
COUNTRY = re.compile(r"^(your |current |home )*country\b|country (of residence|where you (live|reside))", re.I)
LETTER = re.compile(r"cover.?letter|motivation|message to (the )?(hiring|employer|company)|interest (in )?working", re.I)
AUTOFILL_BOX = re.compile(r"auto-?fill|auto-?complete|easy apply|parse", re.I)
SUBMIT = re.compile(r"^(submit|send|apply)( now)?$|^(submit|send|complete|finish)( (my|your|the|this))?( job)? application$|"
                    r"^submit (and|&) .{0,20}$|^apply (now )?for this (job|position|role)$", re.I)
NEXT = re.compile(r"^(next|continue|save (and|&) (continue|next)|next step|proceed)( step| page)?\W*$", re.I)
# Opens the form only after making an account, often behind a CAPTCHA: the candidate does that part.
MAKE_ACCOUNT = re.compile(r"^(continue|proceed|go) to (the |your |my )?application$", re.I)
SUCCESS = re.compile(r"application (has been |was |is )?(successfully )?(submitted|received|sent|complete)\b|"
                     r"(thank you|thanks) for (applying|your application|submitting)|"
                     r"(we.ve|we have|successfully) (successfully )?(received|submitted) (your|the) application", re.I)
SUCCESS_URL = re.compile(r"/(success|thanks?|thank[-_]you|confirmation|submitted|application[-_]complete)\b", re.I)
WALL = re.compile(r"just a moment|verify (you are|you're) human|are you a robot|access denied|unusual traffic", re.I)
WAITING = re.compile(r"submitting|sending|uploading|processing|please wait|loading", re.I)
# Some sites, Greenhouse among them, email a code after Submit is clicked and send the form only once it is typed in.
EMAIL_CODE = re.compile(r"(verification|security|confirmation|one.?time) code (was|has been|is being|is) (sent|emailed)|"
                        r"(sent|emailed) (you )?an? (\d.(digit|character) )?(verification|security|confirmation|one.?time) code|"
                        r"enter the (\d.(digit|character) )?code (to|we|that|from)", re.I)
CODE_LABEL = re.compile(r"(verification|security|confirmation|one.?time|access|pin)[ -]?code|one-time-code|\botp\b", re.I)
CODE_BUTTON = re.compile(r"^(verify|validate|confirm)( (the )?(code|email|identity))?$", re.I)  # never the button that sends the form
REMOVE_FILE = re.compile(r"^(remove|delete|replace)( (the |this )?(resume|résumé|cv|cover letter|file|attachment|document))?$", re.I)
FILE_NAME = re.compile(r".+\.(pdf|docx?|rtf|odt|txt)$", re.I)
SENT_STATES = ("applied", "responded", "assessment", "interview", "offer", "hired", "rejected")


def saved_files(text: str, ours: list) -> list:
    """Files the form already holds that aren't this job's, such as a CV kept from an earlier application."""
    lines, out = [l.strip() for l in text.splitlines() if l.strip()], []
    for i, line in enumerate(lines):
        m = REMOVE_FILE.match(line)
        if not m or not i:
            continue
        above = []
        for l in reversed(lines[max(0, i - 3):i]):
            if REMOVE_FILE.match(l):  # the rest belongs to the file before this one
                break
            above.append(l)
        name = next((l for l in above if FILE_NAME.match(l)), above[0] if above and m.group(2) else "")
        stem = name.rstrip(" .…")  # some sites shorten a long name
        if name and len(name) < 200 and not any(len(stem) > 9 and o.startswith(stem) for o in ours) and name not in out:
            out.append(name)
    return out


def code_boxes(fields: list) -> list:
    """The boxes for an emailed code: one box, or one per character. [] if the page asks for none."""
    texts = [f for f in fields if f["kind"] == "text" and f.get("type") != "password"]
    first = next((i for i, f in enumerate(texts) if CODE_LABEL.search(f["label"] + " " + f["desc"])), None)
    if first is None:
        return []
    boxes = [texts[first]]
    for f in texts[first + 1:]:
        if f["label"] and not CODE_LABEL.search(f["label"] + " " + f["desc"]) and f.get("max") != 1:
            break
        boxes.append(f)
    return boxes


def form_url(url: str) -> str:
    """The address of the form itself, on job systems where it's known. Others are opened as they are."""
    p = urlparse(url)
    host, path = p.netloc.lower(), p.path.rstrip("/")
    ends = {"jobs.ashbyhq.com": "/application", "jobs.lever.co": "/apply", "jobs.eu.lever.co": "/apply", "apply.workable.com": "/apply"}
    if host in ends and path.count("/") >= 2 and not path.endswith(ends[host]):
        return p._replace(path=path + ends[host], query="").geturl()
    if host.endswith(".oraclecloud.com") and re.search(r"/sites/[^/]+/job/\d+$", path):
        return p._replace(path=path + "/apply/email", query="").geturl()
    if host.endswith(".recruitee.com") and re.fullmatch(r"/o/[^/]+", path):
        return p._replace(path=path + "/c/new", query="").geturl()
    if host.endswith(".teamtailor.com") and re.fullmatch(r"/jobs/[^/]+", path):
        return p._replace(path=path + "/applications/new", query="").geturl()
    if host == "jobs.smartrecruiters.com" and "oneclick-ui" not in path:
        return p._replace(query="oga=true").geturl()
    return url


# Sites that only list jobs. Their own apply step often wants an account, so look for the employer's form instead.
LISTING = re.compile(r"(^|\.)(jobicy|weworkremotely|remoteok|remotive|arbeitnow|himalayas|devopshunt)\.(com|io|app|co\.uk)$", re.I)
SUFFIX = {"inc", "ltd", "llc", "gmbh", "limited", "corp", "co", "pty", "technologies", "technology", "software"}


def is_listing(url: str) -> bool:
    return bool(LISTING.search(urlparse(url).hostname or ""))


def employer_forms(title: str, company: str) -> list:
    """[{text, url}] for jobs with exactly this title on the employer's public Greenhouse, Ashby or Lever board."""
    words = lambda t: re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).split()
    name = words(company)
    while len(name) > 1 and name[-1] in SUFFIX:
        name.pop()
    found = []
    for slug in dict.fromkeys(["".join(name), "-".join(name)] if name else []):
        for board, url in (("greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"),
                           ("ashby", f"https://api.ashbyhq.com/posting-api/job-board/{slug}"),
                           ("lever", f"https://api.lever.co/v0/postings/{slug}?mode=json")):
            try:
                data = sources._get(url).json()
            except Exception:
                continue  # no such board
            for j in data if isinstance(data, list) else data.get("jobs", []):
                if words(j.get("title") or j.get("text")) != words(title) or j.get("isListed") is False:
                    continue
                where = j.get("location") or (j.get("categories") or {}).get("location") or ""
                where = where.get("name", "") if isinstance(where, dict) else where
                link = j.get("absolute_url") or j.get("jobUrl") or j.get("hostedUrl") or ""
                if board == "greenhouse" and not (urlparse(link).hostname or "").endswith("greenhouse.io"):
                    link = f"https://job-boards.greenhouse.io/embed/job_app?for={slug}&token={j['id']}"  # the form without the employer's page around it
                if link.startswith("https://") and link not in [f["url"] for f in found]:
                    found.append({"text": f"{j.get('title') or j.get('text')} ({where or board})", "url": link})
        if found:
            break
    return found


def pick(value: str, options: list) -> str:
    """The option meaning `value`: the same text, or the only one starting with it ('No' for 'No, I don't')."""
    want = " ".join(value.lower().split())
    texts = [o["text"] for o in options]
    exact = [t for t in texts if t.lower() == want]
    if exact:
        return exact[0]
    starts = [t for t in texts if want and re.match(re.escape(want) + r"\b", t.lower())]
    return starts[0] if len(starts) == 1 else ""


def home_city(value: str, options: list, country: str) -> str:
    """The only place in a city search with this name in the candidate's own country: "Kathmandu" picks
    "Kathmandu, Bagmati Province, Nepal", while "Lalitpur" never picks the one in India."""
    here = {t for t in options if country and t.lower().startswith(value.lower() + ",") and t.lower().endswith(", " + country.lower())}
    return here.pop() if len(here) == 1 else ""


def classify(f: dict) -> str:
    """'payment', 'secret', 'personal' or '' for a scanned field."""
    text = f"{f.get('question', '')} {f['label']}"
    if f.get("payment") or PAYMENT.search(text):
        return "payment"
    if f.get("secret") or SECRET.search(text):
        return "secret"
    return "personal" if PERSONAL.search(f"{text} {f.get('desc', '')} {myanswers.asked(f)}") else ""


def one_needed(fields: list) -> None:
    """In a "tick all that apply" list, sites mark every box as required, but one tick is enough."""
    groups = {}
    for f in fields:
        if f["kind"] == "checkbox" and f.get("group"):
            groups.setdefault(f["group"], []).append(f)
    for boxes in groups.values():
        need = any(f["required"] for f in boxes) and not any(f["value"] for f in boxes)
        for i, f in enumerate(boxes if len(boxes) > 1 else []):
            f["required"] = need and i == 0
            if need and i == 0:
                f["note"] = "Tick at least one in this list."


def suggest(f: dict, kit: dict) -> tuple:
    """(value, where it came from) for an empty field, or ('', '')."""
    label, kind = myanswers.asked(f) if myanswers.english(f) else f["label"], f["kind"]
    if f["value"]:
        return "", ""
    if f["care"] or kind == "checkbox":
        return myanswers.answer(f, kit["mine"], kit["job"]) if kit.get("mine") else ("", "")
    desc = f"{label} | {f['desc']}".lower()
    if kind == "file":
        if AUTOFILL_BOX.search(desc) or re.search(r"photo|picture|image|avatar", desc):
            return "", ""
        if re.search(r"cover", desc):
            return ("cover", "your cover letter") if kit["cover"] else ("", "")
        return ("cv", "your CV") if re.search(r"resume|\bcv\b|curriculum", desc) else ("", "")
    options = f.get("options") or []
    question = match_answer(label, kit["answers"])
    if question:
        answer = kit["answers"][question]
        answer = pick(answer, options) if options else answer
        if answer:
            return answer, "answers.md"
    if kit.get("mine"):
        value, source = myanswers.answer(f, kit["mine"], kit["job"])
        if value:
            return value, source
    if kind == "textarea" or (kind == "text" and LETTER.search(label)):
        return (kit["letter"], "your cover letter") if kit["letter"] and LETTER.search(desc) else ("", "")
    if len(label) > 60 or NOT_ME.search(label) or kind == "choice":
        return "", ""
    where = [x.strip() for x in kit["values"].get("location", "").split(",") if x.strip()]
    if COUNTRY.search(label):
        value = where[-1] if where else ""
    else:
        key = next((k for k, rx in FIELD_RULES if re.search(rx, desc)), "")
        value = kit["values"].get(key, "")
        if key == "location" and where and (kind == "combobox" or re.search(r"\bcity\b", label, re.I)):
            value = where[0]
    if value and options:
        value = pick(value, options)
    return (value, "your CV and profile") if value else ("", "")


class Stop(Exception):
    """A plain-language reason to stop, shown to the candidate."""


class Application:
    """One application form open in the browser. All public methods except `do` and `snapshot` run on the worker."""

    def __init__(self, cfg, job: dict, kit: dict, on_sent, launch=None, on_closed=None):
        self.cfg, self.job, self.kit, self.on_sent, self.on_closed = cfg, job, kit, on_sent, on_closed
        self.launch = launch or _context
        self.code = secrets.token_hex(8)
        self.queue = queue.Queue()
        self.lock = threading.Lock()
        self.view = {"state": "opening", "message": "Opening the form in a browser window…", "fields": [], "buttons": {},
                     "notices": [], "choices": [], "page": 1, "url": job["url"]}
        self.fields, self.frames, self.earlier, self.attached, self.notes, self.searches = [], {}, [], {}, {}, {}
        self.sources, self.lists, self.boxes, self.sent_state = {}, {}, [], None
        self.account = False
        self.placed = {}  # file box -> (its label, file name)
        self.review, self.shot, self.clicked = None, b"", False
        self.next = self.submit = None
        self.text, self.alerts, self.notices = "", [], []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    # -- called from the web server --
    def snapshot(self) -> dict:
        with self.lock:
            return {**self.view, "code": self.code, "no_answers": not any(myanswers.load(self.cfg["_root"]).values()), "job": self.job, "details": self.kit["details"],
                    "files": {k: self.kit[k].name for k in ("cv", "cover") if self.kit[k]}}

    def do(self, action: str, **args):
        with self.lock:
            if self.view["state"] in ("opening", "busy", "sending") and action != "close":
                raise ValueError("Still working on the last step. Try again in a moment.")
            if self.view["state"] == "closed" or (self.view["state"] == "sent" and action != "close"):
                raise ValueError("This application is finished. Start it again from the job if you need to.")
            if self.clicked and action not in ("read", "close") and not (action == "code" and self.boxes):  # Submit is never clicked twice on a guess
                raise ValueError("Submit was already clicked. Check the result first.")
            if self.view["state"] != "sent":
                self.view.update(state="sending" if action == "send" else "busy", message=BUSY[action])
        self.queue.put((action, args))

    @property
    def open(self) -> bool:
        return self.thread.is_alive()

    # -- worker --
    def _set(self, state, message="", **more):
        with self.lock:
            self.view.update(state=state, message=message, **more)

    def _run(self):
        try:
            posting = ask_job_system(self.job["url"], self.job.get("board", ""))
            if posting and posting.live == "closed":  # the link would open a list of other jobs
                if self.on_closed:
                    self.on_closed(posting.reason)
                raise Stop(f"This job has closed ({posting.reason}), so there's no form to fill. Nothing was sent. It's now in the Closed tab.")
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                try:
                    self.ctx = self.launch(p, self.cfg)
                except Exception as ex:
                    raise Stop("Couldn't open the browser. Close any window that `hunter apply` or Self apply left open, then try again. "
                               f"({str(ex).splitlines()[0][:150]})")
                try:
                    self._open()
                    self._loop()
                finally:
                    try:
                        self.ctx.close()
                    except Exception:
                        pass
        except Stop as ex:
            self._set("closed", str(ex))
        except Exception as ex:
            sent = self.view["state"] == "sent"
            if not sent:
                self._set("closed", "Self apply stopped: " + str(ex).splitlines()[0][:200] + (
                    ". Send was already clicked: check your email before applying again." if self.clicked else ". Nothing was sent."))

    def _loop(self):
        while True:
            try:
                action, args = self.queue.get(timeout=1)
            except queue.Empty:
                try:  # keeps the browser's events moving, and notices a closed window
                    self.page.wait_for_timeout(50)
                    if self.view["state"] == "unclear" and EMAIL_CODE.search(self.text):  # the candidate is typing the code
                        self._sent(self.before)
                except Exception:
                    if not self.ctx.pages:
                        if self.view["state"] != "sent":
                            self._set("closed", "The browser window was closed. " + (
                                "Send was already clicked: check your email before applying again." if self.clicked else "Nothing was sent."))
                        return
                continue
            if action == "close":
                if self.view["state"] != "sent":
                    self._set("closed", "Send was already clicked: check your email before applying again." if self.clicked
                              else "Closed. Nothing was sent.")
                return
            try:
                getattr(self, "_do_" + action)(**args)
            except Stop as ex:
                self._set("unclear" if self.clicked else "ready" if self.fields else "needs_form", str(ex))
            except Exception as ex:
                if not self.ctx.pages:
                    continue  # the idle branch reports the closed window
                self._set("unclear" if self.clicked else "ready" if self.fields else "needs_form", "That step didn't work: " + str(ex).splitlines()[0][:200])

    @property
    def page(self):
        pages = self.ctx.pages
        if not pages:
            raise Stop("The browser window was closed.")
        return pages[-1]

    def _open(self):
        """Start at the employer's own form when the job came from a listing site and exactly one form matches."""
        url, forms = self.job["url"], []
        if is_listing(url):
            self._set("opening", "Looking for the employer's own form…")
            forms = employer_forms(self.job["title"], self.job["company"])
        if len(forms) > 1:
            return self._set("needs_form", f"{self.job['company']} has {len(forms)} jobs with this title. Choose the right one.", choices=forms)
        if is_listing(url) and not forms:  # these sites often stop automated browsers with a bot check, so the candidate looks there
            return self._set("needs_form", self._listing_help(url))
        self._go(forms[0]["url"] if forms else url)

    def _do_open(self, url=""):
        url = url.strip()
        if not re.match(r"https?://[^/\s]+\.[^/\s]+", url):
            raise Stop("That isn't a web address. Copy the whole address of the form, starting with https://.")
        if hand_only(url):
            raise Stop(f"{accounts.by_hand(url)} Apply there in your normal browser, using Copy details.")
        self._go(url)

    def _go(self, url):
        self.earlier, self.fields, self.review = [], [], None
        page = self.ctx.pages[-1] if self.ctx.pages else self.ctx.new_page()
        self._set("busy", "Opening the form in the browser window…", choices=[])
        try:
            page.goto(form_url(url), wait_until="domcontentloaded", timeout=45000)
            self._settle()
        except Stop:
            raise
        except Exception as ex:
            return self._set("needs_form", f"The page didn't open ({str(ex).splitlines()[0][:120]}). Open the form in the browser window, then click Read the form.")
        self._guard_site()
        self._scan()
        kinds = [f["kind"] for f in self.fields]
        email = any("email" in f["desc"] + f["label"].lower() for f in self.fields)
        if "file" in kinds or (email and (len(kinds) >= 3 or form_url(url) != url)):  # Oracle's form starts with the email alone
            return self._propose()
        self.fields = []
        self._set("needs_form", self._wall() or (self._listing_help(self.page.url) if is_listing(self.page.url) else "") or "Open the application form in the browser window: click Apply there, and sign in if the site asks. "
                  "Then click Read the form.", fields=[], buttons={}, url=self.page.url)

    def _is_application(self) -> bool:
        """False for a page with nothing to send and nowhere to put a CV, an email or a written answer, such as a job search."""
        return bool(self.submit or self.next or self.boxes or any(f["kind"] in ("file", "textarea") or f.get("type") in ("email", "password") or
                                                    "email" in (f["desc"] + f["label"]).lower() for f in self.fields))

    def _listing_help(self, url: str) -> str:
        return (f"{(urlparse(url).hostname or '').removeprefix('www.')} only lists this job, and Self apply couldn't find the employer's own form. Open the posting in your "
                "normal browser and click Apply until you reach the employer's site. Then copy that page's address and paste it below.")

    def _signin(self) -> bool:
        """A sign-in or sign-up page: it asks for a password but not for a CV or a written answer."""
        return any(f.get("type") == "password" for f in self.fields) and not any(f["kind"] in ("file", "textarea") for f in self.fields)

    def _settle(self, longest=8.0):
        """Wait until the number of form controls stops changing."""
        last, same, end = None, 0, time.time() + longest
        while time.time() < end:
            self.page.wait_for_timeout(400)
            n = 0
            for fr in self.page.frames:
                try:
                    n += fr.locator("input, textarea, select, button").count()
                except Exception:
                    pass
            same = same + 1 if n == last else 0
            last = n
            if same >= 3 and n:
                return

    def _guard_site(self):
        if hand_only(self.page.url):
            raise Stop(f"{accounts.by_hand(self.page.url)} Apply there in your normal browser, using Copy details.")

    def _wall(self) -> str:
        """A message if the site is asking for proof of a human, else ''."""
        try:
            frames = [f.url for f in self.page.frames]
            if any("captcha-delivery" in u for u in frames) or WALL.search(self.page.title() or ""):
                return ("This site is checking that you're human. Try it once in the browser window, then click Read the form. If it doesn't let you through, "
                        "the site doesn't accept this window: open the posting in your normal browser and apply there with Copy details.")
        except Exception:
            pass
        return ""

    def _scan(self):
        self.frames, fields, buttons, notices, alerts, texts = {}, [], [], [], [], []
        for n, fr in enumerate(self.page.frames):
            if SKIP_FRAMES.search(fr.url or ""):
                continue
            try:
                got = fr.evaluate(SCAN_JS, n)
            except Exception:
                continue
            for f in got["fields"]:
                self.frames[f["id"]] = fr
                for o in f.get("options") or []:
                    if o["id"]:
                        self.frames[o["id"]] = fr
                f["care"] = classify(f)
                if f["care"] in ("secret", "payment"):
                    f["value"] = ""
                if f["kind"] == "file" and f["id"] in self.attached and not f["value"]:
                    f["value"] = self.attached[f["id"]]  # some sites empty the box once they have the file
                if f["kind"] == "combobox":
                    f["options"] = self.lists.get(f["id"], [])
                if f["value"] and self.notes.get(f["id"], "").startswith("Searched for"):
                    self.notes.pop(f["id"])  # chosen since
                f["note"], f["source"] = self.notes.get(f["id"], ""), self.sources.get(f["id"], "")
            for b in got["buttons"]:
                self.frames[b["id"]] = fr
            fields += got["fields"]
            buttons += got["buttons"]
            notices += got["links"]
            alerts += got["alerts"]
            texts.append(got["text"])
        one_needed(fields)
        self.boxes = code_boxes(fields)
        for f in self.boxes:
            f["care"], f["value"] = "secret", ""  # a code is never shown, kept or written to submitted.md
        self.fields, self.text, self.alerts = fields, "\n".join(texts), alerts
        labels = {f["label"].lower() for f in fields}
        submit = [b for b in buttons if SUBMIT.search(b["text"])]
        nxt = [b for b in buttons if NEXT.search(b["text"]) and b["text"].lower() not in labels]
        named = [b for b in submit if "application" in b["text"].lower()]  # not a newsletter's Submit in the page footer
        self.submit = (named or submit or [None])[-1]
        self.next = nxt[-1] if nxt and not submit else None
        self.account = any(MAKE_ACCOUNT.search(b["text"]) for b in buttons) and not any(f["kind"] in ("file", "textarea") for f in fields)
        if self.account:  # an Apply button on the job page behind the box doesn't send anything
            self.submit = self.next = None
        self.buttons = buttons
        self.notices = notices[:12]

    def _captcha(self) -> bool:
        """True if a CAPTCHA the candidate has to act on is showing (the small reCAPTCHA badge doesn't count)."""
        for fr in self.page.frames:
            if CAPTCHA.search(fr.url or ""):
                try:
                    box = fr.frame_element().bounding_box()
                    badge = fr.frame_element().evaluate("e => !!e.closest('.grecaptcha-badge')")
                    if box and box["width"] > 150 and box["height"] > 60 and not badge and box["y"] >= 0:
                        return True
                except Exception:
                    continue
        return False

    def _show(self, state="ready", message=""):
        """Publish the form. With state=None the step is still running, so the state and message stay as they are."""
        with self.lock:
            if state:
                self.view.update(state=state, message=message)
            self.view.update(url=self.page.url, fields=[
                {k: f.get(k) for k in ("id", "label", "question", "kind", "type", "required", "value", "care", "note", "source", "max", "links", "error", "help")}
                | {"english": myanswers.english(f), "options": [o["text"] for o in f.get("options") or []], "keep": myanswers.rememberable(f)} for f in self.fields],
                buttons={"next": self.next["text"] if self.next else "", "submit": self.submit["text"] if self.submit else ""},
                notices=self.notices, want_code=len(self.boxes), old_files=self._old_files(), taken=self._taken(), captcha=self._captcha(), page=len(self.earlier) + 1, review=None)

    def _taken(self) -> list:
        """[(label, file)] for files the site has taken: Greenhouse removes the upload box and shows the file's name instead."""
        boxes = {f["id"] for f in self.fields}
        return [(label, name) for fid, (label, name) in self.placed.items() if fid not in boxes and name in self.text]

    def _old_files(self) -> list:
        return saved_files(self.text, [self.kit[k].name for k in ("cv", "cover") if self.kit[k]])

    def _propose(self):
        """Fill what the CV, answers and letter already answer, then show the whole form."""
        self._guard_site()
        if self._signin():
            self.fields = []
            return self._show("needs_form", "This is a sign-in page, not the application form, so nothing was typed. " + (
                self._listing_help(self.page.url) if is_listing(self.page.url) else
                "If the employer needs an account, sign in yourself in the browser window, open the form, then click Read the form."))
        if self.account:
            self.fields = []
            return self._show("needs_form", "This site wants you to create an account before it shows the application form, so nothing was typed. Do that yourself in the "
                              "browser window, including any CAPTCHA. If it asks for a password, save it in your password manager. When the form opens, click Read the form.")
        combos = [f for f in self.fields if f["kind"] == "combobox" and not f["value"] and f["care"] not in ("secret", "payment")]
        self.kit.update(mine=myanswers.load(self.cfg["_root"]), job=self.job)  # read again, in case it was just edited
        for f in combos[:40]:
            if f["id"] not in self.lists:
                self._read_list(f)
        used = set()
        for f in list(self.fields):
            value, source = suggest(f, self.kit)
            if f["kind"] == "file" and value in used:  # the CV goes in one place
                continue
            if value:
                self._put(f, value)
                self.sources[f["id"]] = source
                used.add(value if f["kind"] == "file" else "")
        self._scan()
        blanks = sum(1 for f in self.fields if f["required"] and not f["value"] and f["care"] != "secret")
        self._show(message=f"{blanks} required question{'s' if blanks != 1 else ''} still need{'s' if blanks == 1 else ''} your answer." if blanks
                   else "Everything required is filled in. Check each answer.")

    def _loc(self, fid):
        return self.frames[fid].locator(f'[data-jh="{fid}"]').first

    def _options(self, f):
        try:
            return self.frames[f["id"]].evaluate(OPTIONS_JS)
        except Exception:
            return []

    def _read_list(self, f):
        """Open a dropdown once to learn its choices, then close it."""
        try:
            loc = self._loc(f["id"])
            loc.click(timeout=3000)
            self.page.wait_for_timeout(250)
            found = self._options(f)
            loc.press("Escape", timeout=1000)
            if 0 < len(found) <= 300:  # a list of countries fits
                self.lists[f["id"]] = [{"id": "", "text": o["text"]} for o in found if o["text"]]
            f["options"] = self.lists.get(f["id"], [])
        except Exception:
            pass

    def _put_combo(self, f, value) -> str:
        loc, frame = self._loc(f["id"]), self.frames[f["id"]]
        loc.click(timeout=5000)
        self.page.wait_for_timeout(250)
        found = self._options(f)
        same = lambda options: next((o["text"] for o in options if o["text"].lower() == value.lower()), "")
        choice = same(found)  # never a near match: "Lalitpur" must not become "Lalitpur, Uttar Pradesh, India"
        city, _, country = (self.kit["values"].get("location") or "").partition(", ")
        typed = ""
        if not choice and loc.evaluate("e => e.tagName") == "INPUT":
            typed = self.searches.get(f["id"], "") if any(o["text"] == value for o in self.lists.get(f["id"], [])) else ""
            typed = typed or value
            loc.fill("")
            loc.press_sequentially(typed, delay=30)
            for n in range(34):  # lists that search a server take a moment, or longer while they say "Loading"
                self.page.wait_for_timeout(350)
                found = self._options(f)
                choice = same(found)
                if choice:
                    break
                if found and value == city:
                    choice = home_city(city, [o["text"] for o in found], country.rpartition(", ")[2])
                    if choice:
                        break
                if n >= 9 and (found or not frame.evaluate(LOADING_JS)):
                    break
        if choice:
            target = next(o for o in found if o["text"] == choice)
            frame.locator(f'[data-jh="{target["id"]}"]').first.click(timeout=5000)
            self.page.wait_for_timeout(200)
            return ""
        if typed and found:  # near matches, such as two cities with one name: the candidate chooses
            self.lists[f["id"]] = [{"id": "", "text": o["text"]} for o in found[:80] if o["text"]]
            self.searches[f["id"]] = typed
        loc.press("Escape", timeout=1000)
        if typed and found:
            loc.fill("")
            return f"Searched for “{typed}”. Choose the right one from the list."
        if not found and typed:  # a plain text box that only looks like a dropdown
            loc.fill(value)
            return "The site showed no list for this one: check it in the browser window."
        return "Not one of the choices. Pick one from the list."

    def _put(self, f, value: str):
        """Put one answer in the form. Problems become a note beside the question."""
        fid, kind, note = f["id"], f["kind"], ""
        self.sources.pop(fid, None)
        try:
            if f["care"] in ("secret", "payment"):
                note = "Type this one yourself in the browser window."
            elif kind == "file":
                path = self.kit.get(value) if value in ("cv", "cover") else None
                if path:
                    self._loc(fid).set_input_files(str(path))
                    self.attached[fid] = path.name
                    self.placed[fid] = (f["label"] or "File", path.name)
                    self.page.wait_for_timeout(1200)
                elif not value:
                    self._loc(fid).set_input_files([])
                    self.attached.pop(fid, None)
            elif kind == "checkbox":
                want, loc = value == "yes", self._loc(fid)
                if (loc.evaluate("e => e.tagName === 'INPUT' ? e.checked : e.getAttribute('aria-checked') === 'true'")) != want:
                    try:
                        loc.click(timeout=2500)
                    except Exception:
                        loc.evaluate("e => e.click()")  # the real box is often hidden under a styled one
            elif kind == "choice":
                option = next((o for o in f["options"] if o["text"] == value), None)
                if option:
                    try:
                        self._loc(option["id"]).click(timeout=2500)
                    except Exception:
                        self._loc(option["id"]).evaluate("e => e.click()")
                elif value:
                    note = "Not one of the choices."
            elif kind == "select":
                if value:
                    self._loc(fid).select_option(label=next((o["text"] for o in f["options"] if o["text"] == value), value), timeout=3000)
                else:
                    self._loc(fid).select_option(index=0, timeout=3000)
            elif kind == "combobox":
                note = self._put_combo(f, value) if value else ""
            else:
                self._loc(fid).fill(value, timeout=5000)
                self._loc(fid).evaluate("e => e.blur()")
        except Exception as ex:
            note = "Couldn't fill this one: do it in the browser window. (" + str(ex).splitlines()[0][:80] + ")"
        self.notes[fid] = note

    def _put_all(self, values: dict, remember=None):
        known = {f["id"]: f for f in self.fields}
        for fid, value in (values or {}).items():
            if fid in known and isinstance(value, str) and value != known[fid]["value"]:
                self._put(known[fid], value.strip())
        if values:
            self.page.wait_for_timeout(300)
        self._scan()
        if remember:
            myanswers.remember(self.cfg["_root"], self.job["company"], [f for f in self.fields if f["id"] in remember])

    # -- commands --
    def _do_read(self):
        self._guard_site()
        if self.clicked:
            return self._outcome(self.before)
        self._settle(4)
        self._scan()
        if not self.fields and not self.submit:
            return self._show("needs_form", self._wall() or "No form found on this page yet. Open it in the browser window, then click Read the form.")
        if not self.earlier and not self._is_application():
            self.fields = []
            return self._show("needs_form", "This page isn't an application form. It looks like a job search or a list of jobs, so the job may have closed. "
                              "If you can still find it there, open it, click Apply, then click Read the form. If not, click Cancel application.")
        self._propose()

    def _do_fill(self, values=None, remember=None):
        self._put_all(values, remember)
        self._show(message="Answers are in the form.")

    def _answers(self) -> list:
        page = len(self.earlier) + 1
        rows = [{"page": page, "label": label, "value": name, "kind": "file", "required": False, "personal": False, "missing": False} for label, name in self._taken()]
        for f in self.fields:
            if f["care"] in ("secret", "payment"):
                value = "(not read: check it in the browser window)"
            elif f["kind"] == "checkbox":
                value = "Ticked" if f["value"] else "Not ticked"
            else:
                value = f["value"]
            label = f"{f['question']}: {f['label']}" if f.get("question") else f["label"]
            if myanswers.english(f) and myanswers.asked(f) not in label:
                label = f"{myanswers.asked(f)} ({label})"
            rows.append({"page": page, "label": label, "value": value, "kind": f["kind"],
                         "required": f["required"], "personal": f["care"] == "personal", "missing": f["required"] and not f["value"] and f["care"] != "secret"})
        return rows

    def _do_next(self, values=None, remember=None):
        self._put_all(values, remember)
        self._guard_site()
        if not self.next:
            raise Stop("There's no Next button on this page.")
        answers, before = self._answers(), (self.page.url, [f["label"] for f in self.fields])
        self._loc(self.next["id"]).click(timeout=8000)
        for _ in range(16):
            self.page.wait_for_timeout(500)
            self._scan()
            if (self.page.url, [f["label"] for f in self.fields]) != before and (self.fields or self.submit):
                self._settle(4)
                self._scan()
                self.earlier.append(answers)
                return self._propose()
        self._show(message="The site stayed on this page. " + self._complaints())

    def _complaints(self) -> str:
        bad = [f["label"][:80] for f in self.fields if f["invalid"]]
        found = list(dict.fromkeys(self.alerts + [f"Needs an answer: {b}" for b in bad]))[:6]
        return "It says: " + "; ".join(found) if found else "Look at the browser window to see why."

    def _do_review(self, values=None, remember=None):
        self._put_all(values, remember)
        self._guard_site()
        if any(f["care"] == "payment" for f in self.fields):
            raise Stop("This form asks for a payment. Real employers don't charge you to apply, so Self apply won't send it.")
        if not self.submit:
            self._show(None)
            raise Stop("There's no Submit button on this page yet." + (" Go to the next page first." if self.next else " Check the browser window."))
        self._show(None)
        try:
            self.shot = self.page.screenshot(full_page=True, type="jpeg", quality=60, timeout=15000)
        except Exception:
            self.shot = b""
        rows = [r for page in self.earlier for r in page] + self._answers()
        self.review = {"code": secrets.token_hex(8), "rows": rows, "state": self._frozen()}
        self._set("review", "", review={"code": self.review["code"], "rows": rows, "button": self.submit["text"],
                                        "site": urlparse(self.page.url).netloc, "shot": bool(self.shot)})

    def _frozen(self):
        return (self.page.url, self.submit and self.submit["text"], [(f["label"], f["value"]) for f in self.fields] + self._taken())

    def _do_edit(self):
        self.review = None
        self._scan()
        self._show()

    def _do_send(self, review=""):
        """The only place that clicks Submit: once, for the exact answers the candidate just reviewed."""
        checked, self.review = self.review, None  # a review can be used once
        if not checked or not secrets.compare_digest(str(review), checked["code"]):
            self._show(None)
            raise Stop("Review the answers again before sending.")
        self._guard_site()
        self._scan()
        if self._frozen() != checked["state"] or any(f["care"] == "payment" for f in self.fields):
            self._show(None)
            raise Stop("Something on the form changed after your review, so nothing was sent. Check the answers and review again.")
        button = self._loc(self.submit["id"])
        try:
            button.click(trial=True, timeout=8000)
        except Exception:
            self._show(None)
            raise Stop("The Submit button can't be clicked, so nothing was sent. A cookie box may be covering it, or the site wants "
                       "something first: look at the browser window, then review again.")
        self.before, self.rows = (self.page.url, bool(SUCCESS.search(self.text)), set(self.alerts), self._captcha()), checked["rows"]
        self.clicked, self.sent_state = True, self._answered()
        button.click(timeout=15000, no_wait_after=True)
        self._outcome(self.before, 25)

    def _answered(self) -> list:
        return [(f["label"], f["value"]) for f in self.fields if f["care"] != "secret"] + self._taken()

    def _do_code(self, text=""):
        """Type the emailed code the candidate pasted. If Submit was already clicked, that click is finished with the code."""
        code = re.sub(r"[\s-]", "", str(text))
        self._guard_site()
        self._scan()
        boxes, state = self.boxes, "unclear" if self.clicked else "ready"
        if not boxes:
            raise Stop("The page isn't asking for a code now. Look at the browser window.")
        if not re.fullmatch(r"[A-Za-z0-9]{4,10}", code) or (len(boxes) > 1 and len(boxes) != len(code)):
            raise Stop(f"That doesn't look like the code. {'This site wants ' + str(len(boxes)) + ' characters. ' if len(boxes) > 1 else ''}Copy only the code from the newest email.")
        if self.clicked and (not self.submit or self._answered() != self.sent_state):
            raise Stop("Something on the form changed since you sent it, so the code wasn't typed. Check the browser window, and finish there yourself.")
        for box, part in zip(boxes, code if len(boxes) > 1 else [code]):
            self._loc(box["id"]).fill(part, timeout=8000)
        if self.clicked:
            self._loc(self.submit["id"]).click(timeout=15000, no_wait_after=True)
            return self._outcome(self.before, 20, code=True)
        pressed = False
        for n in range(20):  # some sites go on by themselves after the last character
            self.page.wait_for_timeout(500)
            self._scan()
            if not self.boxes and (self.fields or self.submit):
                self._settle(4)
                self._scan()
                return self._propose()
            button = next((b for b in self.buttons if CODE_BUTTON.match(b["text"]) and not b["disabled"]), self.next)
            if n >= 4 and button and not pressed:
                pressed = True
                self._loc(button["id"]).click(timeout=8000, no_wait_after=True)
        self._show(state, "The site didn't go on after the code. " + self._complaints() + " Use the code from the newest email, or finish this step in the browser window.")

    def _sent(self, before) -> bool:
        """True once the page confirms the application; the tracker and submitted.md are updated then. Never clicks."""
        self._scan()
        new_text = SUCCESS.search(self.text) and not before[1]
        if not (new_text or (self.page.url != before[0] and SUCCESS_URL.search(urlparse(self.page.url).path))):
            return False
        problem = self.on_sent(self.rows)
        self.clicked = False
        self._set("sent", "Application sent. The site confirmed it." + (f" {problem}" if problem else ""))
        return True

    def _outcome(self, before, seconds=4, code=False):
        """Read what happened after Submit. Never clicks."""
        end = time.time() + seconds
        while True:
            try:
                self.page.wait_for_timeout(700)
                if self._sent(before):
                    return
                if EMAIL_CODE.search(self.text) and code and time.time() < end:
                    continue  # the code was just typed: give the site time to check it
                if EMAIL_CODE.search(self.text):
                    if self.boxes:
                        return self._set("unclear", ("The site didn't accept that code, so it isn't sent. " + self._complaints() if code else
                                                     "Not sent yet. The site emailed you a code.") + " Paste the newest one below.", want_code=len(self.boxes))
                    return self._set("unclear", f"Not sent yet. The site emailed you a code. In the browser window, type the newest code and click "
                                     f"“{self.submit['text'] if self.submit else 'Submit'}” there yourself. This window updates when the site confirms it.")
                if self._captcha() and not before[3]:
                    return self._set("unclear", "The site is asking you to prove you're human. Solve it in the browser window; the site then "
                                     "finishes sending. After that, click Check result.")
                # Only a new complaint means "refused": a notice that was there before says nothing about this click.
                refused = [a for a in self.alerts if a not in before[2] and not WAITING.search(a)] or any(f["invalid"] for f in self.fields)
                if self.submit and self.page.url == before[0] and refused and time.time() > end - seconds + 4:
                    self.clicked = False
                    return self._show(message="The site did not accept the form, so it isn't sent. " + self._complaints())
            except Stop:
                raise
            except Exception:
                pass  # the page is changing
            if time.time() > end:
                return self._set("unclear", "Submit was clicked, but the site showed no clear confirmation. It won't be clicked again. Look at the "
                                 "browser window and your email, then click Check result, or mark the job as applied if it went through.")


BUSY = {"open": "Opening the form…", "read": "Reading the form…", "fill": "Putting your answers in the form…", "next": "Going to the next page…", "edit": "Reading the form…",
        "review": "Preparing the final check…", "send": "Sending. Don't close the browser window…", "code": "Entering the code…", "close": "Closing…"}


def record(folder: Path, job: dict, rows: list) -> Path:
    """Keep what was sent in the job's folder. Personal answers are left out."""
    path = folder / "submitted.md"
    lines = [f"# {job['company']}: {job['title']}", f"Sent with Self apply on {datetime.now():%Y-%m-%d %H:%M}. The site confirmed it.", job["url"], ""]
    for r in rows:
        lines += [f"## {r['label'] or 'Unlabelled question'}", "(personal answer, not saved)" if r["personal"] and r["value"] else r["value"] or "(left empty)", ""]
    old = path.read_text(encoding="utf-8") + "\n---\n\n" if path.exists() else ""
    path.write_text(old + "\n".join(lines), encoding="utf-8")
    return path


def prepare(cfg, folder: Path, cv: Path, cover: Path) -> dict:
    """What a form can be filled with: contact details, this job's drafted answers, its letter and files."""
    root = cfg["_root"]
    values = _profile_values(profilekit.basics(cfg))
    letter = letter_text(folder, root / "cv.yaml") if cover else ""  # only a letter that was built, so reviewed
    names = [("full_name", "Full name"), ("email", "Email"), ("phone", "Phone"), ("location", "Location"), ("linkedin", "LinkedIn"), ("github", "GitHub"),
             ("current_company", "Current company"), ("current_title", "Current job title"), ("years_experience", "Years of experience"),
             ("notice_period", "Notice period")]
    return {"values": values, "answers": parse_answers(folder / "answers.md"), "letter": letter, "cv": cv, "cover": cover,
           "details": [[label, values[k]] for k, label in names if values.get(k)] + ([["Cover letter", letter]] if letter else [])
           + [["CV file", str(cv)]] + ([["Cover letter file", str(cover)]] if cover else [])}


class SelfApply:
    """The dashboard's door to Self apply: at most one application open at a time."""

    def __init__(self, cfg, launch=None):
        self.cfg, self.launch, self.current = cfg, launch, None

    def start(self, tracker, row, folder: Path, cv: Path, cover: Path) -> dict:
        now = self.current
        if now and now.open and now.view["state"] not in ("closed", "sent"):
            if now.job["id"] == row["id"]:
                return now.snapshot()
            raise ValueError(f"Finish or close the application to {now.job['company']} first.")
        if now and now.open:
            now.queue.put(("close", {}))
            now.thread.join(10)
        if row["status"] in SENT_STATES:
            raise ValueError(f"You already applied to this job (status: {row['status']}).")
        if not re.match(r"https?://", row["url"] or ""):
            raise ValueError("This job was pasted in without a link, so there's no form to open.")
        if hand_only(row["url"]):
            raise ValueError(f"{accounts.by_hand(row['url'])} Use Apply by hand instead.")
        limit = (self.cfg.get("apply") or {}).get("daily_limit", 50)
        if limit and tracker.applied_today() >= limit:
            raise ValueError(f"You reached today's limit of {limit} applications (apply.daily_limit in config.yaml).")
        if not cv:
            raise ValueError("No CV found. Build one with Quick-tailor CV, or set profile.resume in config.yaml.")
        kit = prepare(self.cfg, folder, cv, cover)
        job = {"id": row["id"], "title": row["title"], "company": row["company"], "url": row["url"], "rating": row["rating"],
               "board": row["company"] if row["source"] == "greenhouse" else ""}
        db = next(r[2] for r in tracker.db.execute("PRAGMA database_list") if r[1] == "main")

        def on_sent(rows) -> str:
            from .tracker import Tracker
            try:
                own = Tracker(Path(db))  # SQLite connections stay on their own thread
                own.set_status(job["id"], "applied", "Sent with Self apply; the site confirmed it")
                own.db.close()
                record(folder, job, rows)
            except Exception as ex:
                return f"The tracker wasn't updated ({ex}): set the status to applied yourself."
            return ""

        def on_closed(reason):
            from .tracker import Tracker
            own = Tracker(Path(db))
            own.set_live(job["id"], "closed", reason)
            own.db.close()

        self.current = Application(self.cfg, job, kit, on_sent, self.launch, on_closed)
        return self.current.snapshot()

    def get(self, code: str) -> Application:
        if not self.current or self.current.code != code:
            raise ValueError("That application is no longer open.")
        return self.current
