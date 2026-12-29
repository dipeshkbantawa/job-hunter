# Changelog

Versions follow `MAJOR.MINOR.PATCH`: a new feature bumps MINOR, a fix bumps PATCH. The version lives in
`hunter/__init__.py` (`python -m hunter --version`). Each release is tagged `vX.Y.Z` in git.

## [Unreleased]

## [0.8.0] - 2026-12-29
### Added
- `/job-hunter mail` and `/job-hunter assessments` in Claude Code. `hunter mail --list` shows the emails that still need you.
- `tests/run_all.py` runs every test in about a minute.

### Fixed
- **Remember for next time**, My answers, your site accounts and the Gmail sign-in are saved even when Windows locks the file for a moment. Before,
  the answer could be lost.

## [0.7.0] - 2026-12-29
### Added
- Dashboard: **Self apply** on each job. It fills the application form in a Chrome window from your CV, answers and
  cover letter, lists every question for you to check or complete, and sends once, when you click Send after the final
  check. Then it marks the job applied and saves the answers as `submitted.md`. It never guesses personal
  answers, solves CAPTCHAs or sends a form that asks for payment. Works without Claude.
- Self apply opens the employer's own form for jobs found through listing sites (Jobicy, We Work Remotely, Remote OK,
  Remotive, Arbeitnow, Himalayas), lets you paste a form's address, and no longer mistakes a sign-in page for the form.
- Dashboard: **My answers**, your standard answers for application forms: countries where you may work, how you heard
  about the job, whether you know someone there, gender, ethnicity, veteran status and other personal questions, and an
  option to accept applicant privacy notices. Self apply uses them, matching each form's own choices, and
  **Remember for next time** saves any other answer. They stay in `data/apply-answers.yaml`, which git ignores.
- Self apply reads forms written in another language with English beside it, such as Korean ones: it shows the English
  first and matches your saved answers to it. My answers covers relatives at the company and two South Korean legal
  questions, and can say no to optional consents (talent pools, job alerts, recorded interviews) for you. Consents to
  background checks are always left to you. Saving My answers fills the open form straight away.
- Dashboard Career sites tab: **Job searches**, ready-made LinkedIn and Seek searches for your roles in each of your
  regions, with ads that mention a visa or relocation first, plus Seek's sites in the rest of Asia (JobStreet, Jobsdb).
  They open in your own browser; nothing is read from those sites.
- Search reads **MyCareersFuture**, Singapore's government job site. It skips ads that pay less than an Employment Pass
  needs (`search.singapore_min_pay`, S$6,000 a month from January 2027) and notes that applying there needs a Singapore
  login, so you apply on the employer's own site. Only the best 40 matches are kept (`search.singapore_max_jobs`).
- Search covers 33 more company job boards, mostly employers with jobs in New Zealand, the UAE, Singapore and Australia.
- **Job searches** also covers local job sites (Bayt, Naukrigulf, GulfTalent, Dubizzle, Trade Me,
  Michael Page, JobKorea, Wanted, Kowork, Merojob, Kumarijob) and boards that list only jobs with a visa or relocation
  (VisaSponsor.jobs, Relocate.me).
- Search reads the **DevOps Hunt** feeds for cloud and infrastructure jobs in Australia: title, company, place and date only,
  because the site's terms forbid scraping its pages. **Job searches** links to its other pages, visa-sponsored jobs first.
- Dashboard: **your account** on each career site: the email you use, how you sign in and when you last updated your CV
  there, with a warning when that CV is older than your master CV. Passwords are never stored. Kept in
  `data/accounts.yaml`, which git ignores.
- Dashboard: **Apply by hand** for jobs on sites where Self apply doesn't run, and for pasted ads. It has your details,
  answers and files ready to copy, and **I sent it** marks the job applied.
- Dashboard: **Mail**. Connect Gmail with Google's read-only permission to see employers' replies, matched to your jobs, and codes or
  links you need to confirm. Jobs from LinkedIn, Seek, Indeed and other alert emails that fit your search go to New matches. Job Hunter
  suggests a new status and you click it. It opens only mail that looks like job mail, never saves whole emails or codes, and encrypts
  its Google key for your Windows account.
- Mail keeps the Google sign-in when the Gmail API is still off, and links to the switch in your own project.
- Mail reads Gmail at a steady pace and waits when Google's per-minute limit is reached, instead of stopping.
- Mail reads rejections and receipts sent through LinkedIn and Seek, keeps older applications to the same company apart, skips jobs
  you already applied to on Seek, and closes old mail by itself. `hunter mail --again` sorts the last 90 days afresh.
- Dashboard: **Assessments**, the AI interviews and tests employers ask for, as due, completed or reviewed, with Windows
  notifications a day and 3 hours before a deadline. They come from your job mail or by hand. `hunter assessments` lists them.
- The dashboard checks Gmail every 10 minutes while it runs.
- `hunter mail` checks Gmail once, and `Install-MailTask.ps1` runs it every 10 minutes with Windows notifications.
- `/job-hunter submit <id>`: Claude can click Send on one application at a time, only after showing the final answers
  and files and getting your yes. `hunter apply` and batch runs still never submit.
- `apply` types the job's cover letter into forms that have a cover letter text box instead of an upload, once you have
  built the letter.

### Changed
- Naukrigulf joins LinkedIn, Indeed and Glassdoor: their terms ban automated tools, so Job Hunter no longer reads or opens
  them itself. Paste the ad's text instead. Self apply, `apply` and `update-cv` also leave Bayt, GulfTalent, Seek,
  JobStreet, Jobsdb, Kumarijob, Wellfound, Wanted, JobKorea and Kowork to your own browser, until their rules are checked.
- Self apply no longer opens listing sites (Himalayas, Jobicy and others) in its own window when it can't find the employer's form,
  because they often stop it with a bot check. It links to the posting for your normal browser and asks for the form's address.

### Security
- The browser windows Job Hunter opens for forms and job ads run with Chrome's sandbox on. Playwright turns it off unless asked.
- On Windows, only your account can open `data/browser-profile`, which holds the sign-ins Self apply remembers.

### Fixed
- Self apply took a sign-up box (Paycom's **Continue To Application**) for the application, with the job page's Apply button as Send.
  It now asks you to create the account yourself first. Email boxes marked as passwords to stop autofill are filled in.
- Self apply shows and records files on Greenhouse forms, which remove the upload box once they have the file. The final check
  warned that your CV wasn't attached when it was.
- `update-cv` could attach your CV on LinkedIn, Indeed and Glassdoor, although it left their other fields alone.
- Dashboard: loads much faster with many jobs; keyword matches are remembered until your CV or the ad changes.
- Search reads the whole ad on Lever company pages. It used to miss the requirements, so good matches scored too low.
- The visa label no longer says a job offers a visa when the ad prefers people who don't need one, and it now recognises
  "open to visa sponsorship".
- Self apply picks your city from a form's place search when only one match is in your country, such as "Kathmandu, Bagmati
  Province, Nepal". A town with the same name abroad is still never chosen.
- Self apply recognises forms that email you a code after Submit (Greenhouse does). It says the application isn't sent yet, leaves
  the code to you in the browser window, and marks the job applied when the site confirms. Before, it called the form refused.
- Self apply waits for a slow city search while the form says "Loading", instead of leaving the city empty.
- Self apply asks Greenhouse, Lever or Ashby whether the job is still open before opening a window. A closed job moves to Closed.
- Self apply no longer treats a company's job search page as an application form, which left it going round in circles.
- Self apply opens the form itself for jobs on Oracle career sites (du, for example), instead of stopping at the job ad.
- Self apply has a box for codes a site emails you: paste the code and it's typed into the site, then the form you already approved is
  sent. The code isn't saved. Self apply doesn't read your mailbox.
- Self apply warns when a form still holds a CV or letter from an earlier application, or when it didn't attach this job's CV.
- Search is faster: it opens SmartRecruiters ads only when the job is in one of your regions.
- Himalayas: search it by keyword for jobs open to people in your country (`search.home_country`), instead of reading
  only the newest page of all jobs, which almost never had a match.
- `search` no longer deletes jobs you added by hand when they are outside your regions, such as an office job in London.
- Adding a job from a site that refuses the reader ("403 Forbidden", such as Hyatt) no longer saves the error page as the job.
- A dashboard page left open while the dashboard restarts keeps working. Before, every button answered "forbidden" until you
  reloaded the page.
- Autofill no longer types your own name into a relative's, parent's or emergency contact's name box.
- Pages opened by `apply`, `update-cv` and Self apply fill the whole browser window.

## [0.6.0] - 2026-12-03
### Added
- Dashboard: a Cover letter box on each job. Write or edit the letter in the dashboard (it starts from a draft that
  quotes your CV bullets best matching the ad, adding nothing), save it as PDF, Word and text files named
  `<Name>_Cover_Letter_<Company>` in the job's folder, copy it as text for "Enter manually" form fields, or copy
  `/job-hunter cover <id>` for Claude Code. A "cover letter" chip in the job list shows which jobs have one.
- `hunter cover build` also writes the Word and text versions, and supports "- " bullet lines in paragraphs.
- `hunter watch` reads notice lists that a site loads as JSON (`json_feed`), and watches Nepal's Public Service
  Commission (psc.gov.np) for new advertisements, skipping cancellations and amendments.
- Dashboard Career sites tab: Regions (add or remove search regions; new ones go last) and, in Add site, a
  "+ New region" option.
- Dashboard Career sites tab: Add site and Remove. Changes are kept in `data/sites.yaml` and apply to search, alerts
  and update-cv; `config.yaml` is not edited.
- Dashboard: an "Add job" button with two tabs: Job link, and Paste job description for sites that block reading, and on each job "Quick-tailor CV" (reorders your master CV so the most
  relevant bullets and skills come first, with nothing reworded or added) and "Tailor with Claude" (copies the
  `/job-hunter` command for full tailoring).
- Dashboard: a Career sites tab listing employers you follow and your job sites, with links and how each is checked.
- `search` reads Oracle careers portals in `company_careers`, starting with e& and du, so matching jobs reach the tracker.
- `hunter watch` can list jobs from Oracle careers portals, and watches e& (etisalat) for roles with matching titles.
- `hunter update-cv --site <name>`: open one career site instead of going through them all.
- `hunter profile-kit`: a page with copy buttons for your profile details on any career site, built from `cv.yaml`.
- `hunter update-cv` can fill the open profile form with basic details or one experience, qualification or certificate
  from `cv.yaml`. It doesn't save, and doesn't autofill on LinkedIn, Indeed or Glassdoor.
- Dashboard: an "Add to CV" button on each skill gap. After you confirm you really have the skill, it goes into the
  master `cv.yaml` and the master PDF is rebuilt. Backups are kept in `data/cv-backups/`.
- Dubizzle: job search links in the Dubai / UAE section, and its job profile in the career sites list.
- `Install-WatchTask.ps1`: schedules `hunter watch` twice a day.
- `hunter watch`: checks employers' own vacancy pages, follows links from listing pages, tries fiscal-year addresses
  such as Nepal Telecom's `/post/vacancy-notices-208384`, and sends a Windows notification (optional phone push) when a new notice appears.
- `companies.yaml`: about 100 verified company boards searched through their public APIs. New Ashby and SmartRecruiters
  sources; add your own slugs in `config.yaml`.
- `search` now scans the `company_careers` pages for matching roles (`hunter/careers.py`).
- `search --days N`: only fresh postings, company boards included. Greenhouse dates now use the first-published date.
- `apply` fills long questions from the job's `answers.md`, lists the fields left empty and saves them to `questions.md`.
- `apply --min-score` and the `apply:` settings (`daily_limit`, default 50; `min_score`).
- `/job-hunter batch` mode: shortlist this week's jobs, draft answers, prefill the forms.
- SDOC (sdoc.gov.np/vacancies, Government of Nepal) as a Nepal company career page in `config.example.yaml`.
- Kowork search links for South Korea; Kowork, JobKorea and SEEK Pass in the career sites list.
- South Korea jobs show whether the ad confirms foreign workers are hired (E-7 sponsorship, 외국인 지원 가능) and
  flag Korean-fluency requirements and Korean-only ads, in the dashboard and digest; `evaluate` treats Korean
  fluency or nationals-only as a hard blocker and makes "confirm E-7 sponsorship" the first step when the ad is silent.
- `hunter retag`: re-check stored ads for visa and foreign-worker signals after detection rules change.
- Overleaf flow: `hunter cv tex` writes an ATS-safe LaTeX CV (glyph-to-unicode, real inter-word spaces, no
  hyphenation or ligatures, no icons, PDF title); the dashboard's "CV in Overleaf" buttons open the master or
  tailored CV as a new Overleaf project (free plan); `hunter cv import <pdf> --job <id>` re-runs the ATS and fact
  checks on the PDF downloaded from Overleaf and links it for `apply`.
- Evaluation reports start with a match summary: match %, ATS keyword %, strengths, weaknesses, improvement tips.

- `hunter forget <id>`: remove a job you haven't acted on, with its folder when it holds only the saved ad.

### Fixed
- The fact check now catches skills and known tools that aren't in the master CV, and plain one- and two-digit numbers.
  It no longer reads "47 Kubernetes" as 47k, or a time zone such as GMT+5:45 as a claim. `hunter cv import` also checks
  for tools. (#1)
- `cv-check` and the dashboard point out missing keywords your CV has in another form ("onboard" for "onboarding"). (#2)
- `cv build`, `cv tex` and `cover build` explain an unquoted colon or broken YAML in one line instead of a Python
  traceback, and also check competencies, skills and certifications. (#3)
- Adding a job from a site that shows a bot check (Dubizzle's "Pardon Our Interruption", Cloudflare, Incapsula,
  DataDome) no longer saves the check page as the job. The dashboard says so and switches to the Paste job
  description tab with the link kept.
- Re-adding a job by hand updates its title, company and location.
- Visa detection reads benefits-list wording ("UAE employment visa and contract", "work visa provided") as an offer,
  and "only considering candidates authorized to work in the United States" / "must be authorized to work in the
  US/UK/Canada/EU" as no sponsorship.

### Changed
- Cover letter fact check is stricter: any number not in `cv.yaml` is refused (before, every 1-2 digit number
  passed, so "15 years" got through). Years and numbers in the role's title are still fine.
- Saving a cover letter from the dashboard no longer moves a new job to "evaluated" (`Tracker.link_cover`).
- `cv build` stops with a clear message when a bullet isn't plain text (an unquoted `: ` in `cv.yaml`), instead of printing `{...}` in the PDF.
- `hunter watch` and `search` skip roles marked Emiratized (for UAE nationals).
- Autofill uses your name, contact details and current job from `cv.yaml` instead of older values in `config.yaml`.
- `apply` no longer autofills on LinkedIn, Indeed or Glassdoor, whose terms forbid automation: those forms are filled by hand.
- Autofill no longer puts contact details into long-question text boxes.

## [0.5.0] - 2026-10-27
### Added
- `hunter dashboard`: a live web dashboard at `http://127.0.0.1:8765` with funnel cards, status tabs, search,
  region and visa filters, an evaluation report and job ad viewer, CV and cover letter PDF links, and status changes
  that go through the tracker like `hunter mark`.
- ATS scores per job: the format score of the CV you'd send and the share of the ad's keywords it contains.
- Missing skills column and a Skill gaps tab that totals missing keywords across jobs, with CSV export.
- Sortable columns in both tables; funnel cards open the jobs behind each number.
- `--version` flag and this changelog.

## [0.4.0] - 2026-10-27
### Added
- career-ops style workflow: `/job-hunter` modes for evaluate, tailor, cover, answers, contact, follow-up, interview,
  scan, compare, patterns and CV updates; per-job `applications/<id>-<slug>/` folders; `record`, `jd`, `live`, `add`,
  `inbox`, `followups`, `stats` and `cv`/`cover` builds with a fact check.

## [0.3.0] - 2026-10-27
### Added
- `cv-check`: ATS-friendliness check and keyword gap against tracked jobs (plural forms count as matches).
- Visa sponsorship and relocation tagging, with its own digest section and per-country sponsorship searches.

## [0.2.0] - 2026-10-26
### Added
- Region priority (Remote, Australia, New Zealand, South Korea, Dubai, Singapore, Nepal) and a CV section in the digest.
- Naukrigulf, GulfTalent and company career pages for Dubai.

## [0.1.0] - 2026-10-26
### Added
- First version: remote job search across public job APIs, scoring against the CV, SQLite tracker, HTML digest and
  browser autofill.
