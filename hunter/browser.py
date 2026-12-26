"""Human-in-the-loop browser helper (Playwright).

- Uses a persistent browser profile, so you log in to LinkedIn/Indeed/etc. ONCE by hand
  and the session is reused next time.
- Autofills common application fields from your profile and attaches your CV.
- Fills long questions ("Why this company?") from the job's answers.md, drafted and reviewed beforehand.
- Lists what it left empty, so you can answer it before submitting.
- NEVER clicks Submit/Apply and never touches CAPTCHAs: you review and submit yourself.
- Stays off sites whose terms ban automated tools or haven't been checked (accounts.py): those open in your own browser.
"""
import re
import webbrowser
from pathlib import Path

from . import accounts, profilekit

FIELD_RULES = [  # first match wins, so specific rules come before generic ones
    ("first_name", r"first.?name|given.?name|\bfname\b"),
    ("last_name", r"last.?name|family.?name|surname|\blname\b"),
    ("email", r"e-?mail"),
    ("phone", r"phone|mobile|\btel\b"),
    ("linkedin", r"linked.?in"),
    ("github", r"github"),
    ("website", r"website|portfolio|personal.?(site|url)|blog"),
    ("current_company", r"current.?(company|employer)|\bemployer\b|company.?name|organi[sz]ation"),
    ("current_title", r"current.?(title|role|position)|job.?title|headline"),
    ("years_experience", r"years.?(of.?)?experience|total.?experience"),
    ("notice_period", r"notice"),
    ("salary_expectation", r"salary|compensation|\bctc\b|expected.?pay"),
    ("location", r"location|\bcity\b|where.*based|current.?address"),
    ("full_name", r"full.?name|^(?!.*\b(relatives?|spouse|father|mother|parents?|guardian|emergency|referrer)\b).*\bname\b"),
]

DESCRIBE_JS = """el => {
  const parts = [el.name, el.id, el.placeholder, el.getAttribute('aria-label'), el.getAttribute('autocomplete')];
  if (el.labels) for (const l of el.labels) parts.push(l.innerText);
  const lb = el.getAttribute('aria-labelledby');
  if (lb) lb.split(/\\s+/).forEach(id => { const n = document.getElementById(id); if (n) parts.push(n.innerText); });
  return parts.filter(Boolean).join(' | ').toLowerCase();
}"""


LABEL_JS = """el => {
  const clean = t => (t || '').replace(/\\s+/g, ' ').trim();
  if (el.labels && el.labels.length) return clean(el.labels[0].innerText);
  const prev = el.previousElementSibling || (el.parentElement && el.parentElement.previousElementSibling);
  return clean(el.getAttribute('aria-label') || (prev && prev.innerText) || el.placeholder || el.name);
}"""

WORD = re.compile(r"[a-z0-9]{3,}")
MIN_QUESTION_MATCH = 0.7   # share of a question's words that must appear in the field's label


def hand_only(url: str) -> bool:
    return bool(accounts.by_hand(url))


def parse_answers(path: Path) -> dict:
    """answers.md: each '## question' heading followed by its answer. Unfinished answers (TODO) are left out."""
    if not path or not path.exists():
        return {}
    answers = {}
    for chunk in re.split(r"^## +", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
        question, _, answer = chunk.partition("\n")
        answer = answer.strip()
        if answer and "TODO" not in answer:
            answers[question.strip()] = answer
    return answers


def match_answer(desc: str, answers: dict) -> str:
    """The question whose words best fit this field's label, or '' if none fits well enough."""
    label = set(WORD.findall(desc.lower()))
    best, best_share = "", 0
    for question in answers:
        words = set(WORD.findall(question.lower()))
        share = len(words & label) / len(words) if words else 0
        if share > best_share:
            best, best_share = question, share
    return best if best_share >= MIN_QUESTION_MATCH else ""


def letter_text(folder: Path, cv_path: Path) -> str:
    """The job's cover letter as plain text, from the greeting on, or '' if there isn't one."""
    from . import coverletter, cvbuild
    try:
        letter = coverletter.load(folder)
        return coverletter.to_text(coverletter.clean(letter), cvbuild.load(cv_path), header=False) if letter else ""
    except (ValueError, OSError, KeyError) as e:
        print(f"    ! could not read cover.yaml: {e}")
        return ""


def _profile_values(profile: dict) -> dict:
    v = {k: str(val) for k, val in profile.items() if val not in (None, "")}
    if "full_name" not in v and ("first_name" in v or "last_name" in v):
        v["full_name"] = f"{v.get('first_name', '')} {v.get('last_name', '')}".strip()
    return v


def unfilled(page) -> list:
    """Labels of visible fields still empty on the page, for the candidate to answer."""
    labels = []
    for frame in page.frames:
        try:
            fields = frame.locator("input, textarea, select").all()
        except Exception:
            continue
        for el in fields:
            try:
                kind = (el.get_attribute("type") or "text").lower()
                if kind in ("hidden", "submit", "button", "checkbox", "radio", "file", "search", "password") \
                        or not el.is_visible() or el.input_value():
                    continue
                label = el.evaluate(LABEL_JS)
                if label and label not in labels:
                    labels.append(label)
            except Exception:
                continue
    return labels


def autofill(page, profile: dict, resume: Path = None, cover: Path = None, answers: dict = None,
             letter: str = "") -> int:
    """Fill empty text fields and file inputs across all frames. Returns number of fields touched.
    `letter` goes into a cover letter text box, for forms that have a box instead of an upload."""
    values = _profile_values(profile)
    answers = dict(answers or {})
    filled = 0
    for frame in page.frames:
        try:
            fields = frame.locator("input, textarea").all()
        except Exception:
            continue
        file_inputs = []
        for el in fields:
            try:
                kind = (el.get_attribute("type") or "text").lower()
                if kind == "file":
                    file_inputs.append(el)
                    continue
                if kind in ("hidden", "submit", "button", "checkbox", "radio", "password", "search") \
                        or not el.is_visible() or not el.is_editable() or el.input_value():
                    continue
                desc = el.evaluate(DESCRIBE_JS)
                question = match_answer(desc, answers)
                if question:
                    el.fill(answers.pop(question))
                    filled += 1
                    continue
                if el.evaluate("e => e.tagName") == "TEXTAREA":  # a long question never gets a contact detail
                    if letter and re.search(r"cover.?letter|motivation", desc):
                        el.fill(letter)
                        filled += 1
                    continue
                for key, rx in FIELD_RULES:
                    if re.search(rx, desc) and key in values:
                        el.fill(values[key])
                        filled += 1
                        break
            except Exception:
                continue
        for el in file_inputs:
            try:
                desc = el.evaluate(DESCRIBE_JS)
                if cover and re.search(r"cover", desc):
                    el.set_input_files(str(cover))
                elif resume and (re.search(r"resume|\bcv\b|curriculum", desc) or len(file_inputs) == 1):
                    el.set_input_files(str(resume))
                else:
                    continue
                filled += 1
            except Exception:
                continue
    return filled


ENTRY_RULES = {  # first match wins
    "experience": [("start", r"start|\bfrom\b"), ("end", r"\bend|\bto\b|until"), ("title", r"title|designation|position|\brole\b"),
                   ("company", r"company|employer|organi[sz]ation"), ("location", r"location|city")],
    "education": [("start", r"start|\bfrom\b"), ("end", r"\bend|\bto\b|until|graduat|completion|passing"),
                  ("degree", r"degree|qualification|course|program"), ("school", r"school|university|institut|college")],
    "certification": [("name", r"certif|licen[cs]e|name|title")],
}
MONTHS = "january february march april may june july august september october november december".split()
DATE = re.compile(r"([A-Za-z]{3,})\.?\s+(\d{4})")


def _date_value(text: str, kind: str, desc: str):
    """'May 2025' in the shape this field wants, or None if there's no date to give (such as 'Present')."""
    m = DATE.fullmatch(text.strip())
    if not m:
        return None
    number = next((i + 1 for i, name in enumerate(MONTHS) if name.startswith(m[1].lower()[:3])), None)
    if not number:
        return None
    if kind == "date":
        return f"{m[2]}-{number:02d}-01"
    if kind == "month":
        return f"{m[2]}-{number:02d}"
    if re.search(r"month", desc):
        return MONTHS[number - 1].capitalize()
    if re.search(r"year", desc):
        return m[2]
    return text.strip()


def _choose(el, value: str) -> bool:
    """Pick the option of a dropdown whose text is the value, or starts with it (for 'Jan' against 'January')."""
    want = value.lower()
    for text in el.evaluate("e => [...e.options].map(o => o.text.trim())"):
        if text and (text.lower() == want or (len(text) >= 3 and want.startswith(text.lower()))):
            el.select_option(label=text)
            return True
    return False


def fill_entry(page, entry: dict) -> list:
    """Fill the open Add/Edit form with one profile entry. Empty fields only; never saves. Returns the fields filled."""
    fields, filled = entry["fields"], []
    rules = ENTRY_RULES[entry["kind"]]
    current = str(fields.get("end", "")).lower() in ("present", "current", "now")
    for frame in page.frames:
        try:
            elements = frame.locator("input, textarea, select").all()
        except Exception:
            continue
        for el in elements:
            try:
                tag = el.evaluate("e => e.tagName")
                kind = (el.get_attribute("type") or "text").lower()
                if not el.is_visible() or not el.is_enabled():
                    continue
                desc = el.evaluate(DESCRIBE_JS) + " " + el.evaluate(LABEL_JS).lower()
                if kind == "checkbox":
                    if current and re.search(r"current|present|still|ongoing", desc) and not el.is_checked():
                        el.check()
                        filled.append("still working here")
                    continue
                if kind in ("hidden", "submit", "button", "radio", "file", "search", "password") or el.input_value():
                    continue
                if tag == "TEXTAREA":
                    if fields.get("description"):
                        el.fill(fields["description"])
                        filled.append("description")
                    continue
                key = next((k for k, rx in rules if re.search(rx, desc) and k not in filled), None)
                if not key or not fields.get(key):
                    continue
                value = _date_value(fields[key], kind, desc) if key in ("start", "end") else fields[key]
                if not value:
                    continue
                if tag == "SELECT":
                    if not _choose(el, value):
                        continue
                else:
                    el.fill(value)
                if key not in ("start", "end") or not re.search(r"month", desc):
                    filled.append(key)  # a date split into month and year still needs its year field
            except Exception:
                continue
    return filled


def _context(p, cfg):
    opts = cfg.get("browser") or {}
    profile_dir = cfg["_root"] / "data" / "browser-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    if not accounts.lock(profile_dir):
        print("Couldn't limit data/browser-profile, which holds your sign-ins, to your Windows account.")
    kwargs = {"headless": False, "no_viewport": True, "chromium_sandbox": True, "args": ["--start-maximized"]}  # Playwright turns the sandbox off by default
    if opts.get("channel"):          # "chrome" or "msedge" = use your installed browser
        kwargs["channel"] = opts["channel"]
    return p.chromium.launch_persistent_context(str(profile_dir), **kwargs)


def _active_page(ctx):
    return ctx.pages[-1]


def apply_queue(cfg, rows, tracker, resume: Path, cover: Path = None, job_dir=None, daily_limit: int = 0):
    from playwright.sync_api import sync_playwright
    profile = profilekit.basics(cfg)
    with sync_playwright() as p:
        ctx = _context(p, cfg)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i, row in enumerate(rows, 1):
            if daily_limit and tracker.applied_today() >= daily_limit:
                print(f"\nDaily limit reached ({daily_limit} applications). Stopping here.")
                break
            print(f"\n[{i}/{len(rows)}] {row['title']} @ {row['company']}  (score {row['score']})\n    {row['url']}")
            own_browser = accounts.by_hand(row["url"])
            if own_browser:
                webbrowser.open(row["url"])
                print(f"    {own_browser} It's open in your own browser: apply there by hand.")
            else:
                try:
                    page.goto(row["url"], wait_until="domcontentloaded", timeout=60000)
                except Exception as e:
                    print(f"    ! could not open: {e}")
            # a CV / cover letter tailored for this job wins over the default files
            keys = row.keys()
            job_cv = Path(row["cv_pdf"]) if "cv_pdf" in keys and row["cv_pdf"] else None
            job_cover = Path(row["cover_pdf"]) if "cover_pdf" in keys and row["cover_pdf"] else None
            use_cv = job_cv if job_cv and job_cv.exists() else resume
            use_cover = job_cover if job_cover and job_cover.exists() else cover
            print(f"    CV: {use_cv.name if use_cv else '-'}" + (f"   cover letter: {use_cover.name}" if use_cover else ""))
            folder = job_dir(cfg, row) if job_dir else None
            answers = parse_answers(folder / "answers.md") if folder else {}
            if answers:
                print(f"    {len(answers)} drafted answer(s) in answers.md")
            print("    Click 'Apply' / log in if needed, then use the prompt below. I never submit for you.")
            while True:
                choice = input("    [Enter]=autofill  a=mark applied  s=skip  l=later  q=quit > ").strip().lower()
                if choice == "":
                    current = _active_page(ctx)
                    why = own_browser or accounts.by_hand(current.url)
                    if why:
                        print(f"    {why} Fill this one by hand, then press a.")
                        continue
                    if folder:  # edits made while the browser is open count
                        answers = parse_answers(folder / "answers.md")
                    # only a letter you have built (so reviewed) is typed into a form
                    built = folder and job_cover and job_cover.exists()
                    letter = letter_text(folder, cfg["_root"] / "cv.yaml") if built else ""
                    n = autofill(current, profile, use_cv, use_cover, answers, letter)
                    print(f"    filled {n} field(s). Review every answer, complete the rest, then SUBMIT yourself.")
                    empty = unfilled(current)
                    if empty:
                        print("    Still empty:\n      - " + "\n      - ".join(empty))
                        if folder:
                            (folder / "questions.md").write_text("\n".join(f"- {q}" for q in empty) + "\n", encoding="utf-8")
                            print(f"    Saved to questions.md. For long questions, run `/job-hunter answers {row['id'][:8]}` "
                                  "in Claude Code, then press Enter again.")
                elif choice == "a":
                    tracker.set_status(row["id"], "applied")
                    print("    marked applied")
                    break
                elif choice == "s":
                    tracker.set_status(row["id"], "skipped")
                    break
                elif choice == "l":
                    tracker.set_status(row["id"], "saved")
                    break
                elif choice == "q":
                    ctx.close()
                    return
        ctx.close()


def update_cv_sites(cfg, resume: Path, site: str = ""):
    """Open each career site's profile/resume page and attach the latest CV for you to save."""
    from playwright.sync_api import sync_playwright
    sites = cfg.get("career_sites") or []
    if not sites:
        raise SystemExit("No career_sites in config.yaml")
    if site:
        wanted = [s for s in sites if site.lower() in s["name"].lower()]
        if not wanted:
            raise SystemExit(f"No career site matches '{site}'. Sites: " + ", ".join(s["name"] for s in sites))
        sites = wanted
    cv_path = cfg["_root"] / "cv.yaml"
    entries = profilekit.sections(profilekit.cvbuild.load(cv_path)) if cv_path.is_file() else []
    details = profilekit.basics(cfg)

    def show_entries():
        for i, e in enumerate(entries, 1):
            print(f"     {i:>2}. {e['kind']}: {e['label'][:70]}")
    with sync_playwright() as p:
        ctx = page = None
        for site in sites:
            print(f"\n== {site['name']}: {site['url']}")
            why = accounts.by_hand(site["url"])
            if why:
                webbrowser.open(site["url"])
                print(f"   {why} It's open in your own browser: upload {resume} there and save it.\n"
                      "   For the other fields, copy from `hunter profile-kit`.")
                if input("   [Enter]=next site  q=quit > ").strip().lower() == "q":
                    break
                continue
            if ctx is None:
                ctx = _context(p, cfg)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto(site["url"], wait_until="domcontentloaded", timeout=60000)
            except Exception as e:
                print(f"   ! could not open: {e}")
            print("   Log in if asked (first time only), then open the section you want to update.")
            while True:
                choice = input("   [Enter]=attach CV  b=basic details  l=list sections  1,2..=fill that section  n=next site  q=quit > ").strip().lower()
                why = accounts.by_hand(_active_page(ctx).url)
                if choice == "l":
                    show_entries()
                elif why and choice not in ("n", "q"):
                    print(f"   {why} Do this page by hand in your own browser; `hunter profile-kit` has everything to copy.")
                elif choice == "b" or choice.isdigit():
                    current = _active_page(ctx)
                    if choice == "b":
                        print(f"   filled {autofill(current, details)} field(s). Check them and click the site's Save button yourself.")
                    elif not 1 <= int(choice) <= len(entries):
                        print("   No section with that number; press l to list them.")
                    else:
                        done = fill_entry(current, entries[int(choice) - 1])
                        print(f"   filled: {', '.join(done) or 'nothing. Click the Add or Edit button on the site first'}.")
                        empty = unfilled(current)
                        if empty:
                            print("   Still empty (dropdowns and date pickers vary by site):\n     - " + "\n     - ".join(empty[:12]))
                        if done:
                            print("   Check it and click the site's Save button yourself.")
                elif choice == "":
                    n = 0
                    for frame in _active_page(ctx).frames:
                        for el in frame.locator("input[type=file]").all():
                            try:
                                el.set_input_files(str(resume))
                                n += 1
                            except Exception:
                                pass
                    print(f"   attached to {n} upload field(s)." if n else
                          "   no upload field found here - click the site's 'Upload/Replace resume' button, then retry.")
                    if n:
                        print("   Check the preview and click the site's Save button yourself.")
                elif choice == "n":
                    break
                elif choice == "q":
                    ctx.close()
                    return
        if ctx:
            ctx.close()
