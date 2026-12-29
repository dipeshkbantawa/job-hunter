"""Job sites that need an account: what each one allows, and which accounts the candidate has.

Passwords are never kept here. They belong in a password manager; Self apply's browser window remembers sign-ins by itself.
The list is data/accounts.yaml, which git ignores: {site address: {has, email, sign_in, cv_updated}}.
"""
import re
import subprocess
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import yaml

from . import files

FILE = Path("data") / "accounts.yaml"
SIGN_IN = ("Password", "Google", "LinkedIn", "Apple", "Emailed code")
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
PHONE = re.compile(r"\+?[\d ()-]{7,20}")

# Their terms ban automated tools, so nothing here opens, reads or fills them except the candidate's own browser.
BANNED = {"linkedin": "LinkedIn", "indeed": "Indeed", "glassdoor": "Glassdoor", "naukrigulf": "Naukrigulf"}
# Their rules couldn't be read or haven't been checked, so applying and profile updates there are done by hand too.
UNCHECKED = {"bayt": "Bayt", "gulftalent": "GulfTalent", "seek": "Seek", "seekpass": "SEEK Pass", "jobstreet": "JobStreet", "jobsdb": "Jobsdb",
             "kumarijob": "Kumarijob", "wellfound": "Wellfound", "wanted": "Wanted", "jobkorea": "JobKorea", "kowork": "Kowork"}


def _site(url: str, names: dict) -> str:
    host = (urlparse(url).hostname or "").lower()
    m = re.search(r"(?:^|\.)(" + "|".join(names) + r")\.[a-z.]+$", host)
    return names[m[1]] if m else ""


def banned(url: str) -> str:
    """The site's name if its terms ban automated tools, else ''."""
    return _site(url, BANNED)


def by_hand(url: str) -> str:
    """Why this site is done by hand in the candidate's own browser, or '' if the browser window here may fill it."""
    name = banned(url)
    if name:
        return f"{name}'s terms ban automated tools."
    name = _site(url, UNCHECKED)
    return f"{name}'s rules on automated tools haven't been checked." if name else ""


def load(root: Path) -> dict:
    path = Path(root) / FILE
    return (yaml.safe_load(files.read_text(path)) if path.exists() else None) or {}


def save(root: Path, url: str, body: dict) -> dict:
    """Keep one site's account. The login box takes only an email or a phone number, so a password can't end up here."""
    login, sign_in, updated = (str(body.get(k) or "").strip() for k in ("email", "sign_in", "cv_updated"))
    if login and not (EMAIL.fullmatch(login) or PHONE.fullmatch(login)):
        raise ValueError("Enter the email address or phone number you sign in with. Never put a password here.")
    if sign_in and sign_in not in SIGN_IN:
        raise ValueError("Choose how you sign in from the list.")
    if updated:
        try:
            day = date.fromisoformat(updated)
        except ValueError:
            raise ValueError("Enter the date you updated your CV as year-month-day.")
        if day > date.today():
            raise ValueError("The date you updated your CV can't be in the future.")
    data = load(root)
    if body.get("has") is True:
        data[url] = {"has": True, "email": login, "sign_in": sign_in, "cv_updated": updated}
    else:
        data.pop(url, None)
    path = Path(root) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("# Your accounts on job sites. Edit them in the dashboard: Career sites. Never put passwords here.\n"
                   + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    files.replace(tmp, path)
    return data.get(url, {})


def for_job(root: Path, sites: list, url: str) -> dict:
    """The saved account on the site this job's link is on, if there is one."""
    last = lambda u: ".".join((urlparse(u).hostname or "").split(".")[-3 if re.search(r"\.(com?|org|net|gov)\.[a-z]{2}$", urlparse(u).hostname or "") else -2:])
    saved = load(root)
    return next((saved[s["url"]] for s in sites if s["url"] in saved and last(s["url"]) and last(s["url"]) == last(url)), {})


def lock(folder: Path) -> bool:
    """Let only this Windows account, and Windows itself, open the folder that holds saved sign-ins. True once that's so."""
    import os
    if os.name != "nt":
        folder.chmod(0o700)
        return True
    quiet = {"capture_output": True, "text": True, "errors": "replace", "timeout": 120, "creationflags": subprocess.CREATE_NO_WINDOW}
    try:
        if "(I)" not in subprocess.run(["icacls", str(folder)], **quiet).stdout.replace(str(folder), ""):  # nothing inherited: done before
            return True
        sid = re.search(r"S-1-[\d-]+", subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], **quiet).stdout)
        return bool(sid) and subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", f"*{sid[0]}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                                            **quiet).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
