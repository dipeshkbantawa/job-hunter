"""Read-only Gmail check: employers' replies, job alert emails, and codes or links that sites send.

The candidate signs in with Google in their own browser, on the dashboard's Mail tab. The only permission asked for is
gmail.readonly, so Google itself refuses to send, change or delete anything. Google's keys are kept in data/gmail.json,
encrypted for this Windows account. Only mail that matches a job search is opened. The tracker keeps its sender, subject
and one sentence, never the whole email, and never a code. Nothing here opens a link from an email or changes a job's
status: the candidate does both.
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parseaddr
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urlparse

import requests

from . import assessments, files, matcher
from .sources import Job
from .tracker import ACTIVE, STATUSES, Tracker

FILE = Path("data") / "gmail.json"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTH, TOKEN, REVOKE = ("https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
                       "https://oauth2.googleapis.com/revoke")
API = "https://gmail.googleapis.com/gmail/v1/users/me/"
FIRST_DAYS, ALERT_DAYS, KEEP_DAYS, OLD_DAYS, MAX_MESSAGES = 90, 14, 180, 14, 300

SCHEMA = """CREATE TABLE IF NOT EXISTS mail (
    id TEXT PRIMARY KEY, date TEXT, sender TEXT, subject TEXT, kind TEXT, company TEXT, jobs TEXT DEFAULT '',
    why TEXT DEFAULT '', warn TEXT DEFAULT '', suggest TEXT DEFAULT '', handled INTEGER DEFAULT 0)"""

# Systems employers send application mail through. An email from one of them is about a job application.
ATS = ("greenhouse.io", "greenhouse-mail.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "workday.com", "myworkday.com",
       "icims.com", "teamtailor.com", "teamtailor-mail.com", "workable.com", "workablemail.com", "bamboohr.com", "jobvite.com",
       "successfactors.com", "successfactors.eu", "oraclecloud.com", "cloud.oracle.com", "taleo.net", "recruitee.com",
       "personio.com", "personio.de", "breezy.hr", "applytojob.com", "pinpointhq.com", "eightfold.ai", "avature.net",
       "phenompeople.com", "sapia.ai", "hirevue.com", "hackerrank.com", "codility.com", "testgorilla.com", "adp.com", "paycom.com")
FREE_MAIL = ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "proton.me", "protonmail.com", "icloud.com", "aol.com")

# Job sites whose alert emails are read: name, their domains, the job number in a link, and its plain address.
ALERTS = (
    ("LinkedIn", ("linkedin.com",), r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*-)?(\d{6,})", "https://www.linkedin.com/jobs/view/{}/"),
    ("Indeed", ("indeed.com",), r"[?&]jk=([0-9a-f]{12,20})", "https://www.indeed.com/viewjob?jk={}"),
    ("Seek", ("seek.com.au", "seek.com"), r"seek\.com(?:\.au)?/job/(\d{5,})", "https://www.seek.com.au/job/{}"),
    ("Seek NZ", ("seek.co.nz",), r"seek\.co\.nz/job/(\d{5,})", "https://www.seek.co.nz/job/{}"),
    ("JobStreet", ("jobstreet.com", "jobstreet.com.sg", "jobstreet.com.my"), r"jobstreet\.com(?:\.sg)?/job/(\d{5,})", "https://sg.jobstreet.com/job/{}"),
    ("Glassdoor", ("glassdoor.com",), r"[?&](?:jl|jobListingId)=(\d{6,})", "https://www.glassdoor.com/job-listing/?jl={}"),
    ("Naukrigulf", ("naukrigulf.com",), "", ""), ("Bayt", ("bayt.com",), "", ""), ("GulfTalent", ("gulftalent.com",), "", ""),
    ("Jobsdb", ("jobsdb.com",), "", ""), ("Merojob", ("merojob.com",), "", ""), ("Kumarijob", ("kumarijob.com",), "", ""),
)
COUNTRY = {"Seek": "Australia", "Seek NZ": "New Zealand", "Merojob": "Nepal", "Kumarijob": "Nepal"}
LINKEDIN_FROM = ("jobalerts-noreply@linkedin.com", "jobs-noreply@linkedin.com", "jobs-listings@linkedin.com")
NOT_A_TITLE = re.compile(r"(?:view|see|apply|save|unsubscribe|manage|edit|actively|privacy)\b.*|settings|help(?: cent(?:er|re))?|open|new|easy apply"
                         r"|easily apply|promoted|\d+\+? .*\bjobs?\b.*|.*\bjob alert\b.*|https?:.*", re.I)
NOT_A_COMPANY = re.compile(r"\d+\s*(?:hour|day|minute|week|applicant|connection)|actively |easy apply|easily apply|promoted|view job"
                           r"|this company|just posted|[$£€₹]|\d,\d{3}|https?:|^new$", re.I)
APPLIED = re.compile(r"applied on |reviewing applications|job no longer advertised", re.I)  # Seek lists jobs already applied to as well

HIRING = re.compile(r"\b(?:your (?:job )?application|job application|you(?:'ve| have)? applied|for applying|applying (?:for|to)|applicants?|interview"
                    r"|recruit\w*|candidates?|hiring|careers?|talent acquisition|vacanc(?:y|ies)|shortlist\w*|job opening)\b", re.I)
STRONG = re.compile(r"\b(?:your (?:job |recent )?application|job application|you(?:'ve| have)? applied|for applying|interview|shortlisted)\b", re.I)
CODE = re.compile(r"verification (?:code|link)|security code|one[- ]time (?:code|pass\w*|pin)|\bOTP\b|access code|passcode|confirmation code"
                  r"|(?:verify|confirm) your (?:e-?mail|application|identity|account)|e-?mail verification", re.I)
CONDITIONAL = re.compile(r"\b(?:[Ii]f|[Ss]hould you|[Oo]nly|[Uu]nless|may|might|[Oo]nce|[Ww]hether"  # "may", but not the month of May
                         r"|will (?:review|contact|be in touch|reach out|get back|get in touch))\b")
DONE = re.compile(r"thank(?:s| you) (?:so much |very much )?for (?:completing|starting|taking)", re.I)
UNFINISHED = re.compile(r"\b(?:complete|finish|continue)\b.{0,20}\bappl|\bincomplete\b.{0,20}\bapplication|\bapplication\b.{0,15}\bincomplete", re.I)
RULES = (  # first match wins; each sentence is read on its own, and "if you are shortlisted..." doesn't count
    ("rejected", re.compile(
        r"regret to inform|not (?:be )?(?:moving|move|proceed\w*|progress\w*|going|taking)\b[^.]{0,30}(?:forward|further|application|candidacy|with you)"
        r"|(?:decided|chosen|chose) (?:not to|to (?:move|proceed|go)[^.]{0,25}other)|(?:move|moving|proceed\w*) (?:forward )?with (?:an)?other"
        r"|(?:was|were|been|is) (?:unsuccessful|not successful|not selected)|no longer (?:being )?(?:considered|under consideration)"
        r"|(?:were|was|are|is) not (?:quite )?(?:aligned|a (?:good )?(?:match|fit))|will not be (?:progress|proceed|mov|tak)\w*|not been (?:selected|successful|shortlisted)|position has been filled", re.I)),
    ("offer", re.compile(r"pleased to offer you|(?:your|the|an) offer letter|like to offer you (?:the|a) (?:position|role|job)|offer of employment", re.I)),
    ("assessment", re.compile(
        r"(?:complete|take|start|invit\w+)[^.]{0,60}\b(?:assessment|online test|coding (?:test|challenge)|skills? test|questionnaire|video interview)"
        r"|\bchat(?:[ -]based)? interview\b|\bAI[ -](?:led |based |powered )?interview\b"
        r"|\b(?:hackerrank|codility|testgorilla|hirevue)\b|take[- ]home (?:test|assignment)|(?:assessment|test) (?:link|invitation)", re.I)),
    ("interview", re.compile(
        r"(?:invit\w+|schedul\w+|arrang\w+|book|set up|like to|confirm\w*)[^.]{0,60}\b(?:interview|phone screen|(?:video |phone |intro\w* )?call|chat with)\b"
        r"|interview (?:invitation|invite|confirm\w+|schedul\w+|details)|(?:share|send|let (?:me|us) know)[^.]{0,30}availability", re.I)),
    ("received", re.compile(
        r"thank(?:s| you) (?:so much |very much )?for (?:applying|your (?:job )?application|your interest|submitting)|(?:received|receipt of) your (?:job )?application"
        r"|application (?:has been |was |is )?(?:successfully )?(?:received|submitted|sent|viewed)|application confirmation", re.I)),
)
LABEL = {"rejected": "Rejection", "offer": "Offer", "assessment": "Test or assessment", "interview": "Interview", "received": "Application received",
         "reply": "Reply", "unfinished": "Application not finished", "verify": "Code or link to confirm", "alert": "Job alert"}
SUFFIX = set("pte ltd limited inc llc llp corp corporation co company gmbh plc pvt pty group holdings singapore asia nepal australia"
             " international private pjsc fze".split())
PLACES = set("singapore australia nepal korea dubai emirates hong new south united global national first".split())
_lock = threading.Lock()


# --- keys on disk -------------------------------------------------------------------------------------------------------

def _crypt(data: bytes, lock: bool) -> bytes:
    """Encrypt or decrypt with this Windows account's own key (DPAPI): the file is useless on another PC or account."""
    if os.name != "nt":
        return data
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]
    source, result = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))), Blob()
    call = ctypes.windll.crypt32.CryptProtectData if lock else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows couldn't unlock the saved Google sign-in. Disconnect Gmail and connect it again.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def load(root: Path) -> dict:
    path = Path(root) / FILE
    try:
        return json.loads(files.read_text(path))
    except (FileNotFoundError, ValueError):  # a locked file isn't an empty one: saving over it would lose the sign-in
        return {}


def _save(root: Path, **changes) -> dict:
    with _lock:
        path = Path(root) / FILE
        data = {**load(root), **changes}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        if os.name != "nt":
            tmp.chmod(0o600)
        files.replace(tmp, path)
        return data


def _keys(root: Path) -> dict:
    kept = load(root).get("keys")
    return json.loads(_crypt(base64.b64decode(kept), False)) if kept else {}


# --- signing in ---------------------------------------------------------------------------------------------------------

_pending = {}


def begin(client_id: str, client_secret: str, redirect: str) -> str:
    """Google's sign-in address for the candidate to open. The answer comes back to `redirect` on this PC."""
    client_id, client_secret = client_id.strip(), client_secret.strip()
    if not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", client_id):
        raise ValueError("That isn't a Google client ID. It ends in .apps.googleusercontent.com.")
    if not re.fullmatch(r"[\w-]{10,100}", client_secret):
        raise ValueError("That isn't a Google client secret. Copy it from the box Google shows after you create the client.")
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    _pending.clear()
    _pending[state] = {"client_id": client_id, "client_secret": client_secret, "verifier": verifier, "redirect": redirect, "at": time.time()}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH + "?" + urlencode({"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE, "state": state,
                                   "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})


def finish(root: Path, state: str, code: str, error: str = "") -> str:
    """Swap Google's one-time answer for a lasting read-only key, and return the address it's for."""
    asked = _pending.pop(state, None)
    if not asked or time.time() - asked["at"] > 900:
        raise ValueError("That sign-in is too old or wasn't started here. Click Connect Gmail again.")
    if error or not code:
        raise ValueError("Google didn't give access: " + ("you chose not to allow it." if error == "access_denied" else error or "no answer."))
    r = requests.post(TOKEN, data={"client_id": asked["client_id"], "client_secret": asked["client_secret"], "code": code,
                                   "code_verifier": asked["verifier"], "grant_type": "authorization_code", "redirect_uri": asked["redirect"]}, timeout=30)
    got = _json(r)
    if not r.ok or not got.get("refresh_token"):
        raise ValueError("Google refused the sign-in: " + str(got.get("error_description") or got.get("error") or r.status_code))
    if SCOPE not in str(got.get("scope") or "").split():
        raise ValueError("Google didn't give permission to read mail. Connect again and leave the Gmail box ticked.")
    keys = {"client_id": asked["client_id"], "client_secret": asked["client_secret"], "refresh_token": got["refresh_token"]}
    _save(root, keys=base64.b64encode(_crypt(json.dumps(keys).encode(), True)).decode(), address="", error="", last_check="",
          connected=datetime.now().isoformat(timespec="seconds"))
    # Saved first: Google shows the client secret only once, so a Gmail API that's still off mustn't lose it.
    try:
        return _address(root, got["access_token"])
    except (ValueError, requests.RequestException):
        return ""  # the first check says what's wrong


def _address(root: Path, token: str) -> str:
    address = _json(_ask(token, "profile")).get("emailAddress", "")
    _save(root, address=address)
    return address


def _switch(root: Path) -> str:
    """The page that turns the Gmail API on in the candidate's own project: a client ID starts with its project's number."""
    try:
        project = _keys(root).get("client_id", "").partition("-")[0]
    except (OSError, ValueError):
        project = ""
    return "https://console.cloud.google.com/apis/library/gmail.googleapis.com" + (f"?project={project}" if project.isdigit() else "")


def disconnect(root: Path, tracker) -> None:
    """Hand the key back to Google and delete it here, with everything saved from the mailbox."""
    try:
        requests.post(REVOKE, data={"token": _keys(root).get("refresh_token", "")}, timeout=20)
    except (requests.RequestException, OSError, ValueError):
        pass  # the key is deleted here either way; it can also be removed in the Google account
    (Path(root) / FILE).unlink(missing_ok=True)
    _table(tracker)
    tracker.db.execute("DELETE FROM mail")
    tracker.db.commit()


def _json(r) -> dict:
    try:
        data = r.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _access(root: Path) -> str:
    keys = _keys(root)
    if not keys:
        raise ValueError("Gmail isn't connected yet. Open the dashboard's Mail tab and click Connect Gmail.")
    r = requests.post(TOKEN, data={**keys, "grant_type": "refresh_token"}, timeout=30)
    got = _json(r)
    if r.ok and got.get("access_token"):
        return got["access_token"]
    if got.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client", "deleted_client"):
        raise ValueError("Google no longer accepts the saved sign-in. Connect Gmail again on the Mail tab.")
    raise ValueError(f"Google's sign-in service didn't answer properly ({r.status_code}). Try again later.")


PACE = 0.3  # seconds between requests: Google limits how much one person's mailbox is read each minute
LIMITED = r"rateLimitExceeded|RATE_LIMIT_EXCEEDED|Quota exceeded"
_turn, _next = threading.Lock(), [0.0]


def _wait_turn() -> None:
    with _turn:
        at = _next[0] = max(time.monotonic(), _next[0] + PACE)
    time.sleep(max(0, at - time.monotonic()))


def _ask(token: str, path: str, params=None):
    for wait in (2, 20, 65, None):  # the limit is counted by the minute
        _wait_turn()
        r = requests.get(API + path, params=params, headers={"Authorization": "Bearer " + token}, timeout=30)
        limited = r.status_code == 429 or (r.status_code == 403 and re.search(LIMITED, r.text))
        if not (limited or r.status_code in (500, 502, 503)) or wait is None:
            break
        time.sleep(wait)
    if limited:
        raise ValueError("Google is limiting how fast your mail can be read. Wait a few minutes and click Check now.")
    if r.status_code == 403 and re.search(r"accessNotConfigured|SERVICE_DISABLED|has not been used in project", r.text):
        raise ValueError("The Gmail API is still switched off in your Google Cloud project. Turn it on, wait a minute and click Check now.")
    if not r.ok:
        raise ValueError(f"Gmail refused the request ({r.status_code}): " + str((_json(r).get("error") or {}).get("message", ""))[:200])
    return r


def _message(token: str, message_id: str) -> dict:
    try:
        return _json(_ask(token, "messages/" + message_id, {"format": "full"}))
    except ValueError as ex:
        if "(404)" in str(ex):  # deleted since the search
            return {}
        raise


# --- reading a message --------------------------------------------------------------------------------------------------

class _Lines(HTMLParser):
    """An HTML email as lines of text, each with the link it's in."""
    BREAKS = {"p", "div", "tr", "td", "th", "br", "li", "h1", "h2", "h3", "h4", "table", "a", "ul"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.now, self.href, self.skip = [], "", "", 0

    def flush(self):
        text = re.sub(r"[\s\u200b-\u200f\u034f\u00ad\ufeff]+", " ", self.now).strip()
        if text:
            self.lines.append((text, self.href))
        self.now = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "title"):
            self.skip += 1
        if tag in self.BREAKS:
            self.flush()
        if tag == "a":
            self.href = dict(attrs).get("href") or ""

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skip = max(0, self.skip - 1)
        if tag in self.BREAKS:
            self.flush()
        if tag == "a":
            self.href = ""

    def handle_data(self, data):
        if not self.skip:
            self.now += data


def html_lines(markup: str) -> list:
    p = _Lines()
    p.feed(markup)
    p.close()
    p.flush()
    return p.lines


def parse(raw: dict) -> dict:
    """The parts of a Gmail message that are used here."""
    plain, markup = [], []

    def walk(part):
        data = (part.get("body") or {}).get("data")
        if data and not part.get("filename"):
            text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            {"text/plain": plain, "text/html": markup}.get(part.get("mimeType"), []).append(text)
        for p in part.get("parts") or []:
            walk(p)
    payload = raw.get("payload") or {}
    walk(payload)
    head = {h["name"].lower(): h["value"] for h in payload.get("headers") or []}
    name, address = parseaddr(head.get("from", ""))
    lines = html_lines("\n".join(markup))
    return {"id": raw["id"], "at": datetime.fromtimestamp(int(raw.get("internalDate") or 0) / 1000), "name": name, "address": address.lower(),
            "subject": " ".join(head.get("subject", "").split()), "plain": "\n".join(plain), "lines": lines, "bulk": "list-unsubscribe" in head,
            "text": re.sub(r"[ \t\xa0]+", " ", unescape("\n".join(plain)).strip() or "\n".join(t for t, _ in lines))}


# --- what an email is about ---------------------------------------------------------------------------------------------

def _within(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def short_name(company: str) -> str:
    """The name people write: 'NORTHWIND SINGAPORE PTE. LTD.' is 'northwind'."""
    words = re.sub(r"\([^)]*\)|[,]", " ", company or "").lower().split()
    while len(words) > 1 and words[-1].strip(".") in SUFFIX:
        words.pop()
    return " ".join(words).strip(" .")


def _about(msg: dict, company: str, in_body: bool) -> bool:
    """Is this email from, or about, that company?"""
    name = short_name(company)
    if len(name) < 2 or name in ("confidential", "private advertiser"):
        return False
    host = msg["address"].rpartition("@")[2]
    words, labels = name.split(), set(host.split(".")[:-1])
    ids = {re.sub(r"[^a-z0-9]", "", name)}
    if len(words[0]) >= 4 and words[0] not in PLACES:
        ids.add(re.sub(r"[^a-z0-9]", "", words[0]))
    if len(words) >= 3:
        ids.add("".join(w[0] for w in words))
    if not _within(host, ATS) and (labels & {i for i in ids if len(i) > 1} or host == name):
        return True
    said = msg["name"] + "\n" + msg["subject"] + ("\n" + msg["text"][:2500] if in_body else "")
    if len(name) <= 3:  # a name like "du" is also an ordinary word in other languages: only as the sender's name
        said = msg["name"]
    return re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", said, re.I) is not None


def _in_time(msg: dict, job: dict) -> bool:
    """An email from well before this job was applied to or found is about an earlier application to the same company."""
    start = job.get("applied_at") or job.get("found_at")
    return not start or msg["at"] >= datetime.fromisoformat(start) - timedelta(days=14)


def _through_site(msg: dict) -> tuple:
    """(company, job title) of an application sent through LinkedIn or Seek: their emails come from the site, not the employer."""
    subject, text = msg["subject"], " ".join(msg["text"][:1500].split())
    if m := re.search(r"application to (.+) at (.+)$", subject):
        return m[2].strip(), m[1].strip()
    if m := re.search(r"application (?:was sent to|was viewed by) (.+)$", subject):
        return m[1].strip(), ""
    if m := re.search(r"^(.+?) has viewed your application(?: for (.+))?$", subject):
        return m[1].strip(), (m[2] or "").strip()
    if m := re.search(r"application for (.{2,150}?) was successfully submitted to (.{2,80}?)\.? (?:%%|seek\b|Each employer)", text):
        return m[2].strip(), m[1].strip()
    return "", ""


def _named(row: dict, said: str) -> bool:
    """Does the email give this job's title? Tracked titles can end in the company: 'Service Desk Technician - zu Careers'."""
    title = (row["title"] or "").lower()
    core = re.split(r"\s+[-–—|@]\s+" + re.escape(short_name(row["company"])) + r"\b", title)[0].strip()
    return bool(title) and (title in said or (len(core) >= 8 and core in said))


def _jobs_for(msg: dict, rows: list, in_body: bool) -> list:
    """The tracked jobs this email can be about: those in progress first, then the one whose title it names."""
    for wanted in (ACTIVE, ("evaluated", "saved"), ("new",), ("rejected",)):
        said = (msg["subject"] + " " + msg["text"][:4000]).lower()
        hits = [r for r in rows if r["status"] in wanted and _about(msg, r["company"], in_body) and _in_time(msg, r)
                and (wanted != ("new",) or _named(r, said))]  # a job not looked at yet must be named
        if hits:
            named = [r for r in hits if _named(r, said)]
            return named if len(named) == 1 else hits
    return []


def _sentences(text: str) -> list:
    return [" ".join(s.split()) for s in re.split(r"(?<=[.!?])\s+|\n\s*\n", text) if s.strip()]


def understand(msg: dict, rows: list):
    """What a message is, or None if it isn't about a job application."""
    host = msg["address"].rpartition("@")[2]
    site = next((a[0] for a in ALERTS if _within(host, a[1])), "")
    system = _within(host, ATS)
    head = msg["name"] + "\n" + msg["subject"] + "\n" + msg["text"][:4000]
    if site and (not re.search(r"your (?:job )?application|you applied", msg["subject"], re.I) or re.search(r"new activity in jobs", msg["subject"], re.I)):
        return None
    jobs = _jobs_for(msg, rows, system or bool(site))
    if not system and not site:
        if not (HIRING if jobs and not msg["bulk"] else STRONG).search(head if jobs else msg["subject"]) or (msg["bulk"] and not jobs):
            return None
    elif system and not (CODE.search(head) or (HIRING if jobs or not msg["bulk"] else STRONG).search(head)):
        return None  # these systems also send payslips and newsletters
    if msg["bulk"] and not system and not site and not any(_about({**msg, "subject": "", "text": ""}, r["company"], False) for r in jobs):
        return None  # a newsletter that only mentions the company
    kind, why = "reply", ""
    received = next((s for s in _sentences(msg["text"][:4000]) if RULES[-1][1].search(s)), "")
    if CODE.search(msg["subject"]) or (CODE.search(msg["text"][:800]) and not received):
        kind = "verify"
    elif UNFINISHED.search(msg["subject"]):
        kind = "unfinished"
    elif site and "application_rejected" in msg["plain"]:  # LinkedIn's rejection says so only in its links
        kind = "rejected"
    else:
        for sentence in [msg["subject"]] + _sentences(msg["text"][:4000]):
            if CONDITIONAL.search(sentence) or DONE.search(sentence):
                continue
            hit = next((k for k, rule in RULES[:-1] if rule.search(sentence)), "")
            if hit:
                kind, why = hit, sentence
                break
        else:
            if received or RULES[-1][1].search(msg["subject"]):
                kind, why = "received", received
    if kind == "reply" and assessments.COMPLETED.search(msg["subject"] + "\n" + msg["text"][:4000]):
        kind = "received"  # an automatic thank-you for a finished test, not an answer
    warn = ""
    if host in FREE_MAIL and kind != "verify":
        warn = f"Sent from a personal {host} address, not the company's. Check it's real before you answer or send documents."
    states = {r["status"] for r in jobs}
    suggest = {"received": "applied", "reply": "responded", "verify": "", "unfinished": ""}.get(kind, kind)
    if suggest in states or (kind == "received" and states & set(ACTIVE)) or (kind == "reply" and states & {"assessment", "interview", "offer"}):
        suggest = ""
    suggest = suggest if jobs else ""
    subject = re.sub(r"\b(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,10}\b", "****", msg["subject"]) if kind == "verify" else msg["subject"]
    company, title = _through_site(msg) if site else ("", "")
    if title and (not why or why == msg["subject"]):
        why = title
    return {"kind": kind, "company": jobs[0]["company"] if jobs else company or msg["name"] or host, "jobs": [r["id"] for r in jobs], "why": why[:240],
            "warn": warn, "suggest": suggest, "subject": subject,
            "handled": kind == "received" and not suggest}


# --- job alert emails ---------------------------------------------------------------------------------------------------

def _job_link(url: str, site: tuple) -> str:
    """The job's plain address, without the email's tracking and sign-in codes when its number is known."""
    name, domains, number, address = site
    m = number and re.search(number, url or "", re.I)
    if m:
        return address.format(m[1])
    u = urlparse(url or "")
    if u.scheme != "https" or not _within((u.hostname or "").lower(), domains) or name == "LinkedIn":
        return ""
    return "" if re.search(r"unsubscribe|preferences|settings|privacy|help|/(?:alerts?|account|profile|login)\b", url, re.I) else url


def _numbered(link: str, site: tuple) -> bool:
    return bool(site[2] and re.search(site[2], link, re.I))


def _with_numbers(jobs: list, plain: str, site: tuple) -> list:
    """Seek's web version has only tracking links, different in every email. Its text version has the job's number after the title."""
    text, at, out = " ".join(plain.split()), 0, []
    for title, company, place, link in jobs:
        if site[2] and not _numbered(link, site):
            here = text.find(f"{title} {company}", at)
            found = re.search(site[2], text[here:here + 1500], re.I) if here >= 0 else None
            if found:
                link, at = site[3].format(found[1]), here + len(title)
        out.append((title, company, place, link))
    return [j for j in out if _numbered(j[3], site)] or out  # the rest are buttons, not jobs


def alert_jobs(msg: dict, site: tuple) -> list:
    """(title, company, place, link) for each job in an alert email, from its text version or its HTML, whichever says more."""
    found_plain, block, before = [], [], []
    for line in msg["plain"].splitlines():
        line = line.strip()
        if line == "logo" or line.startswith("* "):
            continue
        link = next((x for x in (_job_link(u.rstrip(">)."), site) for u in re.findall(r"https?://\S+", line)) if x), "")
        if link:
            good = [x for x in block or before if not NOT_A_TITLE.fullmatch(x)]
            if good and not any(APPLIED.match(x) for x in block or before):
                found_plain.append((good[0], *(good[1:3] + ["", ""])[:2], link))
            block, before = [], []
        elif not line or re.fullmatch(r"[-=_*\s]{3,}", line):
            block, before = [], block or before
        elif line.startswith("[http"):  # a picture
            continue
        else:
            block.append(line)
    found_html, now = [], None
    for text, href in msg["lines"]:
        link = _job_link(href, site) if href else ""
        if link and (not now or now[1] != link):
            if NOT_A_TITLE.fullmatch(text) or len(text) < 4:
                continue
            now = (text, link, [])
            found_html.append(now)
        elif now and len(now[2]) < 6 and not NOT_A_COMPANY.search(text):
            now[2].extend(x.strip() for x in re.split(r"\s[·•|]\s", text) if x.strip() and x.strip() != now[0])
    found_html = [(t, *(rest[:2] + ["", ""])[:2], link) for t, link, rest in found_html if not any(APPLIED.match(x) for x in rest)]
    both = (found_plain, found_html) if any(_numbered(j[3], site) for j in found_html) else (found_html, found_plain)
    best = max(both, key=lambda f: len({j[3] for j in f if j[1]}))
    best = _with_numbers(best, msg["plain"], site)
    return list({j[3]: j for j in reversed(best)}.values())[::-1]


def add_alert_jobs(cfg: dict, tracker, msg: dict, site: tuple) -> tuple:
    """Put the alert's jobs that fit the candidate's search into the tracker. Returns (added, already there, left out)."""
    from .__main__ import blacklisted, cv_tokens_for
    search, tokens = cfg["search"], cv_tokens_for(cfg)
    added = known = left = 0
    have = {(r["title"].lower(), short_name(r["company"])) for r in tracker.db.execute("SELECT title, company FROM jobs WHERE company<>'?'")}
    for title, company, place, link in alert_jobs(msg, site):
        place = "" if place.lower().startswith("posted on") else place
        country = COUNTRY.get(site[0], "")
        place = place if country.lower() in place.lower() else f"{place}, {country}".strip(", ")
        job = Job(site[0].lower() + " alert", title[:150], company[:100] or "?", link, place[:100], msg["at"].date().isoformat(), [],
                  f"From a {site[0]} job alert email. Open the link for the full ad.", "remote" in f"{place} {title}".lower())
        region = matcher.match_region(job, search)
        if not matcher.passes(job, search) or blacklisted(cfg, job.company) or (search.get("regions") and not region):
            left += 1
            continue
        if (job.title.lower(), short_name(job.company)) in have or tracker.db.execute("SELECT 1 FROM jobs WHERE id=?", (job.id,)).fetchone():
            known += 1
            continue
        score, matched = matcher.score(job, search, tokens)
        rank, label = region or (None, None)
        tracker.upsert(job, score, matched, label, rank, "")
        have.add((job.title.lower(), short_name(job.company)))
        added += 1
    return added, known, left


# --- checking -----------------------------------------------------------------------------------------------------------

def _table(tracker):
    tracker.db.execute(SCHEMA)


def _quote(word: str) -> str:
    return '"' + re.sub(r'["{}()]', " ", word).strip() + '"'


def queries(rows: list, since: datetime, first: bool) -> list:
    """Gmail searches that find only job mail, so nothing else in the mailbox is opened."""
    names = sorted({short_name(r["company"]) for r in rows if r["status"] in ACTIVE + ("evaluated", "saved")} - {"", "?"})
    after = lambda when: f"after:{int(when.timestamp())} -from:me "
    phrases = ("your application", "job application", "for applying", "interview", "shortlisted")
    parts = [[f"from:{d}" for d in ATS], [f"from:{_quote(n)}" for n in names] + [f"subject:{_quote(n)}" for n in names if len(n) > 3],
             [f"subject:{_quote(p)}" for p in phrases]]
    out = [after(since) + "{" + " ".join(p[i:i + 40]) + "}" for p in parts for i in range(0, len(p), 40)]
    alerts = list(LINKEDIN_FROM) + [d for a in ALERTS[1:] for d in a[1]]
    since = max(since, datetime.now() - timedelta(days=ALERT_DAYS)) if first else since
    return out + [after(since) + "{" + " ".join(f"from:{d}" for d in alerts) + "}"]


def check(cfg: dict, tracker, notify: bool = True) -> dict:
    """Read new job mail once. Returns the number of new emails and new jobs."""
    root = cfg["_root"]
    try:
        return _check(cfg, tracker, notify)
    except requests.RequestException as ex:
        raise ValueError("Couldn't reach Google. Check your internet connection.") from ex
    except ValueError as ex:
        before = load(root)
        if before:
            _save(root, error=str(ex))
        if notify and before.get("keys") and "Connect Gmail again" in str(ex) and before.get("error") != str(ex):
            _toast(cfg, "Job Hunter can't read your Gmail", str(ex), "http://127.0.0.1:8765/")
        raise


def start_over(cfg: dict, tracker) -> None:
    """Forget what was read, so the next check sorts it all again. Jobs from alerts stay once you've done anything with them."""
    _table(tracker)
    tracker.db.execute("DELETE FROM mail")
    tracker.db.execute("DELETE FROM jobs WHERE status='new' AND source LIKE '% alert' AND rating IS NULL AND cv_pdf IS NULL AND COALESCE(notes, '')=''")
    tracker.db.commit()
    if load(cfg["_root"]):
        _save(cfg["_root"], last_check="", error="")


def _read_tests_again(tracker, token: str, rows: list) -> None:
    ids = [r[0] for r in tracker.db.execute("SELECT id FROM mail WHERE kind IN ('assessment', 'reply', 'received', 'rejected', 'interview', 'offer') ORDER BY date")]
    with ThreadPoolExecutor(5) as pool:
        for msg in [parse(m) for m in pool.map(lambda i: _message(token, i), ids) if m]:
            what = understand(msg, rows)
            if what:
                assessments.note(tracker, msg, what)


def tests_again(cfg: dict, tracker) -> None:
    """Find the tests again in mail already read."""
    token = _access(cfg["_root"])
    _table(tracker)
    assessments.forget(tracker)
    _read_tests_again(tracker, token, [dict(r) for r in tracker.db.execute("SELECT id, title, company, url, status, applied_at, found_at FROM jobs")])


def _check(cfg, tracker, notify):
    root = cfg["_root"]
    _table(tracker)
    state, started, token = load(root), datetime.now(), _access(root)
    if not state.get("address"):
        _address(root, token)
    first = not state.get("last_check")
    since = started - timedelta(days=FIRST_DAYS) if first else datetime.fromisoformat(state["last_check"]) - timedelta(days=1)
    rows = [dict(r) for r in tracker.db.execute("SELECT id, title, company, url, status, applied_at, found_at FROM jobs")]
    seen, ids = {r[0] for r in tracker.db.execute("SELECT id FROM mail")}, {}
    for q in queries(rows, since, first):
        page = ""
        while len(ids) < MAX_MESSAGES:
            got = _json(_ask(token, "messages", {"q": q, "maxResults": 100, **({"pageToken": page} if page else {})}))
            ids.update((m["id"], 1) for m in got.get("messages") or [] if m["id"] not in seen)
            page = got.get("nextPageToken")
            if not page:
                break
    if not state.get("tests_read"):  # mail read before the Assessments tab existed
        _read_tests_again(tracker, token, rows)
    with ThreadPoolExecutor(5) as pool:
        messages = [parse(m) for m in pool.map(lambda i: _message(token, i), ids) if m]
    news, jobs = [], 0
    for msg in sorted(messages, key=lambda m: m["at"]):
        what = understand(msg, rows)
        if not what:
            site = next((a for a in ALERTS if _within(msg["address"].rpartition("@")[2], a[1])), None)
            total = add_alert_jobs(cfg, tracker, msg, site) if site else (0, 0, 0)
            if sum(total):
                added, known, left = total
                jobs += added
                why = ", ".join(filter(None, (f"{added} added to New matches" if added else "", f"{known} already in your list" if known else "",
                                              f"{left} didn't fit your search" if left else "")))
                what = {"kind": "alert", "company": site[0], "jobs": [], "why": why, "warn": "", "suggest": "", "subject": msg["subject"], "handled": True}
        if not what:  # remember only its number, so it isn't opened again
            what = {"kind": "ignored", "company": "", "jobs": [], "why": "", "warn": "", "suggest": "", "subject": "", "handled": True, "quiet": True}
        quiet = what.get("quiet")
        fresh = tracker.db.execute(
            "INSERT OR IGNORE INTO mail (id, date, sender, subject, kind, company, jobs, why, warn, suggest, handled) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (msg["id"], msg["at"].isoformat(timespec="seconds"), "" if quiet else f"{msg['name']} <{msg['address']}>".strip(), what["subject"][:200], what["kind"],
             what["company"], ",".join(what["jobs"]), what["why"], what["warn"], what["suggest"], int(what["handled"]))).rowcount
        if fresh and what["kind"] not in ("ignored", "alert"):
            assessments.note(tracker, msg, what)
            news.append((msg, what))
    # Nothing left to do about old mail, codes that have run out, or a reminder that a newer one replaces.
    tracker.db.execute("UPDATE mail SET handled=1 WHERE handled=0 AND ((date < ? AND suggest='') OR (kind='verify' AND date < ?) OR (jobs<>'' AND EXISTS "
                       "(SELECT 1 FROM mail later WHERE later.kind=mail.kind AND later.jobs=mail.jobs AND later.date>mail.date)))",
                       ((started - timedelta(days=OLD_DAYS)).isoformat(), (started - timedelta(days=1)).isoformat()))
    tracker.db.execute("DELETE FROM mail WHERE date < ?", ((started - timedelta(days=KEEP_DAYS)).isoformat(),))
    tracker.db.commit()
    _save(root, last_check=started.isoformat(timespec="seconds"), error="", tests_read=True)
    if notify:
        recent = [(m, w) for m, w in news if started - m["at"] < timedelta(days=2) and not (first and w["kind"] == "verify" and started - m["at"] > timedelta(hours=1))]
        if len(recent) > 3:
            _toast(cfg, f"{len(recent)} new emails about your applications", "Open the Mail tab in the Job Hunter dashboard.", "http://127.0.0.1:8765/")
        else:
            for m, w in recent:
                _toast(cfg, f"{w['company']}: {LABEL[w['kind']].lower()}", w["subject"], open_link(m["id"]))
        if jobs:
            _toast(cfg, f"{jobs} new job{'s' * (jobs != 1)} from your alert emails", "They're under New matches in the dashboard.", "http://127.0.0.1:8765/")
    return {"emails": len(news), "jobs": jobs}


def _toast(cfg, title, body, url):
    """Windows notification only: what employers write is never sent to the phone service."""
    from .watch import notify_desktop
    if ((cfg.get("watch") or {}).get("notify") or {}).get("desktop", True):
        notify_desktop(title, body, url)


def open_link(message_id: str) -> str:
    return "https://mail.google.com/mail/u/0/#all/" + re.sub(r"\W", "", message_id)


# --- the dashboard's Mail tab -------------------------------------------------------------------------------------------

_running = {}


def start_check(cfg: dict) -> None:
    """Check in the background, so the dashboard keeps answering."""
    if _running.get("on"):
        return
    _running["on"] = True

    def work():
        tracker = None
        try:
            tracker = Tracker(cfg["_root"] / "data" / "jobs.db")
            check(cfg, tracker, notify=False)
        except Exception as ex:
            _save(cfg["_root"], error=str(ex) if isinstance(ex, (ValueError, OSError)) else f"The check stopped: {type(ex).__name__}.")
        finally:
            if tracker:
                tracker.db.close()
            _running["on"] = False
    threading.Thread(target=work, daemon=True).start()


def watch(cfg: dict, stop: threading.Event, minutes: int = 10) -> None:
    """While the dashboard runs: check the mail every 10 minutes and remind about tests, with Windows notifications."""
    while not stop.wait(20):
        tracker = None
        try:
            tracker = Tracker(cfg["_root"] / "data" / "jobs.db")
            state = load(cfg["_root"])
            last = max(state.get("last_check") or "", _running.get("tried", ""))
            if state.get("keys") and not _running.get("on") and (not last or datetime.now() - datetime.fromisoformat(last) >= timedelta(minutes=minutes)):
                _running.update(on=True, tried=datetime.now().isoformat())
                try:
                    check(cfg, tracker)
                finally:
                    _running["on"] = False
            assessments.remind(cfg, tracker)
        except Exception as ex:  # shown on the Mail tab; the next round tries again
            print(f"  ! mail check: {ex}")
        finally:
            if tracker:
                tracker.db.close()


def waiting(tracker) -> int:
    _table(tracker)
    return tracker.db.execute("SELECT COUNT(*) FROM mail WHERE handled=0").fetchone()[0]


def screen(root: Path, tracker) -> dict:
    _table(tracker)
    state, titles = load(root), {r["id"]: r for r in tracker.db.execute("SELECT id, title, company, status FROM jobs")}
    items = []
    for r in tracker.db.execute("SELECT * FROM mail WHERE kind<>'ignored' ORDER BY handled, date DESC LIMIT 300"):
        about = [titles[i] for i in (r["jobs"] or "").split(",") if i in titles]
        done = all(j["status"] == r["suggest"] for j in about)
        items.append({**{k: r[k] for k in ("id", "date", "sender", "subject", "kind", "company", "why", "warn", "handled")},
                      "suggest": "" if done else r["suggest"], "label": LABEL.get(r["kind"], r["kind"]), "link": open_link(r["id"]),
                      "jobs": [{"id": j["id"], "title": j["title"], "company": j["company"], "status": j["status"]} for j in about]})
    return {"connected": bool(state.get("keys")), "address": state.get("address", ""), "last_check": state.get("last_check", ""),
            "error": state.get("error", ""), "fix": _switch(root) if "still switched off" in state.get("error", "") else "", "checking": bool(_running.get("on")), "items": items}


def settle(tracker, message_id: str, job_id: str = "", status: str = "") -> None:
    """The candidate's click: mark an email as dealt with and, if they chose it, move its job to a new status."""
    _table(tracker)
    row = tracker.db.execute("SELECT * FROM mail WHERE id=?", (message_id,)).fetchone()
    if not row:
        raise ValueError("That email isn't in the list any more.")
    if status:
        if status not in STATUSES or job_id not in (row["jobs"] or "").split(","):
            raise ValueError("Choose which job this email is about.")
        tracker.set_status(job_id, status, f"Email {row['date'][:10]}: {row['subject'][:120]}")
    tracker.db.execute("UPDATE mail SET handled=1 WHERE id=?", (message_id,))
    tracker.db.commit()
