"""Quick tailor: a CV for one job made by reordering the master CV, with no rewording and nothing added.

Within each role, the bullets that mention the most of the ad's keywords move to the top; projects, core
competencies and each skills group are ordered the same way. Recruiters read the top of each section first, so
the most relevant evidence gets seen. It can't add the ad's wording: full tailoring is `/job-hunter tailor <id>`
in Claude Code.
"""
import copy
import re
from pathlib import Path

import yaml

from . import atscheck, cvbuild

MARK = "# Quick tailor:"


def job_terms(jd_text: str, extra=()) -> list:
    """Keywords from the ATS vocabulary (plus your search skills) that the ad mentions."""
    ad = atscheck.norm(jd_text)
    terms = dict.fromkeys([t.lower() for t in extra] + atscheck.TERMS)
    return [t for t in terms if atscheck.has_term(t, ad)]


def _hits(text: str, terms: list) -> int:
    t = atscheck.norm(text)
    return sum(atscheck.has_term(term, t) for term in terms)


def _ranked(items: list, terms: list, text=str) -> list:
    """Most keyword hits first; ties keep their original order."""
    return sorted(items, key=lambda item: -_hits(text(item), terms))


def tailor(master: dict, jd_text: str, extra_terms=()) -> tuple:
    """Returns (the reordered CV data, the ad's keywords it used)."""
    terms = job_terms(jd_text, extra_terms)
    cv = copy.deepcopy(master)
    for job in cv.get("experience") or []:
        job["bullets"] = _ranked(job.get("bullets") or [], terms)
    if cv.get("projects"):
        cv["projects"] = _ranked(cv["projects"], terms,
                                 lambda p: " ".join([str(p.get("name", "")), str(p.get("tech", ""))] + list(p.get("bullets") or [])))
    if cv.get("competencies"):
        cv["competencies"] = _ranked(cv["competencies"], terms)
    for group, values in (cv.get("skills") or {}).items():
        cv["skills"][group] = _ranked(values or [], terms)
    return cv, terms


def build(cfg: dict, tracker, row, job_dir, channel: str = "") -> dict:
    """Write applications/<id>/cv.yaml and its PDF, fact-check it and link it to the job."""
    root = cfg["_root"]
    if not row["description"]:
        raise ValueError("This job has no job description yet, so there's nothing to tailor to.")
    folder = job_dir(cfg, row)
    data_path = folder / "cv.yaml"
    if data_path.exists() and not data_path.read_text(encoding="utf-8").startswith(MARK):
        raise ValueError("This job already has a tailored CV made with Claude; quick tailor won't overwrite it.")
    master = cvbuild.load(root / "cv.yaml")
    data, terms = tailor(master, row["description"], (cfg.get("search") or {}).get("skills") or [])
    problems = cvbuild.fact_check(data, master)
    if problems:  # reordering can't add facts, so this would be a bug
        raise ValueError("Fact check failed: " + "; ".join(problems))
    header = (f"{MARK} reordered from your master CV for {row['title']} @ {row['company']}. Nothing reworded or added.\n"
              f"# Edit it, or run `/job-hunter tailor {row['id'][:8]}` in Claude Code for full tailoring.\n")
    data_path.write_text(header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")
    name = re.sub(r"\W+", "_", data["name"]).strip("_")
    role = re.sub(r"\W+", "_", (data.get("headline") or "CV").split("|")[0].strip()).strip("_")
    out = folder / f"{name}_{role}_CV.pdf"
    cvbuild.to_pdf(cvbuild.render_cv(data), out, channel)
    result = atscheck.check(out)
    tracker.link_cv(row["id"], str(Path(out).relative_to(root)))
    return {"pdf": str(out.relative_to(root)), "score": result.score, "pages": result.pages, "terms": terms}
