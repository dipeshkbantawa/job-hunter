"""Cover letters per job: a quick draft from the master CV, the fact check, and PDF / DOCX / text exports.

The letter's data lives in applications/<id>-<slug>/cover.yaml (company, role, recipient, greeting, paragraphs,
closing), written by the dashboard editor or by `/job-hunter cover <id>` in Claude Code. A paragraph whose lines
start with "- " is a bullet list. Building writes <Name>_Cover_Letter_<Company>.pdf/.docx/.txt next to it, ready
to attach to an application form, and links the PDF to the job.

The quick draft adds nothing: it quotes the CV bullets that best match the ad's keywords and lists the ad's
keywords the CV already has. Rewording it in the ad's language is `/job-hunter cover <id>` in Claude Code.
"""
import re
from datetime import date
from pathlib import Path

import yaml

from . import atscheck, cvbuild
from .quicktailor import _hits, job_terms

FIELDS = ("company", "role", "recipient", "greeting", "paragraphs", "closing")
HOME = ("Remote", "Nepal")  # regions that need no move (profile.md: remote work from Nepal)


def _plain(text) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or "")).strip()


def _company(name: str) -> str:
    name = (name or "").strip()
    return name.title() if name.islower() else name


def draft(master: dict, row, extra_terms=()) -> dict:
    """A starting letter for one job built only from master CV text. Edit it before sending."""
    ad = row["description"] or ""
    if not ad.strip():
        raise ValueError("This job has no job description yet, so there's nothing to write the letter to.")
    terms = job_terms(ad, extra_terms)
    company, role = _company(row["company"]), (row["title"] or "").strip()
    paras = []

    summary = _plain(master.get("summary"))
    first = re.split(r"(?<=[.!?])\s+", summary)[0] if summary else ""
    if first and not re.match(r"(I|My)\b", first):
        first = "I am " + ("an " if first[:1].lower() in "aeiou" else "a ") + first[:1].lower() + first[1:]
    paras.append(f"I am applying for the {role} role at {company}." + (f" {first}" if first else ""))

    # the CV bullets with the most of the ad's keywords, quoted as they are, newest job first on ties
    sources = [(job.get("bullets"), f"{job.get('title')}, {(job.get('company') or '').split(' for ')[0]}")
               for job in master.get("experience") or []]
    sources += [(pr.get("bullets"), f"project: {pr.get('name')}") for pr in master.get("projects") or []]
    scored = []
    for order, (bullets, where_from) in enumerate(sources):
        for b in bullets or []:
            hits = _hits(_plain(b), terms)
            if hits:
                scored.append((-hits, order, _plain(b), where_from))
    scored.sort(key=lambda x: (x[0], x[1]))
    if scored:
        lines = [f"- {bullet.rstrip('.')} ({where_from})" for _, _, bullet, where_from in scored[:4]]
        paras.append("The parts of my experience closest to what your ad asks for:\n" + "\n".join(lines))

    have = [t for t, _, ok in atscheck.keyword_gap(cvbuild.flatten(master), [ad], extra_terms) if ok]
    shown = [t for t in have if not any(t in _plain(s[2]).lower() for s in scored[:4])][:8]
    if shown:
        paras.append("Other skills your ad mentions that are on my CV: " + ", ".join(_label(t) for t in shown) + ".")

    where = master.get("location") or ""
    reg = row["region"] or ""
    if reg and reg not in HOME and where:
        paras.append(f"I am based in {where} and would relocate to {reg} with visa sponsorship.")
    elif reg == "Remote" and where:
        paras.append(f"I am based in {where} and work remotely.")
    paras.append("I would welcome a conversation about the role and how I can help your team.")
    return {"company": company, "role": role, "recipient": "Hiring Manager", "greeting": "Dear Hiring Manager,",
            "paragraphs": paras, "closing": "Kind regards,"}


_UPPER = re.compile(r"^(sql|gcp|aws|siem|soc|sso|saml|mfa|sla|edr|itil|vpn|dns|dhcp|lan|wan|vlan|bgp|ospf|mpls|json|"
                    r"spf|dkim|dmarc|ccna|ceh|mcsa|sccm|gdpr|api|ftth|gpon|vpls|nas|erp|hr|it)$")
_EXACT = {"saas": "SaaS", "ci/cd": "CI/CD", "powershell": "PowerShell", "microsoft 365": "Microsoft 365",
          "entra id": "Entra ID", "exchange online": "Exchange Online", "active directory": "Active Directory",
          "iso 27001": "ISO 27001", "soc 2": "SOC 2", "macos": "macOS", "ios": "iOS", "mysql": "MySQL",
          "mariadb": "MariaDB", "github": "GitHub", "gitlab": "GitLab", "javascript": "JavaScript"}


def _label(term: str) -> str:
    if term in _EXACT:
        return _EXACT[term]
    if _UPPER.match(term):
        return term.upper()
    return term[:1].upper() + term[1:]


def clean(d: dict) -> dict:
    """Keep the known fields as plain strings; drop empty paragraphs."""
    out = {k: str(d.get(k) or "").strip() for k in FIELDS if k != "paragraphs"}
    paras = d.get("paragraphs") or []
    if isinstance(paras, str):
        paras = re.split(r"\n\s*\n", paras)
    out["paragraphs"] = [re.sub(r"[ \t]+\n", "\n", str(p)).strip() for p in paras if str(p).strip()]
    if not out["paragraphs"]:
        raise ValueError("The letter has no text.")
    return {"company": out["company"], "role": out["role"], "recipient": out["recipient"],
            "greeting": out["greeting"] or "Dear Hiring Manager,", "paragraphs": out["paragraphs"],
            "closing": out["closing"] or "Kind regards,"}


def fact_check(letter: dict, master: dict) -> list:
    """Numbers in the letter's text that the master CV doesn't have. Years and numbers in the role's title (such as
    "Tier 3") are fine; "15 years" is not, unless the CV says so."""
    allowed = cvbuild._numbers(cvbuild.flatten(master)) | cvbuild._numbers(f"{letter.get('role')} {letter.get('company')}")
    extra = sorted(cvbuild._numbers(cvbuild.flatten(letter.get("paragraphs"))) - allowed)
    return [n for n in extra if not re.fullmatch(r"(19|20)\d\d", n)]


def to_text(letter: dict, cv: dict, header: bool = True) -> str:
    """Plain text: the whole letter for the .txt file, or from the greeting on for pasting into a form."""
    out = []
    if header:
        out += [cv["name"], " | ".join(str(p) for p in (cv.get("location"), cv.get("email"), cv.get("phone"),
                                                        cv.get("linkedin")) if p), "",
                letter.get("date") or date.today().strftime("%d %B %Y"), ""]
        if letter.get("recipient"):
            out += [letter["recipient"], letter.get("company", ""), ""]
        out += [f"Re: {letter.get('role', '')}", ""]
    out += [letter.get("greeting") or "Dear Hiring Manager,", ""]
    for p in letter.get("paragraphs") or []:
        for kind, body in cvbuild.letter_blocks(_plain(p)):
            out += ([body] if kind == "p" else [f"- {b}" for b in body])
        out.append("")
    out += [letter.get("closing") or "Kind regards,", cv["name"]]
    return "\n".join(out).strip() + "\n"


def to_docx(letter: dict, cv: dict, out: Path) -> Path:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(11)
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Pt(54)
    name = doc.add_paragraph().add_run(cv["name"])
    name.bold, name.font.size, name.font.color.rgb = True, Pt(18), RGBColor(0x0B, 0x3D, 0x5C)
    doc.add_paragraph(" | ".join(str(p) for p in (cv.get("location"), cv.get("email"), cv.get("phone"),
                                                   cv.get("linkedin"), cv.get("github")) if p))
    doc.add_paragraph(letter.get("date") or date.today().strftime("%d %B %Y"))
    if letter.get("recipient"):
        doc.add_paragraph(f"{letter['recipient']}\n{letter.get('company', '')}")
    doc.add_paragraph().add_run(f"Re: {letter.get('role', '')}").bold = True
    doc.add_paragraph(letter.get("greeting") or "Dear Hiring Manager,")
    for p in letter.get("paragraphs") or []:
        for kind, body in cvbuild.letter_blocks(_plain(p)):
            for item in ([body] if kind == "p" else body):
                doc.add_paragraph(item, style=None if kind == "p" else "List Bullet")
    doc.add_paragraph(f"{letter.get('closing') or 'Kind regards,'}\n{cv['name']}")
    doc.save(str(out))
    return out


def file_stem(cv: dict, letter: dict) -> str:
    name = re.sub(r"\W+", "_", cv["name"]).strip("_")
    company = re.sub(r"\W+", "_", letter.get("company") or "").strip("_")
    return f"{name}_Cover_Letter" + (f"_{company}" if company else "")


def build(letter: dict, master: dict, folder: Path, channel: str = "", save_data: bool = True,
          skip_fact_check: bool = False) -> dict:
    """Write cover.yaml (unless save_data is False) and the PDF, DOCX and text files into the job's folder.
    Refuses numbers that are not in the master CV."""
    letter = clean(letter)
    extra = fact_check(letter, master)
    if extra and not skip_fact_check:
        raise ValueError(f"Fact check failed: numbers not in your master CV: {', '.join(extra)}. "
                         "Use only figures from cv.yaml, or add the fact to cv.yaml first if it is true.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if save_data:
        (folder / "cover.yaml").write_text(
            "# Cover letter for this job. Every fact must come from cv.yaml. Edit it in the dashboard, or here and run:\n"
            f"# python -m hunter cover build --data applications/{folder.name}/cover.yaml\n"
            + yaml.safe_dump(letter, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")
    stem = folder / file_stem(master, letter)
    pdf = cvbuild.to_pdf(cvbuild.render_letter(letter, master), stem.with_suffix(".pdf"), channel)
    to_docx(letter, master, stem.with_suffix(".docx"))
    stem.with_suffix(".txt").write_text(to_text(letter, master), encoding="utf-8")
    words = len(re.findall(r"\b\w[\w'-]*\b", to_text(letter, master, header=False)))
    return {"pdf": pdf, "words": words}


def load(folder: Path):
    """The job's saved letter, or None."""
    path = Path(folder) / "cover.yaml" if folder else None
    if not path or not path.is_file():
        return None
    d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {k: d.get(k) for k in FIELDS}
