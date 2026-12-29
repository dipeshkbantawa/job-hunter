"""Career sites you add or remove from the dashboard, kept in data/sites.yaml and merged over config.yaml.

config.yaml stays as you wrote it. Added sites join `company_careers` (searched), `watch` (alerts) or `career_sites`
(your profile sites); removed ones are filtered out of all three. Oracle careers portals (addresses containing
/hcmUI/CandidateExperience/.../sites/<site>) are read through their job list, like e& and du.
"""
import copy
import re
from pathlib import Path

import yaml

from . import files
from .accounts import banned
from .links import region as region_info

TITLE_MATCH = (r"network|infrastructure|system|security|cyber|support|\bIT\b|cloud|technical|technician|\bnoc\b|\bsoc\b"
               r"|administrator|engineer|microsoft|incident|service desk|manager")
TITLE_EXCLUDE = r"UAE national|emirati|graduate|internship|\bintern\b"
ORACLE = re.compile(r"^(https://[^/]+)/hcmUI/CandidateExperience/[^/]+/sites/([^/?#]+)", re.I)


def _path(root: Path) -> Path:
    return Path(root) / "data" / "sites.yaml"


def load(root: Path) -> dict:
    path = _path(root)
    data = yaml.safe_load(files.read_text(path)) if path.exists() else None
    data = data or {}
    return {k: list(data.get(k) or []) for k in ("added", "removed", "regions_added", "regions_removed")}


def _save(root: Path, data: dict):
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Career sites added or removed in the dashboard. config.yaml is not changed.\n"
                    + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _urls(entry: dict) -> set:
    return {u for u in [entry.get("url"), entry.get("oracle_url")] + list(entry.get("pages") or []) if u}


def apply(cfg: dict):
    """Merge data/sites.yaml into the loaded config, in place."""
    extra = load(cfg["_root"])
    removed = set(extra["removed"])
    search = cfg.setdefault("search", {})
    if extra["regions_added"] or extra["regions_removed"]:
        gone = {_key(r) for r in extra["regions_removed"]}
        regions = [r for r in search.get("regions") or ["Remote"] if _key(r) not in gone]
        for r in extra["regions_added"]:
            if _key(r) not in {_key(x) for x in regions}:
                regions.append(r)
        search["regions"] = regions
    if cfg.get("watch") is None:
        cfg["watch"] = {}
    watch = cfg["watch"]
    for site in extra["added"]:
        if site["kind"] == "Job site":
            cfg.setdefault("career_sites", []).append({"name": site["name"], "url": site["url"]})
            continue
        page = {"name": site["name"], "url": site["url"]}
        portal = ORACLE.match(site["url"])
        if portal:
            page.update(oracle_url=portal[1], oracle_site=portal[2])
        cfg.setdefault("company_careers", {}).setdefault(site.get("region") or "Remote", []).append(page)
        if site.get("alerts"):
            entry = {"name": site["name"]}
            if portal:
                entry.update(oracle_url=portal[1], oracle_site=portal[2], match=TITLE_MATCH, exclude=TITLE_EXCLUDE)
            else:
                entry["pages"] = [site["url"]]
            watch.setdefault("employers", []).append(entry)
    if not removed:
        return
    cfg["career_sites"] = [s for s in cfg.get("career_sites") or [] if s.get("url") not in removed]
    gone_portals = set()
    for region, pages in list((cfg.get("company_careers") or {}).items()):
        kept = []
        for page in pages or []:
            if _urls(page) & removed:
                gone_portals |= {page.get("oracle_url")} - {None}
            else:
                kept.append(page)
        cfg["company_careers"][region] = kept
    watch["employers"] = [e for e in watch.get("employers") or []
                          if not (_urls(e) & removed or e.get("oracle_url") in gone_portals)]


def add(root: Path, name: str, url: str, kind: str, region: str = "", alerts: bool = False) -> dict:
    name, url = " ".join(name.split()), url.strip()
    if not name or len(name) > 80:
        raise ValueError("Give the site a name (up to 80 characters).")
    if not re.match(r"https?://\S+$", url):
        raise ValueError("The address must start with https://")
    if kind not in ("Employer", "Job site"):
        raise ValueError("Choose Employer or Job site.")
    if kind == "Employer" and banned(url):
        raise ValueError(f"{banned(url)}'s terms ban automated tools, so it can't be checked for new jobs. Add it as a Job site instead.")
    data = load(root)
    if any(s["url"] == url for s in data["added"]):
        raise ValueError("That site is already in your list.")
    data["removed"] = [u for u in data["removed"] if u != url]
    site = {"name": name, "url": url, "kind": kind}
    if kind == "Employer":
        site.update(region=region or "Remote", alerts=bool(alerts))
    data["added"].append(site)
    _save(root, data)
    return site


def remove(root: Path, url: str):
    data = load(root)
    before = len(data["added"])
    data["added"] = [s for s in data["added"] if s["url"] != url]
    if len(data["added"]) == before and url not in data["removed"]:
        data["removed"].append(url)  # a site from config.yaml: hide it rather than edit your config
    _save(root, data)


def _key(name: str) -> str:
    """'Dubai', 'UAE' and 'Dubai / UAE' are the same region."""
    return region_info(str(name))["label"].strip().lower()


def add_region(root: Path, name: str):
    name = " ".join(str(name).split())
    if not name or len(name) > 40 or not re.fullmatch(r"[\w .,&/()'-]+", name):
        raise ValueError("Give the region a name of up to 40 letters, such as Canada or Qatar.")
    data = load(root)
    data["regions_removed"] = [r for r in data["regions_removed"] if _key(r) != _key(name)]
    if _key(name) not in {_key(r) for r in data["regions_added"]}:
        data["regions_added"].append(name)
    _save(root, data)


def remove_region(root: Path, label: str):
    data = load(root)
    data["regions_added"] = [r for r in data["regions_added"] if _key(r) != _key(label)]
    if _key(label) not in {_key(r) for r in data["regions_removed"]}:
        data["regions_removed"].append(label)
    _save(root, data)


def added_urls(root: Path) -> set:
    return {s["url"] for s in load(root)["added"]}


def fresh_config(cfg: dict) -> dict:
    """config.yaml reloaded from disk with data/sites.yaml merged, for a server that keeps its config in memory."""
    root = cfg["_root"]
    base = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}
    base.setdefault("profile", {})
    base.setdefault("search", {})
    base["_root"] = root
    apply(base)
    return copy.deepcopy(base)
