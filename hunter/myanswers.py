"""The candidate's own standard answers for application forms, saved once in the dashboard (My answers).

Self apply uses them for questions that a CV doesn't answer: gender, ethnicity, "do you know anyone here", where you may
work. Nothing here is guessed: a topic the candidate hasn't answered stays empty on the form. An answer is only used when
it fits exactly one of the form's choices. Kept in data/apply-answers.yaml, which git ignores.

Forms in another language often carry an English version of each question or choice ("네 / Yes"). That English text is what
gets matched, and what the dashboard shows first.
"""
import re
from pathlib import Path
from urllib.parse import urlparse

import yaml

from . import files

FILE = Path("data") / "apply-answers.yaml"
DECLINE = r"prefer not|decline|(don.?t|do not) (wish|want)|rather not|choose not|not to (say|disclose|answer|identify|specify|self)"
NO_SAY = ("Prefer not to say", DECLINE)
YES, NO = ("Yes", r"^yes\b"), ("No", r"^no\b")
# key, label, question it answers, question it must not be taken for, [(choice, matching form option)]. No choices: free text.
TOPICS = [
    ("transgender", "Do you identify as transgender?", r"transgender", r"gender identity", [YES, NO, NO_SAY]),
    ("gender", "Gender", r"\bgender\b", r"transgender|pronoun|equal|different", [
        ("Male", r"^(cis(gender)? )?(male|man)\b"), ("Female", r"^(cis(gender)? )?(female|woman)\b"), ("Non-binary", r"non.?binary"), NO_SAY]),
    ("hispanic", "Are you Hispanic or Latino?", r"hispanic|latin[oax]", r"\brace\b|ethnicit", [YES, ("No", r"^no\b|^not hispanic"), NO_SAY]),
    ("race", "Race or ethnicity", r"\brace\b|ethnic|racial", r"\brace condition", [
        ("Asian", r"^asian\b"), ("South Asian", (r"^south asian", r"^asian\b")), ("Black", r"^black\b"),
        ("Hispanic or Latino", r"^(hispanic|latin)"), ("Middle Eastern or North African", r"middle east"), ("White", r"^white\b"),
        ("Native Hawaiian or Pacific Islander", r"pacific islander"), ("American Indian or Alaska Native", r"american indian|native american"),
        ("Two or more races", r"two or more|multi.?racial|mixed"), NO_SAY]),
    ("veteran", "Are you a military veteran?", r"veteran", "", [
        ("Yes", r"^yes\b|^i am a (protected )?veteran|^i identify as"), ("No", r"^no\b|^(i am|i.m) not a (protected |military )?veteran"), NO_SAY]),
    ("disability", "Do you have a disability?", r"disabilit", r"accommodat|adjustment", [
        ("Yes", r"^yes\b|^i have a disab"), ("No", r"^no\b|^i (don.?t|do not) have a disab"), NO_SAY]),
    ("lgbtq", "Do you identify as LGBTQ+?", r"lgbt", "", [YES, NO, NO_SAY]),
    ("orientation", "Sexual orientation", r"sexual orientation", r"lgbt", [
        ("Heterosexual", r"heterosexual|straight"), ("Gay or lesbian", r"^(gay|lesbian|homosexual)"), ("Bisexual", r"^bisexual"), NO_SAY]),
    ("nationality", "Nationality, in every way forms list it (e.g. Nepalese, Nepali, Nepal)", r"\bnationality\b|country of citizenship", "", []),
    ("adult", "Are you 18 or older?", r"(at least|over|older than|above)\b.{0,20}\b18\b|\b18\b.{0,20}\b(or older|or over|or above)", "", [YES, NO]),
    ("know_someone", "Do you know anyone at the company?", r"know (any|some) ?(one|body)|friends?\b.{0,60}(work|employ)", "", [YES, NO]),
    ("relatives", "Do you have relatives working at the company?", r"(relative|family member)s?\b.{0,60}(work|employ)|related to (any|some) ?(one|body)", "", [
        ("Yes", r"^yes\b"), ("No", r"^no\b")]),
    ("worked_there", "Have you worked for the company before?", r"\b(ever|previously|currently|before|former)\b.{0,60}\b(work|employ)", r"experience|worked with|using", [YES, NO]),
    ("heard", "How did you hear about the job? (used when the job board isn't on the form's list)", r"(how|where) did you (first )?(hear|find|learn|see)|hear about (us|this)", "", [
        ("Job board", r"job ?(board|site|portal)|online job"), ("LinkedIn", r"^linked ?in\b"), ("Company website", r"(company|our|career).{0,20}(website|site|page)|^website"),
        ("Google", r"^google|search engine"), ("Friend or colleague", r"friend|colleague|word of mouth")]),
    ("korea_official", "South Korea: are you a former Korean public official who needs employment screening?", r"subject to employment screening", r"^\W*(\d+\.\s*)?if you", [
        ("Yes", r"^yes\b"), ("No", r"^no\b|not applicable")]),
    ("korea_veteran", "South Korea: do you qualify for Korean veterans' employment support?", r"distinguished service to the state", "", [YES, NO]),
]
ABOUT_COMPANY = ("know_someone", "relatives", "worked_there")  # only when the question names this employer, or says "here" or "us"
PERSONAL_TOPICS = ("transgender", "gender", "hispanic", "race", "veteran", "disability", "lgbtq", "orientation")
BOARDS = {"weworkremotely.com": r"we ?work ?remotely", "jobicy.com": r"jobicy", "remoteok.com": r"remote ?ok", "remotive.com": r"remotive",
          "himalayas.app": r"himalayas", "arbeitnow.com": r"arbeitnow", "devopshunt.com": r"dev ?ops ?hunt"}
BOARD_NAMES = {"weworkremotely.com": "We Work Remotely", "jobicy.com": "Jobicy", "remoteok.com": "Remote OK", "remotive.com": "Remotive",
               "himalayas.app": "Himalayas", "arbeitnow.com": "Arbeitnow", "devopshunt.com": "DevOps Hunt"}

ELIGIBLE = re.compile(r"\b(eligib|authori[sz]ed|authori[sz]ation|allowed|entitled|right|permitted|permission)\w*\b.{0,40}\bwork\b", re.I)
SPONSOR = re.compile(r"\b(require|need)\w*\b.{0,80}\b(sponsor|visa)", re.I)
COUNTRIES = {name: name for name in """Argentina Australia Austria Bahrain Bangladesh Belgium Bhutan Brazil Bulgaria Canada Chile China Colombia Croatia Cyprus
Denmark Egypt Estonia Finland France Germany Greece Hungary Iceland India Indonesia Ireland Israel Italy Japan Kenya Kuwait Latvia Lithuania Luxembourg
Malaysia Malta Mexico Nepal Netherlands Nigeria Norway Oman Pakistan Philippines Poland Portugal Qatar Romania Serbia Singapore Slovakia Slovenia Spain
Sweden Switzerland Taiwan Thailand Turkey Ukraine Vietnam""".split()}
COUNTRIES |= {"Hong Kong": "Hong Kong", "New Zealand": "New Zealand", "Saudi Arabia": "Saudi Arabia", "South Africa": "South Africa", "Sri Lanka": "Sri Lanka",
              "South Korea": "South Korea", "Republic of Korea": "South Korea", "Korea": "South Korea", "Czech Republic": "Czechia", "Czechia": "Czechia",
              "United States": "United States", "U.S.": "United States", "US": "United States", "USA": "United States",
              "United Kingdom": "United Kingdom", "UK": "United Kingdom", "U.K.": "United Kingdom",
              "United Arab Emirates": "United Arab Emirates", "UAE": "United Arab Emirates", "Dubai": "United Arab Emirates"}
PRIVACY = re.compile(r"privacy (notice|policy|statement)|demographic (data|survey|information)|collect\b.{0,60}personal information", re.I)
NOT_PRIVACY = re.compile(r"marketing|newsletter|talent (pool|community|network)|future (role|job|opportunit|position)|\bsms\b|text message|own words|"
                         r"certif|\btrue\b|accura|terms|arbitration|(background|reference)\b.{0,20}\bcheck|third part", re.I)
CONSENT = re.compile(r"privacy|own words|\b(agree|consent|certif\w*|declar\w*|acknowledge)\b", re.I)
OPTIONAL = re.compile(r"^\W*(\d+\.\s*)?(\(|\[)(optional|선택)(\)|\])", re.I)
REFUSE = re.compile(r"^(no, )?(i )?(do not|don.t|disagree|decline|refuse)\b", re.I)
DENIES = re.compile(r"\b(do not|don.t) have any\b|\bhave no\b", re.I)  # "I confirm that I do not have any relatives here": True means No
AGREE = re.compile(r"^(yes|i (hereby )?(agree|acknowledge|accept|consent|confirm|understand|have read)|agree|accept|acknowledge|confirm|consent)", re.I)


def _foreign(text: str) -> bool:
    """Mostly written in another script, such as Korean."""
    letters = [c for c in text if c.isalpha()]
    return sum(ord(c) > 0x24F for c in letters) * 2 > len(letters)


def _sides(text: str) -> list:
    """'네 / Yes' is also 'Yes'. Text in one language is left whole."""
    sides = [s.strip() for s in text.split("/")]
    return [text.strip()] + [s for s in sides if s and not _foreign(s)] if any(map(_foreign, sides)) else [text.strip()]


def english(f: dict) -> str:
    """The form's own English version of a question asked in another script, or ''."""
    if not any(_foreign(s) for s in f["label"].split("/")):
        return ""
    return " / ".join(_sides(f["label"])[1:]) or "\n".join(line for line in (f.get("help") or "").split("\n") if re.search(r"[A-Za-z]{3}", line) and not _foreign(line))


def asked(f: dict) -> str:
    """The question itself, in English where the form offers it. A long statement is cut down to the sentence to confirm."""
    text = english(f).split("\n")[0]
    if len(text) > 300:
        text = next((s for s in re.split(r"(?<=[.;?])\s+", text) if re.search(r"\bconfirm\b", s)), text)
    return text or f"{f.get('question') or ''} {f['label']}".strip()


def _countries(text: str) -> set:
    """Countries named in the text. Case matters, so 'us' isn't the United States."""
    return {country for name, country in COUNTRIES.items() if re.search(r"(?<![\w.])" + re.escape(name) + r"(?!\w)", text)}


def load(root: Path) -> dict:
    path = root / FILE
    data = (yaml.safe_load(files.read_text(path)) if path.exists() else None) or {}
    word = lambda v: {True: "Yes", False: "No"}.get(v, str(v))  # a hand-written Yes is a boolean in YAML
    return {"answers": {k: word(v) for k, v in (data.get("answers") or {}).items()}, "work_countries": data.get("work_countries") or [], "accept_privacy": data.get("accept_privacy") is True,
            "refuse_optional": data.get("refuse_optional") is True,
            "remembered": {k: word(v) for k, v in (data.get("remembered") or {}).items()}}


def _write(root: Path, data: dict) -> None:
    path = root / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("# Your standard answers for application forms. Edit them in the dashboard: My answers.\n"
                   + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    files.replace(tmp, path)


def save(root: Path, body: dict) -> dict:
    """Save the My answers screen. Only known topics and choices are kept."""
    data, given = load(root), body.get("answers") or {}
    data["answers"] = {}
    for key, label, _, _, choices in TOPICS:
        value = str(given.get(key) or "").strip()[:200]
        if value and choices and value not in [c[0] for c in choices]:
            raise ValueError(f"Choose one of the listed answers for: {label}")
        if value:
            data["answers"][key] = value
    named = [c.strip() for c in str(body.get("work_countries") or "").split(",") if c.strip()]
    known = {name.lower(): country for name, country in COUNTRIES.items()}
    unknown = [c for c in named if c.lower() not in known]
    if unknown:
        raise ValueError("I don't know this country: " + ", ".join(unknown) + ". Use its English name, such as Nepal.")
    data["work_countries"] = list(dict.fromkeys(known[c.lower()] for c in named))
    data["accept_privacy"], data["refuse_optional"] = body.get("accept_privacy") is True, body.get("refuse_optional") is True
    for question in body.get("forget") or []:
        data["remembered"].pop(question, None)
    _write(root, data)
    return data


def screen(root: Path) -> dict:
    data = load(root)
    return {**data, "topics": [{"key": k, "label": label, "choices": [c[0] for c in choices], "personal": k in PERSONAL_TOPICS} for k, label, _, _, choices in TOPICS]}


def _question(f: dict, company: str) -> str:
    """The question's words, with the employer's name taken out so the answer fits other employers too."""
    text = f"{f.get('question') or ''} {f['label']}"
    if company.strip():
        text = re.sub(r"(?<!\w)" + re.escape(company.strip()) + r"(?!\w)", "the company", text, flags=re.I)
    return " ".join(re.findall(r"\w+", text.lower()))


def rememberable(f: dict) -> bool:
    """Consents and declarations aren't: each one is agreed to on its own form."""
    return (f["kind"] in ("text", "textarea", "select", "combobox", "choice") and f["care"] not in ("secret", "payment")
            and not CONSENT.search(f"{f.get('question') or ''} {f['label']} {asked(f)}")
            and not any(re.match(r"(i (hereby )?)?(agree|acknowledge|accept|consent)", s, re.I) for o in f.get("options") or [] for s in _sides(o["text"])))


def remember(root: Path, company: str, fields: list) -> None:
    data = load(root)
    for f in fields:
        if rememberable(f) and f["value"] and f["label"]:
            data["remembered"][_question(f, company)] = f["value"]
    _write(root, data)


def _fit(options: list, patterns) -> str:
    """The only option that matches. Several patterns are tried in order, the closest first."""
    for pattern in [patterns] if isinstance(patterns, str) else patterns:
        fits = [o["text"] for o in options if any(re.search(pattern, s, re.I) for s in _sides(o["text"]))]
        if fits:
            return fits[0] if len(fits) == 1 else ""
    return ""


def answer(f: dict, mine: dict, job: dict) -> tuple:
    """(value, source) from the saved answers, or ('', ''). The same question remembered word for word wins."""
    options, label = f.get("options") or [], asked(f)
    longest = 300 if english(f) else 200
    if f["kind"] == "file" or f["care"] in ("secret", "payment"):
        return "", ""
    agrees = [o["text"] for o in options if any(AGREE.search(s) for s in _sides(o["text"]))]
    if mine.get("refuse_optional") and (OPTIONAL.search(label) or OPTIONAL.search(f["label"])) and len(options) == 2 and len(agrees) == 1:
        no = _fit(options, REFUSE.pattern)
        return (no, "your standing no to optional consents") if no and no != agrees[0] else ("", "")
    # A lone "Acknowledged" confirms having seen a notice. It isn't a choice, unlike "Agree".
    notice = len(options) == 1 and any(re.fullmatch(r"acknowledged?\.?", s, re.I) for s in _sides(options[0]["text"]))
    if mine["accept_privacy"] and (PRIVACY.search(label) or notice) and not NOT_PRIVACY.search(f"{f['label']} {label}"):
        if f["kind"] == "checkbox":
            return "yes", "your standing yes to privacy notices"
        return (agrees[0], "your standing yes to privacy notices") if len(agrees) == 1 else ("", "")
    if f["kind"] == "checkbox":
        return "", ""
    kept = mine["remembered"].get(_question(f, job["company"]))
    if kept and (not options or kept in [o["text"] for o in options]):
        return kept, "an answer you saved"

    def say(value, pattern):
        if options:
            return _fit(options, pattern)
        return value if f["kind"] in ("text", "textarea") and len(label) <= longest else ""

    named = _countries(label)
    if len(named) == 1 and mine["work_countries"]:
        may = next(iter(named)) in mine["work_countries"]
        asks_sponsor, asks_right = SPONSOR.search(label), ELIGIBLE.search(label)
        if asks_sponsor and not re.search(r"without", label, re.I):
            value = say(*(NO if may else YES))
            return (value, "where you said you can work") if value else ("", "")
        if asks_right:
            value = say(*(YES if may else NO))
            return (value, "where you said you can work") if value else ("", "")
    for key, _, asks, but_not, choices in TOPICS:
        if not re.search(asks, label, re.I) or (but_not and re.search(but_not, label, re.I)) or len(label) > longest:
            continue
        if key in ABOUT_COMPANY and not re.search(r"\b(here|us|our|the company|this company)\b|" + re.escape(job["company"].strip() or "the company"), label, re.I):
            continue
        if key == "heard":
            host = re.sub(r"^www\.", "", (urlparse(job["url"]).hostname or "").lower())
            if host in BOARDS:
                value = say(BOARD_NAMES[host], BOARDS[host])
                if value:
                    return value, "where this job was found"
        saved = mine["answers"].get(key)
        if not saved:
            return "", ""
        pattern = dict(choices).get(saved)
        if not choices:  # typed by the candidate: any of the ways they listed, or the first one in a text box
            ways = [w.strip() for w in saved.split(",") if w.strip()]
            saved, pattern = ways[0], [f"^{re.escape(w)}$" for w in ways]
        if key == "relatives" and DENIES.search(label):  # a statement to confirm, so the answers swap
            pattern = {"No": r"^(true|yes|i confirm|confirm)\b", "Yes": r"^(false|no)\b"}.get(saved, r"(?!)") if options else r"(?!)"
            saved = ""
        if f["kind"] == "textarea" and key in PERSONAL_TOPICS:
            return "", ""
        value = say(saved, pattern)
        return (value, "your saved answers") if value else ("", "")
    return "", ""
