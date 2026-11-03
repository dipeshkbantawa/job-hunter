"""Your career-site profile, ready to reuse: the same details from cv.yaml for every site.

`hunter profile-kit` writes data/profile-kit.html, a page with a copy button for every field. `hunter update-cv` uses the
same entries to fill the form that's open on a site, after you click its Add or Edit button. You still check and save.
"""
import html
import re
import webbrowser
from pathlib import Path

from . import cvbuild


def _plain(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("**", "")).strip()


def basics(cfg: dict) -> dict:
    """Details for contact fields: cv.yaml wins over config.yaml, which only adds what the CV doesn't have."""
    values = dict(cfg.get("profile") or {})
    path = cfg["_root"] / "cv.yaml"
    if not path.is_file():
        return values
    cv = cvbuild.load(path)
    parts = str(cv.get("name") or "").split()
    if parts:
        values.update(full_name=" ".join(parts), first_name=parts[0], last_name=parts[-1])
    for key in ("email", "phone"):
        if cv.get(key):
            values[key] = str(cv[key])
    for key in ("linkedin", "github", "website"):
        if cv.get(key):
            values[key] = "https://" + re.sub(r"^https?://", "", str(cv[key]))
    if cv.get("location"):
        values["location"] = re.sub(r"\s*\(.*\)", "", str(cv["location"]))
    jobs = cv.get("experience") or []
    if jobs:
        values.update(current_title=jobs[0].get("title", ""), current_company=jobs[0].get("company", ""))
    years = re.search(r"(\d+)\+?\s+years", _plain(cv.get("summary")))
    if years:
        values["years_experience"] = years.group(1)
    return values


def sections(cv: dict) -> list:
    """One entry per thing a profile form asks for. `fields` go into forms; every field can also be copied."""
    entries = []
    for job in cv.get("experience") or []:
        entries.append({"kind": "experience", "label": f"{job.get('title')} at {job.get('company')}", "fields": {
            "title": job.get("title", ""), "company": job.get("company", ""), "location": job.get("location", ""),
            "start": str(job.get("start", "")), "end": str(job.get("end", "")),
            "description": "\n".join("- " + _plain(b) for b in job.get("bullets") or [])}})
    for school in cv.get("education") or []:
        entries.append({"kind": "education", "label": f"{school.get('degree')}", "fields": {
            "degree": school.get("degree", ""), "school": school.get("school", ""), "start": str(school.get("start", "")),
            "end": str(school.get("end", "")), "description": _plain(school.get("details"))}})
    for cert in cv.get("certifications") or []:
        entries.append({"kind": "certification", "label": _plain(cert), "fields": {"name": _plain(cert)}})
    return entries


def _copy_row(label: str, value: str) -> str:
    if not value:
        return ""
    return (f'<div class="row"><div class="label">{html.escape(label)}</div><pre>{html.escape(value)}</pre>'
            '<button type="button" onclick="copy(this)">Copy</button></div>')


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Profile Kit</title><style>
:root{color-scheme:light dark;--bg:#f6f7f9;--panel:#fff;--line:#e3e6ea;--text:#1d2329;--muted:#5f6b76;--accent:#0b62d6}
@media (prefers-color-scheme:dark){:root{--bg:#0f1317;--panel:#171c21;--line:#2a3138;--text:#e4e8ec;--muted:#98a3ad;--accent:#5aa2ff}}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,Segoe UI,sans-serif}
main{max-width:860px;margin:auto;padding:20px 16px 60px}h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:26px 0 8px}
p{color:var(--muted);margin:0 0 14px}nav{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px}a{color:var(--accent)}
details,.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:10px 14px}
summary{cursor:pointer;font-weight:600}.row{display:grid;grid-template-columns:120px minmax(0,1fr) auto;gap:10px;align-items:start;padding:7px 0;border-top:1px solid var(--line)}
.row:first-child{border-top:0}.label{color:var(--muted);font-size:13px}pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
button{font:inherit;font-size:13px;padding:3px 10px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:inherit;cursor:pointer}
button:hover{border-color:var(--accent)}@media (max-width:560px){.row{grid-template-columns:1fr auto}.label{grid-column:1/-1}}
</style></head><body><main><h1>Profile Kit</h1>
<p>Copy these into any career site. Everything comes from your master CV; rebuild with <code>hunter profile-kit</code> after changing it.</p>
__BODY__</main><script>
async function copy(b){const t=b.previousElementSibling.textContent;
try{await navigator.clipboard.writeText(t)}catch(e){const a=document.createElement('textarea');a.value=t;document.body.append(a);a.select();document.execCommand('copy');a.remove()}
b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1200)}
</script></body></html>"""


def write_kit(cfg: dict, open_page: bool = True) -> Path:
    path = cfg["_root"] / "cv.yaml"
    if not path.is_file():
        raise SystemExit("No cv.yaml yet. Copy cv.example.yaml to cv.yaml first.")
    cv = cvbuild.load(path)
    who = basics(cfg)
    contact = [("Full name", who.get("full_name")), ("Email", who.get("email")), ("Phone", who.get("phone")),
               ("Location", who.get("location")), ("LinkedIn", who.get("linkedin")), ("GitHub", who.get("github")),
               ("Current title", who.get("current_title")), ("Current company", who.get("current_company"))]
    body = ['<nav>' + "".join(f'<a href="{html.escape(s["url"], quote=True)}" target="_blank" rel="noopener">{html.escape(s["name"])}</a>'
                              for s in cfg.get("career_sites") or []) + "</nav>"]
    body += ['<h2>Basic info</h2><div class="card">', *[_copy_row(k, str(v or "")) for k, v in contact], "</div>"]
    body += ['<h2>Headline and summary</h2><div class="card">', _copy_row("Headline", _plain(cv.get("headline"))),
             _copy_row("Summary", _plain(cv.get("summary"))), "</div>"]
    titles = {"experience": "Experience", "education": "Qualifications", "certification": "Licences and certificates"}
    entries = sections(cv)
    for kind, title in titles.items():
        items = [e for e in entries if e["kind"] == kind]
        if not items:
            continue
        body.append(f"<h2>{title}</h2>")
        if kind == "certification":
            body += ['<div class="card">', *[_copy_row("Name", e["fields"]["name"]) for e in items], "</div>"]
            continue
        for e in items:
            rows = "".join(_copy_row(k.capitalize(), str(v)) for k, v in e["fields"].items())
            body.append(f"<details><summary>{html.escape(e['label'])}</summary>{rows}</details>")
    groups = cv.get("skills") or {}
    all_skills = ", ".join(_plain(s) for values in groups.values() for s in values or [])
    body += ['<h2>Skills</h2><div class="card">', _copy_row("All skills", all_skills),
             *[_copy_row(g, ", ".join(_plain(s) for s in values or [])) for g, values in groups.items()], "</div>"]
    out = cfg["_root"] / "data" / "profile-kit.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.replace("__BODY__", "\n".join(body)), encoding="utf-8")
    if open_page:
        webbrowser.open(out.as_uri())
    return out
