"""AI interviews and tests that employers ask for: what is due, what is completed, and what has been reviewed.

They are found in job mail (hunter/mailbox.py) or added by hand. Nothing here opens, takes or answers a test.
"""
import re
from datetime import datetime, timedelta

LABEL = {"due": "Due", "done": "Completed", "reviewed": "Reviewed", "missed": "Missed", "skipped": "Not doing"}
TYPES = (("AI chat interview", r"\bchat(?:[ -]based)? interview|\bAI[ -](?:led |based |powered )?interview|\bsapia\b"),
         ("Coding test", r"\b(?:hackerrank|codility|coding)\b"), ("Video interview", r"\bhirevue\b|video interview"), ("Online test", ""))
SAME, OUTCOME = timedelta(days=21), timedelta(days=90)  # how long after the last email a new one is still about the same test
GRACE, QUIET = timedelta(days=3), timedelta(days=14)  # links often still work a little after the deadline

SCHEMA = """CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY, job TEXT DEFAULT '', company TEXT, title TEXT DEFAULT '', type TEXT, state TEXT DEFAULT 'due', invited TEXT, last_mail TEXT,
    due TEXT DEFAULT '', due_mine INTEGER DEFAULT 0, done_at TEXT DEFAULT '', reviewed_at TEXT DEFAULT '', result TEXT DEFAULT '',
    host TEXT DEFAULT '', mail TEXT DEFAULT '', reminded TEXT DEFAULT '')"""

UNIT = r"(\d{1,3}) ?(hours?|hrs?|days?)\b"
LEFT = re.compile(UNIT + r" (?:left|remaining|to go)|(?:clos\w+|expir\w+|ends?|valid|due|(?:complete|submit|finish)[^.\n]{0,60}) (?:in|within|for)(?: the next)? " + UNIT, re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE = re.compile(r"\b(?:by|before|until|till|deadline|due|expires?|closes?|ends?)\b[^.\n]{0,40}?\b(?:(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + MONTH
                  + "|" + MONTH + r" (\d{1,2})(?:st|nd|rd|th)?\b)(?:,? (20\d\d))?", re.I)
COMPLETED = re.compile(r"thank(?:s| you)[^.\n]{0,30} for (?:completing (?:your|the|our)[^.\n]{0,40}|taking (?:your|the|our) (?:online |chat |AI |video )*)(?:interview|assessment|test)\b"
                       r"|(?:you have|you've) (?:successfully )?completed[^.\n]{0,40}(?:interview|assessment|test)\b", re.I)
ROLE = re.compile(r"application for (?:the )?(.{3,90}?)(?: role| position)?(?: [-–—] next steps?|$)", re.I)


def _table(tracker) -> None:
    tracker.db.execute(SCHEMA)
    if "by_hand" not in {r[1] for r in tracker.db.execute("PRAGMA table_info(assessments)")}:
        tracker.db.execute("ALTER TABLE assessments ADD COLUMN by_hand INTEGER DEFAULT 0")


def forget(tracker) -> None:
    """Before the mail is read again: drop what came from it, but keep everything the candidate added or changed."""
    _table(tracker)
    tracker.db.execute("DELETE FROM assessments WHERE by_hand=0")
    tracker.db.commit()


def deadline(subject: str, text: str, at: datetime) -> str:
    """The earliest deadline an email states, or ''. Subject and body can disagree, so the earlier one is the safe one."""
    said, found = " ".join(subject.split()) + ".\n" + " ".join(text[:4000].split()), []
    for m in LEFT.finditer(said):
        number, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        found.append(at + timedelta(**{"days" if unit.lower().startswith("d") else "hours": int(number)}))
    for m in DATE.finditer(said):
        day, month, year = int(m[1] or m[4]), MONTHS.index((m[2] or m[3])[:3].lower()) + 1, int(m[5] or at.year)
        try:
            when = datetime(year, month, day, 23, 59)
            if not m[5] and when < at - timedelta(days=180):
                when = when.replace(year=year + 1)
        except ValueError:
            continue
        found.append(when)
    found = [w for w in found if at < w < at + timedelta(days=90)]
    return min(found).isoformat(timespec="minutes") if found else ""


def _firm(company: str) -> str:
    from .mailbox import short_name
    return re.sub(r"\s+(?:careers?|recruit\w*|talent\b.*|hiring\b.*|hr)$", "", short_name(company)).strip()


def _find(tracker, msg, what, states, window):
    """The test an email is about: the same job, or the same company when either side doesn't say which job."""
    host, best = msg["address"].rpartition("@")[2], None
    for r in tracker.db.execute(f"SELECT * FROM assessments WHERE state IN ({','.join('?' * len(states))}) ORDER BY invited", states):
        first, last = datetime.fromisoformat(r["invited"]), datetime.fromisoformat(r["last_mail"])
        if not first - timedelta(days=1) <= msg["at"] <= last + window:
            continue
        if r["job"] and what["jobs"] and r["job"] not in what["jobs"]:
            continue
        if (r["job"] and r["job"] in what["jobs"]) or (r["host"] and r["host"] == host) or _firm(r["company"]) == _firm(what["company"]):
            best = r
    return best


def note(tracker, msg: dict, what: dict) -> None:
    """Take what one job email says about a test: an invitation, a reminder, a receipt or the employer's answer."""
    _table(tracker)
    at, said = msg["at"].isoformat(timespec="seconds"), msg["subject"] + "\n" + msg["text"][:4000]
    if COMPLETED.search(said):
        row = _find(tracker, msg, what, ("due", "skipped"), SAME)
        if row:
            tracker.db.execute("UPDATE assessments SET state='done', done_at=?, last_mail=MAX(last_mail, ?), mail=? WHERE id=?", (at, at, msg["id"], row["id"]))
    elif what["kind"] in ("rejected", "interview", "offer"):
        from .mailbox import LABEL as MAIL
        row = _find(tracker, msg, what, ("done",), OUTCOME)
        if row and at > row["last_mail"]:
            tracker.db.execute("UPDATE assessments SET state='reviewed', reviewed_at=?, last_mail=?, result=?, mail=? WHERE id=?",
                               (at, at, MAIL[what["kind"]], msg["id"], row["id"]))
    elif what["kind"] == "assessment":
        kind = next(name for name, rule in TYPES if re.search(rule, said, re.I))
        role = ROLE.search(msg["subject"])
        title = role[1].strip() if role and not what["jobs"] else ""
        due = deadline(msg["subject"], msg["text"], msg["at"])
        row = _find(tracker, msg, what, tuple(LABEL), SAME)
        if row and (row["type"] == kind or row["state"] in ("due", "skipped")):
            titles = [t for t in row["title"].split("; ") if t]
            if title and title not in titles:
                titles.append(title)
            tracker.db.execute("UPDATE assessments SET title=? WHERE id=?", ("; ".join(titles), row["id"]))
            if at > row["last_mail"]:
                tracker.db.execute("UPDATE assessments SET last_mail=? WHERE id=?", (at, row["id"]))
                if row["state"] == "due":
                    new = due if due and not row["due_mine"] else row["due"]
                    tracker.db.execute("UPDATE assessments SET due=?, mail=?, reminded=CASE WHEN due=? THEN reminded ELSE '' END WHERE id=?",
                                       (new, msg["id"], new, row["id"]))
        elif not row:
            tracker.db.execute("INSERT INTO assessments (job, company, title, type, invited, last_mail, due, host, mail) VALUES (?,?,?,?,?,?,?,?,?)",
                               (what["jobs"][0] if len(what["jobs"]) == 1 else "", what["company"], title, kind, at, at, due,
                                msg["address"].rpartition("@")[2], msg["id"]))
    tracker.db.commit()


def phase(row, now=None) -> str:
    """Its state, where one left undone well past its deadline (or long unmentioned, without one) counts as missed."""
    now = now or datetime.now()
    if row["state"] != "due":
        return row["state"]
    end = datetime.fromisoformat(row["due"]) + GRACE if row["due"] else datetime.fromisoformat(row["last_mail"]) + QUIET
    return "missed" if now > max(end, datetime.fromisoformat(row["last_mail"]) + GRACE) else "due"


def _titles(tracker, row) -> str:
    job = tracker.db.execute("SELECT title FROM jobs WHERE id=?", (row["job"],)).fetchone() if row["job"] else None
    return job["title"] if job else row["title"]


def screen(tracker) -> dict:
    from .mailbox import open_link
    _table(tracker)
    items = []
    for r in tracker.db.execute("SELECT * FROM assessments ORDER BY CASE WHEN due='' THEN 1 ELSE 0 END, due, invited DESC"):
        state = phase(r)
        items.append({**{k: r[k] for k in ("id", "job", "company", "type", "invited", "due", "done_at", "reviewed_at", "result")},
                      "title": _titles(tracker, r), "state": state, "label": LABEL[state], "link": open_link(r["mail"]) if r["mail"] else ""})
    return {"items": items, "types": [t for t, _ in TYPES]}


def waiting(tracker) -> int:
    return sum(i["state"] == "due" for i in screen(tracker)["items"])


def _when(text: str) -> str:
    text = str(text or "").strip().replace(" ", "T")
    if not text:
        return ""
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("Give the deadline as 2026-12-30 17:00.") from None
    return (when.replace(hour=23, minute=59) if len(text) == 10 else when.replace(tzinfo=None)).isoformat(timespec="minutes")


def mark(tracker, number, action: str, due: str = "", result: str = "") -> None:
    """The candidate's click (or `hunter assessments <number> <action>`)."""
    _table(tracker)
    row = tracker.db.execute("SELECT * FROM assessments WHERE id=?", (int(number),)).fetchone()
    if not row:
        raise ValueError("That test isn't in the list any more.")
    now = datetime.now().isoformat(timespec="seconds")
    if action == "done":
        change = {"state": "done", "done_at": row["done_at"] or now}
    elif action == "reviewed":
        change = {"state": "reviewed", "done_at": row["done_at"] or now, "reviewed_at": now, "result": " ".join(str(result or "").split())[:120] or row["result"]}
    elif action == "skipped":
        change = {"state": "skipped"}
    elif action == "due":  # reopen
        change = {"state": "due", "done_at": "", "reviewed_at": "", "last_mail": now}
    elif action == "date":
        change = {"due": _when(due), "due_mine": 1, "reminded": ""}
    else:
        raise ValueError("Unknown step.")
    change["by_hand"] = 1
    tracker.db.execute(f"UPDATE assessments SET {', '.join(k + '=?' for k in change)} WHERE id=?", (*change.values(), row["id"]))
    tracker.db.commit()


def add(tracker, company: str, kind: str, due: str = "", job: str = "", title: str = "") -> None:
    """One that didn't come by email."""
    _table(tracker)
    row = tracker.db.execute("SELECT company FROM jobs WHERE id=?", (job,)).fetchone() if job else None
    company = row["company"] if row else " ".join(str(company or "").split())[:100]
    if not company:
        raise ValueError("Choose the job, or write the company's name.")
    if kind not in [t for t, _ in TYPES]:
        raise ValueError("Choose what kind of test it is.")
    now, due = datetime.now().isoformat(timespec="seconds"), _when(due)
    tracker.db.execute("INSERT INTO assessments (job, company, title, type, invited, last_mail, due, due_mine, by_hand) VALUES (?,?,?,?,?,?,?,?,1)",
                       (job if row else "", company, " ".join(str(title or "").split())[:150], kind, now, now, due, int(bool(due))))
    tracker.db.commit()


def clock(when: datetime, now: datetime) -> str:
    time = when.strftime("%I:%M %p").lstrip("0")
    days = (when.date() - now.date()).days
    return f"{time} today" if days == 0 else f"{time} tomorrow" if days == 1 else f"{time} on {when.day} {when:%B}"


def remind(cfg: dict, tracker, now=None) -> int:
    """A Windows notification a day before a deadline, again 3 hours before, and one after a day when no deadline was given."""
    from .mailbox import _toast, open_link
    _table(tracker)
    now, sent = now or datetime.now(), 0
    for r in tracker.db.execute("SELECT * FROM assessments WHERE state='due'").fetchall():
        if phase(r, now) != "due":
            continue
        if r["due"]:
            left = datetime.fromisoformat(r["due"]) - now
            step = "" if left > timedelta(hours=24) or left < timedelta(0) else "soon" if left <= timedelta(hours=3) else "day"
            title = f"{r['company']}: {r['type']} due by {clock(datetime.fromisoformat(r['due']), now)}"
        else:
            step = "open" if now - datetime.fromisoformat(r["invited"]) > timedelta(days=1) else ""
            title = f"{r['company']}: {r['type']} still to do"
        if not step or step in r["reminded"].split():
            continue
        # The dashboard and the scheduled check can both get here: only the one that records it sends it.
        mine = tracker.db.execute("UPDATE assessments SET reminded=? WHERE id=? AND reminded=? AND state='due'",
                                  (f"{r['reminded']} {step}".strip(), r["id"], r["reminded"])).rowcount
        tracker.db.commit()
        if mine:
            _toast(cfg, title, _titles(tracker, r) or "Mark it completed on the Assessments tab when it's done.", open_link(r["mail"]) if r["mail"] else "http://127.0.0.1:8765/")
            sent += 1
    return sent
