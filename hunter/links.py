"""Regions in priority order, and ready-made search URLs for sites that must not be scraped
(LinkedIn, Indeed, Google, Glassdoor, Seek, Bayt, ...). You open these in your own browser."""
import re
from urllib.parse import quote, quote_plus

ATS_SITES = ("site:boards.greenhouse.io OR site:job-boards.greenhouse.io OR site:jobs.lever.co OR "
             "site:jobs.ashbyhq.com OR site:apply.workable.com OR site:jobs.smartrecruiters.com OR "
             "site:wellfound.com")

# match: words that place a job in this region (checked against the job's location and title).
# jobicy: Jobicy geo filter for remote jobs open to that country.
# devopshunt: DevOps Hunt pages whose RSS feed the search reads. Its remote feeds list only jobs tied to other countries.
# local: country job boards; {q} = url-encoded keyword, {slug} = keyword-as-slug.
REGIONS = {
    "remote": {
        "label": "Remote", "linkedin": "Worldwide", "indeed": "www.indeed.com", "jobicy": "apac",
        "match": [],  # special-cased in matches(): worldwide / anywhere / APAC / Asia remote
        "local": {},
    },
    "australia": {
        "label": "Australia", "linkedin": "Australia", "indeed": "au.indeed.com", "jobicy": "australia",
        "devopshunt": ["in/australia", "in/australia/role/cloud", "in/australia/role/infrastructure"],
        "match": ["australia", "sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra"],
        "local": {"Seek AU": "https://au.seek.com/{slug}-jobs/in-All-Australia"},
    },
    "new zealand": {
        "label": "New Zealand", "linkedin": "New Zealand", "indeed": "nz.indeed.com",
        "jobicy": "new-zealand",
        "match": ["new zealand", "auckland", "wellington", "christchurch", "hamilton nz"],
        "local": {"Seek NZ": "https://nz.seek.com/{slug}-jobs/in-All-New-Zealand",
                  "Trade Me": "https://www.trademe.co.nz/a/jobs/it/search?search_string={q}"},
    },
    "south korea": {
        "label": "South Korea", "linkedin": "South Korea", "indeed": "kr.indeed.com",
        "jobicy": "south-korea",
        "match": ["south korea", "korea", "seoul", "busan", "pangyo", "seongnam", "incheon"],
        "local": {"JobKorea": "https://www.jobkorea.co.kr/Search/?stext={q}",
                  "Wanted": "https://www.wanted.co.kr/search?query={q}",
                  # Kowork (jobs for foreigners, E-7 visa sponsors) has no keyword URL, so go through Google
                  "Kowork": "https://www.google.com/search?q=site%3Akowork.kr+%22{q}%22"},
    },
    "dubai": {
        "label": "Dubai / UAE", "linkedin": "Dubai, United Arab Emirates", "indeed": "ae.indeed.com",
        "match": ["dubai", "uae", "united arab emirates", "abu dhabi", "sharjah"],
        "local": {"Bayt": "https://www.bayt.com/en/uae/jobs/{slug}-jobs-in-dubai/",
                  "Naukrigulf": "https://www.naukrigulf.com/{slug}-jobs-in-dubai",
                  "Dubizzle": "https://dubai.dubizzle.com/jobs/search/?keyword={q}",
                  # GulfTalent has no keyword URL (its search is a POST form), so go through Google
                  "GulfTalent": "https://www.google.com/search?q=site%3Agulftalent.com+%22{q}%22+UAE"},
    },
    "singapore": {
        "label": "Singapore", "linkedin": "Singapore", "indeed": "sg.indeed.com", "jobicy": "singapore",
        "match": ["singapore"],
        "local": {"MyCareersFuture": "https://www.mycareersfuture.gov.sg/search?search={q}",
                  "JobStreet SG": "https://sg.jobstreet.com/{slug}-jobs"},
    },
    "nepal": {
        "label": "Nepal", "linkedin": "Nepal", "indeed": None,
        "match": ["nepal", "kathmandu", "lalitpur", "pokhara", "bhaktapur"],
        "local": {"Merojob": "https://merojob.com/search?q={q}",
                  "Kumarijob": "https://www.kumarijob.com/search?keywords={q}"},
    },
}
ALIASES = {"uae": "dubai", "united arab emirates": "dubai", "korea": "south korea", "nz": "new zealand",
           "worldwide": "remote", "anywhere": "remote"}
WORLDWIDE = re.compile(r"anywhere|worldwide|world wide|global|international|apac|asia")


def region(name: str) -> dict:
    """Region definition by name; unknown names get a generic definition built from the name."""
    key = ALIASES.get(name.strip().lower(), name.strip().lower())
    return REGIONS.get(key) or {"label": name, "linkedin": name, "indeed": "www.indeed.com",
                                "match": [key], "local": {}}


def visa_links(keywords: list, name: str) -> dict:
    """Searches restricted to ads that mention visa sponsorship / relocation in one country."""
    r = region(name)
    place = r["linkedin"]
    anyof = " OR ".join(f'"{k}"' for k in keywords)
    boolean = f'({anyof}) AND ("visa sponsorship" OR "relocation")'
    links = {"LinkedIn": f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(boolean)}"
                         f"&location={quote_plus(place)}&f_TPR=r2592000"}
    if r["indeed"]:
        links["Indeed"] = (f"https://{r['indeed']}/jobs?q={quote_plus(f'({anyof}) visa sponsorship')}"
                           + ("&l=Dubai" if r["indeed"].startswith("ae.") else ""))
    links["Google"] = ("https://www.google.com/search?q="
                       + quote_plus(f'"visa sponsorship" ({anyof}) {place} jobs') + "&tbs=qdr:m")
    if "seek" in " ".join(r["local"]).lower():
        country = "All-Australia" if "au." in str(r["local"]) else "All-New-Zealand"
        host = "au.seek.com" if country == "All-Australia" else "nz.seek.com"
        links["Seek"] = f"https://{host}/visa-sponsorship-jobs/in-{country}"
    return links


GROUPS = [("Network and security", r"network|secur|\bnoc\b|\bsoc\b"), ("Support and IT", r"support|help ?desk|service desk|\bit\b"), ("Systems and cloud", r"")]


# SEEK runs all of these. Regions the candidate follows get a search per keyword; the other countries get one per kind of role.
SEEK = {"Australia": ("Seek", "au.seek.com", True), "New Zealand": ("Seek", "nz.seek.com", True), "Singapore": ("JobStreet", "sg.jobstreet.com", False),
        "Malaysia": ("JobStreet", "my.jobstreet.com", False), "Hong Kong": ("Jobsdb", "hk.jobsdb.com", False), "Thailand": ("Jobsdb", "th.jobsdb.com", False),
        "Philippines": ("JobStreet", "ph.jobstreet.com", False), "Indonesia": ("JobStreet", "id.jobstreet.com", False)}


# VisaSponsor.jobs lists only jobs whose employer sponsors. Its terms forbid automated use, so it is a link too.
VISA_BOARD = {"Australia": "AU", "New Zealand": "NZ", "Singapore": "SG"}  # it has no UAE or South Korea jobs
# Boards with one page for all IT jobs.
ONE_PAGE = {"Dubai / UAE": [("Michael Page: technology jobs", "https://www.michaelpage.ae/jobs/technology/united-arab-emirates"),
                            ("DevOps Hunt: visa sponsored", "https://www.devopshunt.com/jobs/in/united-arab-emirates/visa-sponsorship")],
            "Australia": [("DevOps Hunt: visa sponsored", "https://www.devopshunt.com/jobs/in/australia/visa-sponsorship"),
                          ("DevOps Hunt: cloud", "https://www.devopshunt.com/jobs/in/australia/role/cloud"),
                          ("DevOps Hunt: infrastructure", "https://www.devopshunt.com/jobs/in/australia/role/infrastructure")],
            "Remote": [("DevOps Hunt: remote cloud", "https://www.devopshunt.com/jobs/remote/cloud"),
                       ("DevOps Hunt: remote infrastructure", "https://www.devopshunt.com/jobs/remote/infrastructure")]}
RELOCATION = {"region": "Any country, relocation paid or visa sponsored", "abroad": True, "links": [
    {"text": "Relocate.me: tech jobs", "visa": True, "url": "https://relocate.me/international-jobs"},
    {"text": "DevOps Hunt: visa sponsored", "visa": True, "url": "https://www.devopshunt.com/jobs/visa-sponsorship"},
    {"text": "VisaSponsor.jobs: IT support", "visa": True, "url": "https://visasponsor.jobs/jobs?keywords=IT+support"}]}


def board_rows(label: str, r: dict, keywords: list) -> list:
    """The country's other job boards, one search per kind of role. Seek and MyCareersFuture are covered elsewhere."""
    rows = [{"text": f"VisaSponsor: {kw}", "visa": True, "url": f"https://visasponsor.jobs/jobs?country={VISA_BOARD[label]}&keywords={quote_plus(kw)}"}
            for kw in keywords if label in VISA_BOARD]
    rows += [{"text": f"{board}: {kw}", "visa": False, "url": url.format(q=quote(kw), slug=kw.lower().replace(" ", "-"))}
             for board, url in r["local"].items() if not re.match(r"Seek|JobStreet|MyCareersFuture", board) for kw in keywords]
    return rows + [{"text": text, "visa": "visa" in text, "url": url} for text, url in ONE_PAGE.get(label, [])]


def seek_link(country: str, keyword: str) -> dict:
    """In Australia and New Zealand ads say when they sponsor, so search for that too."""
    name, host, visa = SEEK[country]
    slug = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-")
    return {"text": f"{name}: {keyword}" + (" + visa" if visa else ""), "visa": visa, "url": f"https://{host}/{slug}{'-visa-sponsorship' if visa else ''}-jobs"}


def job_searches(cfg: dict) -> list:
    """[{region, abroad, links: [{text, visa, url}]}] for the candidate to open: LinkedIn and Seek don't allow automated reading.

    Abroad, the first LinkedIn searches keep only ads from the last 30 days that mention sponsorship, a visa or relocation.
    """
    search, groups = cfg.get("search") or {}, {}
    for kw in search.get("keywords") or []:
        groups.setdefault(next(name for name, rx in GROUPS if re.search(rx, kw, re.I)), []).append(kw)
    out = []
    for name in search.get("regions") or ["Remote"]:
        r, rows = region(name), []
        abroad = r["label"] not in ("Remote", "Nepal")
        where = "&geoId=92000000&f_WT=2" if r["label"] == "Remote" else ""
        for group, words in groups.items():
            anyof = " OR ".join(f'"{w}"' for w in words)
            for text, query, days in ([(f"LinkedIn {group}: mentions a visa", f'({anyof}) AND ("visa sponsorship" OR "sponsor" OR "relocation" OR "work visa")', 30)] if abroad else []) + [
                    (f"LinkedIn {group}: new this week", anyof, 7)]:
                rows.append({"text": text, "visa": "mentions a visa" in text, "url": f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(query)}"
                                                          f"&location={quote_plus(r['linkedin'])}{where}&f_TPR=r{days * 86400}&sortBy=DD"})
        rows += board_rows(r["label"], r, [words[0] for words in groups.values()])
        rows.sort(key=lambda x: not x["visa"])
        rows += [seek_link(r["label"], w) for w in search.get("keywords") or []] if r["label"] in SEEK else []
        out.append({"region": r["label"], "abroad": abroad, "links": rows})
    out.sort(key=lambda x: not x["abroad"])
    followed = {x["region"] for x in out}
    return out + [{"region": country, "abroad": True, "links": [seek_link(country, words[0]) for words in groups.values()]}
                  for country in SEEK if country not in followed] + [RELOCATION]


def company_pages(cfg: dict, name: str) -> list:
    """Company career pages from config.yaml `company_careers`, keyed by region name or label."""
    pages = cfg.get("company_careers") or {}
    wanted = {name.strip().lower(), region(name)["label"].lower()}
    return [p for key, items in pages.items() if key.strip().lower() in wanted for p in items or []]


def matches(job, name: str) -> bool:
    r = region(name)
    loc = job.location.lower()
    if r["label"] == "Remote":
        # remote that is open to you: no country restriction, or worldwide / APAC / Asia
        bare = re.sub(r"[^a-z]", "", loc.replace("remote", ""))
        return job.remote and (bare == "" or WORLDWIDE.search(loc) is not None)
    where = f"{loc} {job.title.lower()}"
    return any(re.search(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])", where) for m in r["match"])


def board_links(keyword: str, name: str = "Remote", max_age_days=7) -> dict:
    r = region(name)
    q, slug = quote_plus(keyword), keyword.lower().replace(" ", "-")
    seconds = max(1, max_age_days) * 86400
    fromage = next((d for d in (1, 3, 7, 14) if max_age_days <= d), 14)
    remote = r["label"] == "Remote"
    place = "remote" if remote else r["linkedin"]
    dork = f'"{keyword}" "{place}" ({ATS_SITES})'

    links = {"LinkedIn": f"https://www.linkedin.com/jobs/search/?keywords={q}&f_TPR=r{seconds}"
                         f"&location={quote_plus(r['linkedin'])}" + ("&geoId=92000000&f_WT=2" if remote else "")}
    if r["indeed"]:
        where = "Remote" if remote else ("Dubai" if r["indeed"].startswith("ae.") else "")
        links["Indeed"] = f"https://{r['indeed']}/jobs?q={q}&l={quote_plus(where)}&fromage={fromage}"
    links["Google Jobs"] = (f"https://www.google.com/search?q={quote_plus(f'{keyword} jobs {place}')}"
                            "&ibp=htl;jobs")
    links["Google (ATS boards)"] = f"https://www.google.com/search?q={quote_plus(dork)}&tbs=qdr:w"
    if remote:
        links["Wellfound"] = f"https://wellfound.com/role/r/{slug}"
        links["Glassdoor"] = f"https://www.glassdoor.com/Job/jobs.htm?sc.keyword={q}&remoteWorkType=1"
    else:
        # Glassdoor's location filter needs internal ids, so search it through Google instead
        links["Glassdoor"] = ("https://www.google.com/search?q="
                              + quote_plus(f'site:glassdoor.com "{keyword}" jobs "{place}"'))
    for board, url in r["local"].items():
        links[board] = url.format(q=quote(keyword), slug=slug)
    return links
