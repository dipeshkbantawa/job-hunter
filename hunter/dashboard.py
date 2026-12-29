"""Local web dashboard over the tracker: `python -m hunter dashboard`.

Same ideas as career-ops' Go dashboard (status tabs, sort, filter, preview, status changes), served by the
standard library on 127.0.0.1 only. Status changes go through Tracker.set_status like `hunter mark`.
"""
import json
import mimetypes
import re
import secrets
import shutil
import threading
import webbrowser
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import __version__, accounts, assessments, atscheck, coverletter, cvbuild, mailbox, myanswers, selfapply
from .cvtex import render_tex
from .links import job_searches, region
from .matcher import korean_required
from .tracker import ACTIVE, STATUSES

PAGE = Path(__file__).with_name("dashboard.html")
HOSTS = ("127.0.0.1", "localhost")


def _folder(root: Path, row):
    """The job's applications/<id8>-<slug>/ folder, if it exists."""
    if row["report"]:
        p = _inside(root, row["report"])
        if p:
            return p.parent
    return next((p for p in (root / "applications").glob(f"{row['id'][:8]}-*") if p.is_dir()), None)


def _inside(root: Path, rel):
    """Resolve a stored path (relative or absolute) and refuse anything outside the repo."""
    if not rel:
        return None
    p = Path(rel)
    p = (p if p.is_absolute() else root / p).resolve()
    return p if p.is_file() and p.is_relative_to(root.resolve()) else None


def _paths(root: Path, row):
    folder = _folder(root, row)
    cover = _inside(root, row["cover_pdf"])
    return {"report": _inside(root, row["report"]) or (folder and _inside(root, folder / "report.md")),
            "jd": folder and _inside(root, folder / "jd.md"),
            "cv": _inside(root, row["cv_pdf"]),
            "cover": cover,
            "cover_docx": cover and _inside(root, cover.with_suffix(".docx")),
            "cover_txt": cover and _inside(root, cover.with_suffix(".txt"))}


_ATS = {}  # (path, mtime) -> (score, issues, text)


def _ats_check(path: Path):
    """Format check of a CV file, as `hunter cv-check` does; cached until the file changes."""
    key = (str(path), path.stat().st_mtime)
    if key not in _ATS:
        try:
            res = atscheck.check(path)
            _ATS[key] = (res.score, [f"{lvl}: {title}" for lvl, title, _ in res.checks if lvl != "OK"], res.text)
        except Exception as ex:
            _ATS[key] = (None, [f"ATS check failed: {ex}"], "")
    return _ATS[key]


@lru_cache(maxsize=4096)
def _gap(text: str, description: str, skills: tuple):
    """The ad's keywords in the CV, missing from it, and there in another form. Remembered until the CV or the ad changes."""
    gap = atscheck.keyword_gap(text, [description], skills)
    missing = [t for t, _, ok in gap if not ok]
    return [t for t, _, ok in gap if ok], missing, [t for t in missing if atscheck.similar_term(t, text)]


def _ats(cv: Path, kind: str, description: str, skills):
    """ATS format score of the CV you'd send, plus how many of the ad's keywords that CV contains."""
    score, issues, text = _ats_check(cv)
    out = {"score": score, "cv": kind, "file": cv.name, "issues": issues, "keywords": None, "have": [], "missing": [],
           "similar": []}
    if description and text:
        have, missing, similar = _gap(text, description, tuple(skills))
        if have or missing:
            out.update(have=have, missing=missing, similar=similar, keywords=round(100 * len(have) / len(have + missing)))
    return out


def _data(cfg, tracker):
    root = cfg["_root"]
    due = {r["id"]: f"{kind} ({days}d)" for r, days, kind in tracker.due_followups()}
    master = _inside(root, (cfg.get("profile") or {}).get("resume"))
    skills = cfg["search"].get("skills") or []
    jobs = []
    for r in tracker.list(None, 0, 100000):
        j = {k: r[k] for k in r.keys() if k != "description"}
        paths = _paths(root, r)
        j["docs"] = [k for k, p in paths.items() if p]
        j["by_hand"] = _why_by_hand(r["url"])
        j["due"] = due.get(r["id"], "")
        j["korean"] = korean_required(r["description"])
        folder = _folder(root, r)
        j["tailored"] = bool(folder and (folder / "cv.yaml").is_file())
        j["cover"] = ({"file": paths["cover"].name, "updated": datetime.fromtimestamp(paths["cover"].stat().st_mtime)
                       .isoformat(timespec="seconds"), "editable": bool(folder and (folder / "cover.yaml").is_file())}
                      if paths["cover"] else None)
        cv, kind = (paths["cv"], "tailored") if paths["cv"] else (master, "master")
        j["ats"] = _ats(cv, kind, r["description"], skills) if cv else None
        jobs.append(j)
    f = tracker.funnel()
    f = {k: ([dict(x) for x in v] if isinstance(v, list) else v) for k, v in f.items()}
    regions = [region(n)["label"] for n in (cfg["search"].get("regions") or ["Remote"])]
    return {"version": __version__, "jobs": jobs, "funnel": f, "statuses": STATUSES, "active": ACTIVE, "regions": regions,
            "master_ats": _ats_check(master)[0] if master else None,
            "sites": _career_sites(cfg), "sign_in": accounts.SIGN_IN,
            "cv_date": datetime.fromtimestamp(master.stat().st_mtime).date().isoformat() if master else "",
             "searches": job_searches(cfg), "cv_skill_groups": list((_load_master(root).get("skills") or {})),
            "mail_waiting": mailbox.waiting(tracker), "tests_due": assessments.waiting(tracker), "cv_name": _load_master(root).get("name", ""), "profile_gaps": _profile_gaps(root)}


def _career_sites(cfg) -> list:
    """Employer pages and job sites for the dashboard's Career sites tab."""
    watched = (cfg.get("watch") or {}).get("employers") or []
    watched_urls = {u for e in watched for u in e.get("pages") or []}
    watched_portals = {e.get("oracle_url") for e in watched if e.get("oracle_url")}
    sites = []
    for key, pages in (cfg.get("company_careers") or {}).items():
        for page in pages or []:
            alerts = page["url"] in watched_urls or page.get("oracle_url") in watched_portals
            sites.append({"name": page["name"], "url": page["url"], "kind": "Employer", "region": region(key)["label"],
                          "searched": bool(page.get("oracle_url")) or alerts, "alerts": alerts})
    known = {s["url"] for s in sites}
    for entry in watched:
        for url in entry.get("pages") or []:
            if url not in known:
                sites.append({"name": entry["name"], "url": url, "kind": "Employer", "region": "",
                              "searched": False, "alerts": True})
    sites += [{"name": s["name"], "url": s["url"], "kind": "Job site", "region": "", "searched": False, "alerts": False}
              for s in cfg.get("career_sites") or []]
    mine = accounts.load(cfg["_root"])
    return [{**s, "account": mine.get(s["url"]) or {}, "by_hand": accounts.by_hand(s["url"])} for s in sites]


def _why_by_hand(url: str) -> str:
    return accounts.by_hand(url) if re.match(r"https?://", url or "") else "This ad was pasted in without a link."


def by_hand(cfg, row) -> dict:
    """Everything the candidate needs to fill a form in their own browser, on a site where Self apply doesn't run."""
    root = cfg["_root"]
    paths = _paths(root, row)
    cv = paths["cv"] or _inside(root, (cfg.get("profile") or {}).get("resume"))
    if not cv:
        raise ValueError("No CV found. Build one with Quick-tailor CV, or set profile.resume in config.yaml.")
    kit = selfapply.prepare(cfg, _folder(root, row) or root / "applications", cv, paths["cover"])
    mine = myanswers.screen(root)
    standard = [[t["label"], mine["answers"][t["key"]]] for t in mine["topics"] if mine["answers"].get(t["key"])]
    if mine["work_countries"]:
        standard.insert(0, ["Countries where you may work without a visa", ", ".join(mine["work_countries"])])
    files = [{"label": "Tailored CV" if paths["cv"] else "Master CV", "name": cv.name, "path": str(cv), "kind": "cv" if paths["cv"] else ""}]
    if paths["cover"]:
        files.append({"label": "Cover letter", "name": paths["cover"].name, "path": str(paths["cover"]), "kind": "cover"})
    return {"why": _why_by_hand(row["url"]), "account": accounts.for_job(root, _career_sites(cfg), row["url"]), "files": files,
            "details": [d for d in kit["details"] if d[0] not in ("CV file", "Cover letter file")],
            "answers": [[q, a] for q, a in kit["answers"].items()], "standard": standard}


def add_job(cfg, tracker, body: dict) -> dict:
    """Add a job from its link, or from a pasted title and description when the site can't be read."""
    import hashlib
    from .__main__ import _add_posting, channel
    from .jd import Posting, fetch
    url, text, title, company, location = (str(body.get(k) or "").strip()
                                            for k in ("url", "text", "title", "company", "location"))
    if url and not re.match(r"https?://", url):
        raise ValueError("The link must start with https:// (or leave it empty and paste the job ad instead).")
    if not url and not (text and title):
        raise ValueError("Paste the job's link, or its title and description.")
    if text and title:  # nothing to read from the site: use what was pasted
        if not url:  # a stable stand-in address, so pasting the same ad again finds the same job
            key = hashlib.sha1(f"{title}|{company}|{text[:500]}".encode()).hexdigest()[:10]
            url = f"pasted://{re.sub(r'[^a-z0-9]+', '-', f'{company} {title}'.lower()).strip('-')[:60]}-{key}"
        p = Posting(url, title, company, location, text, live="unknown", reason="pasted job ad")
    else:
        p = fetch(url, channel(cfg))
        if accounts.banned(url) and not text:
            raise ValueError(f"{accounts.banned(url)}'s terms ban automated tools, so Job Hunter doesn't read its ads. Use the "
                             "Paste job description tab with the ad's title and text (you can keep the link).")
        if "bot check" in p.reason and not text:
            raise ValueError(f"{p.reason[:1].upper()}{p.reason[1:]}. Open the link in your browser, then use the "
                             "Paste job description tab with the ad's title and text (you can keep the link).")
        if text:
            p.text, p.live, p.reason = text, "unknown", "pasted job ad"
    p.title, p.company, p.location = title or p.title, company or p.company, location or p.location
    if p.live == "closed":
        raise ValueError(f"The posting looks closed ({p.reason}).")
    if not p.text.strip():
        raise ValueError("Couldn't read the job ad from that link. Paste the ad's text into the box and try again.")
    try:
        row = _add_posting(cfg, tracker, p, quiet=True)
    except SystemExit as ex:  # the CLI's way of reporting a problem, such as a missing title or a blacklisted company
        raise ValueError(str(ex))
    return {"id": row["id"], "title": row["title"], "company": row["company"], "region": row["region"]}


def quick_tailor(cfg, tracker, row) -> dict:
    from . import quicktailor
    from .__main__ import channel, job_dir
    result = quicktailor.build(cfg, tracker, row, job_dir, channel(cfg))
    return {"message": f"Quick-tailored CV ready: ATS {result['score']}/100, {result['pages']} pages. "
                       f"{len(result['terms'])} of the ad's keywords guided the order."}


def cover_get(cfg, row) -> dict:
    """The job's saved cover letter for the editor, and its text for pasting into a form."""
    root = cfg["_root"]
    folder = _folder(root, row)
    letter = coverletter.load(folder)
    if not letter:
        return {"letter": None}
    master = _load_master(root)
    try:
        text = coverletter.to_text(coverletter.clean(letter), master, header=False)
    except ValueError:
        text = ""
    return {"letter": {**letter, "paragraphs": "\n\n".join(str(p) for p in letter.get("paragraphs") or [])}, "text": text}


def cover_draft(cfg, row) -> dict:
    """A first draft from the master CV only: nothing is invented, so the candidate edits it into shape."""
    letter = coverletter.draft(_load_master(cfg["_root"]), row, (cfg.get("search") or {}).get("skills") or [])
    return {"letter": {**letter, "paragraphs": "\n\n".join(letter["paragraphs"])}}


def cover_save(cfg, tracker, row, letter: dict) -> dict:
    """Save the edited letter as cover.yaml, build PDF / DOCX / text, and link the PDF to the job."""
    from .__main__ import channel, job_dir
    root = cfg["_root"]
    if not isinstance(letter, dict):
        raise ValueError("No letter to save.")
    master = _load_master(root)
    folder = _folder(root, row) or job_dir(cfg, row)
    try:
        result = coverletter.build(letter, master, folder, channel(cfg))
    except PermissionError:
        raise ValueError("Couldn't write the cover letter files. Close the PDF or Word file if it's open, then save again.")
    tracker.link_cover(row["id"], str(result["pdf"].resolve().relative_to(root.resolve())))
    return {"message": f"Cover letter saved: {result['pdf'].name} ({result['words']} words). PDF, Word and text files are ready.",
            "text": coverletter.to_text(coverletter.clean(letter), master, header=False)}


def self_apply_start(cfg, tracker, row, applying) -> dict:
    """Open the job's form with its tailored CV (else the master CV), and the cover letter if one was built."""
    from .__main__ import job_dir
    root = cfg["_root"]
    paths = _paths(root, row)
    cv = paths["cv"] or _inside(root, (cfg.get("profile") or {}).get("resume"))
    return applying.start(tracker, row, _folder(root, row) or job_dir(cfg, row), cv, paths["cover"])


def _load_master(root: Path) -> dict:
    return cvbuild.load(root / "cv.yaml") if (root / "cv.yaml").is_file() else {}


def _profile_gaps(root: Path) -> str:
    """The 'Gaps to be honest about' section of profile.md, so the dashboard can warn before they go in the CV."""
    path = root / "profile.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    m = re.search(r"^## Gaps to be honest about\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).lower() if m else ""


def add_cv_skill(cfg, group: str, skill: str) -> dict:
    """Add a skill the candidate confirmed to the master CV, then rebuild the master PDF so the gap clears."""
    root = cfg["_root"]
    backups = root / "data" / "cv-backups"
    if not cvbuild.add_skill(root / "cv.yaml", group, skill, backups):
        return {"added": False, "message": f"{skill} is already in {group}"}
    resume = _inside(root, (cfg.get("profile") or {}).get("resume"))
    if not resume or resume.suffix.lower() != ".pdf":
        return {"added": True, "message": f"Added {skill} to cv.yaml. Run `hunter cv build` to make the PDF."}
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(resume, backups / f"{resume.stem}_{stamp}{resume.suffix}")
        channel = (cfg.get("browser") or {}).get("channel", "")
        cvbuild.to_pdf(cvbuild.render_cv(_load_master(root)), resume, channel)
        result = atscheck.check(resume)
    except Exception as ex:
        return {"added": True, "message": f"Added {skill} to cv.yaml, but the PDF was not rebuilt ({ex}). "
                                          "Close the PDF if it's open, then run `hunter cv build`."}
    too_long = f" It is now {result.pages} pages: consider trimming it." if result.pages > 2 else ""
    return {"added": True, "message": f"Added {skill}. Master CV rebuilt: ATS {result.score}/100, {result.pages} pages.{too_long}"}


def make_handler(cfg, tracker, token):
    root = cfg["_root"]
    applying = selfapply.SelfApply(cfg)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the terminal quiet
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", filename=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, default=str)
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if filename:  # PDFs open in the browser; Word and text files download under their real name
                kind = "inline" if filename.lower().endswith(".pdf") else "attachment"
                self.send_header("Content-Disposition", f'{kind}; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):  # blocks DNS-rebinding pages from talking to the server
            return (self.headers.get("Host") or "").rsplit(":", 1)[0] in HOSTS

        def _row(self, q):
            rows = tracker.db.execute("SELECT * FROM jobs WHERE id=?", ((q.get("id") or [""])[0],)).fetchall()
            return rows[0] if rows else None

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path == "/" and q.get("state"):  # Google's answer to Connect Gmail; its state must be the one made here
                try:
                    mailbox.finish(root, q["state"][0], (q.get("code") or [""])[0], (q.get("error") or [""])[0])
                    mailbox.start_check(cfg)
                    where = "/#mail"
                except (ValueError, OSError) as ex:  # includes no connection
                    where = "/#mail-error=" + quote(str(ex)[:300] if isinstance(ex, ValueError) else "Couldn't reach Google. Try again.")
                self.send_response(302)
                self.send_header("Location", where)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if url.path == "/api/assessments":
                return self._send(200, assessments.screen(tracker))
            if url.path == "/api/mail":
                return self._send(200, mailbox.screen(root, tracker))
            if url.path == "/":
                return self._send(200, PAGE.read_text(encoding="utf-8").replace("__TOKEN__", token),
                                  "text/html; charset=utf-8")
            if url.path == "/api/data":
                return self._send(200, _data(cfg, tracker))
            if url.path == "/api/tex":  # LaTeX of the tailored CV for a job, or of the master CV
                row = self._row(q) if q.get("id") else None
                folder = row and _folder(root, row)
                src = folder / "cv.yaml" if folder and (folder / "cv.yaml").is_file() else root / "cv.yaml"
                d = cvbuild.load(src)
                role = (d.get("headline") or "CV").split("|")[0].strip()
                name = re.sub(r"\W+", "_", f"{d['name']} {role} CV").strip("_") + ".tex"
                return self._send(200, {"name": name, "tailored": src.parent != root,
                                        "tex": render_tex(d, str(src.relative_to(root)))})
            if url.path in ("/api/doc", "/api/file"):
                row = self._row(q)
                kind = (q.get("kind") or [""])[0]
                p = row and _paths(root, row).get(kind)
                if not p:
                    return self._send(404, {"error": "not found"})
                if url.path == "/api/doc":
                    return self._send(200, p.read_text(encoding="utf-8", errors="replace"),
                                      "text/plain; charset=utf-8")
                ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                return self._send(200, p.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""),
                                  re.sub(r'[^\w.-]', "_", p.name))
            if url.path == "/api/my-answers":
                return self._send(200, myanswers.screen(root))
            if url.path == "/api/apply":
                return self._send(200, applying.current.snapshot() if applying.current else {"state": "none"})
            if url.path == "/api/apply-shot":
                now = applying.current
                if not now or not now.shot or (q.get("code") or [""])[0] != now.code:
                    return self._send(404, {"error": "not found"})
                return self._send(200, now.shot, "image/jpeg")
            if url.path == "/api/by-hand":
                row = self._row(q)
                try:
                    return self._send(200, by_hand(cfg, row)) if row else self._send(404, {"error": "unknown job"})
                except ValueError as ex:
                    return self._send(400, {"error": str(ex)})
            if url.path == "/api/cover":
                row = self._row(q)
                return self._send(200, cover_get(cfg, row)) if row else self._send(404, {"error": "not found"})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Token") != token:
                # Read what was sent first: closing with it unread makes Windows drop the answer.
                self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1 << 20))
                return self._send(403, {"error": "forbidden"})
            path = urlparse(self.path).path
            if path not in ("/api/status", "/api/cv-skill", "/api/add", "/api/tailor", "/api/site-add", "/api/site-remove",
                            "/api/region-add", "/api/region-remove", "/api/cover", "/api/cover-draft",
                            "/api/apply-start", "/api/apply-do", "/api/my-answers", "/api/account",
                            "/api/mail-connect", "/api/mail-check", "/api/mail-off", "/api/mail-done", "/api/assessment"):
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json"})
            if path == "/api/cv-skill":
                skill = " ".join(str(body.get("skill") or "").split())
                if not skill or len(skill) > 60:
                    return self._send(400, {"error": "Enter a skill of up to 60 characters"})
                try:
                    return self._send(200, add_cv_skill(cfg, str(body.get("group") or ""), skill))
                except (ValueError, OSError) as ex:
                    return self._send(400, {"error": str(ex)})
            try:
                if path == "/api/add":
                    return self._send(200, add_job(cfg, tracker, body))
                if path in ("/api/site-add", "/api/site-remove", "/api/region-add", "/api/region-remove"):
                    from . import sites
                    if path == "/api/region-add":
                        sites.add_region(root, str(body.get("name") or ""))
                    elif path == "/api/region-remove":
                        if len(cfg["search"].get("regions") or []) <= 1:
                            raise ValueError("Keep at least one region.")
                        sites.remove_region(root, str(body.get("name") or ""))
                    elif path == "/api/site-add":
                        sites.add(root, str(body.get("name") or ""), str(body.get("url") or ""), str(body.get("kind") or ""),
                                  str(body.get("region") or ""), bool(body.get("alerts")))
                    else:
                        sites.remove(root, str(body.get("url") or ""))
                    fresh = sites.fresh_config(cfg)
                    cfg.clear()
                    cfg.update(fresh)
                    return self._send(200, {"ok": True})
                if path == "/api/apply-do":
                    action, now = str(body.get("action") or ""), applying.get(str(body.get("code") or ""))
                    if action not in selfapply.BUSY:
                        raise ValueError("Unknown step.")
                    args = {"review": str(body.get("review") or "")} if action == "send" else \
                        {"url": str(body.get("url") or "")} if action == "open" else \
                        {"text": str(body.get("text") or "")[:40]} if action == "code" else \
                        {"values": body.get("values") if isinstance(body.get("values"), dict) else {},
                         "remember": body.get("remember") if isinstance(body.get("remember"), list) else []} if action in ("fill", "next", "review") else {}
                    now.do(action, **args)
                    return self._send(200, now.snapshot())
                if path == "/api/assessment":
                    given = {k: str(body.get(k) or "") for k in ("id", "action", "due", "result", "company", "type", "job", "title")}
                    if given["action"] == "add":
                        assessments.add(tracker, given["company"], given["type"], given["due"], given["job"], given["title"])
                    else:
                        assessments.mark(tracker, given["id"], given["action"], given["due"], given["result"])
                    return self._send(200, assessments.screen(tracker))
                if path == "/api/mail-connect":
                    back = f"http://127.0.0.1:{self.server.server_port}/"
                    return self._send(200, {"url": mailbox.begin(str(body.get("client_id") or ""), str(body.get("client_secret") or ""), back)})
                if path == "/api/mail-check":
                    mailbox.start_check(cfg)
                    return self._send(200, mailbox.screen(root, tracker))
                if path == "/api/mail-off":
                    mailbox.disconnect(root, tracker)
                    return self._send(200, mailbox.screen(root, tracker))
                if path == "/api/mail-done":
                    mailbox.settle(tracker, *(str(body.get(k) or "") for k in ("id", "job", "status")))
                    return self._send(200, mailbox.screen(root, tracker))
                if path == "/api/account":
                    url = str(body.get("url") or "")
                    if url not in {s["url"] for s in _career_sites(cfg)}:
                        raise ValueError("That site isn't in your list any more.")
                    return self._send(200, accounts.save(root, url, body))
                if path == "/api/my-answers":
                    myanswers.save(root, body)
                    return self._send(200, myanswers.screen(root))
                if path == "/api/apply-start":
                    row = self._row({"id": [str(body.get("id", ""))]})
                    if not row:
                        return self._send(400, {"error": "unknown job"})
                    return self._send(200, self_apply_start(cfg, tracker, row, applying))
                if path == "/api/tailor":
                    row = self._row({"id": [str(body.get("id", ""))]})
                    if not row:
                        return self._send(400, {"error": "unknown job"})
                    return self._send(200, quick_tailor(cfg, tracker, row))
                if path in ("/api/cover", "/api/cover-draft"):
                    row = self._row({"id": [str(body.get("id", ""))]})
                    if not row:
                        return self._send(400, {"error": "unknown job"})
                    if path == "/api/cover-draft":
                        return self._send(200, cover_draft(cfg, row))
                    return self._send(200, cover_save(cfg, tracker, row, body.get("letter")))
            except (ValueError, OSError) as ex:
                return self._send(400, {"error": str(ex)})
            row = self._row({"id": [str(body.get("id", ""))]})
            status = body.get("status")
            if not row or status not in STATUSES:
                return self._send(400, {"error": "unknown job or status"})
            tracker.set_status(row["id"], status, str(body.get("note") or "").strip()[:500])
            self._send(200, {"ok": True})

    return Handler


def serve(cfg, tracker, port=8765, open_browser=True):
    token = secrets.token_urlsafe(24)
    handler = make_handler(cfg, tracker, token)
    for p in range(port, port + 20):  # next free port if this one is taken
        try:
            server = HTTPServer(("127.0.0.1", p), handler)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"No free port between {port} and {port + 19}")
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Dashboard: {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    stop = threading.Event()
    threading.Thread(target=mailbox.watch, args=(cfg, stop), daemon=True).start()
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
