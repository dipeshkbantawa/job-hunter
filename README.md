# job-hunter

A local job-search system for **Remote, Australia, New Zealand, South Korea, Dubai, Singapore and Nepal**, in that priority order. The design follows [career-ops](https://github.com/career-ops-hq/career-ops):

- **Python does the mechanical work:** finding jobs, tracking them, checking postings are still open, building ATS-safe PDFs and fact-checking them.
- **Claude Code does the judgment work** through the `/job-hunter` skill: is this job worth it, a tailored CV, a cover letter, form answers, messages and interview prep.
- **You decide what gets sent.** `hunter apply` never submits. **Self apply** in the dashboard sends one application when you click Send, after you've checked the final answers. In Claude Code, Claude can click Send on one application at a time, only after showing you the final answers and getting your yes.

> Apply better to fewer. Every fact comes from your own CV, and a check stops anything that doesn't.

## The flow

```
search / inbox / add  ->  live check  ->  evaluate (1-5)  ->  tailor CV + cover letter  ->  apply (you submit)
       |                                                                                       |
   digest.html  <------------------  tracker (stages, follow-ups, stats)  <-------------------+
```

| Part | What it does |
|---|---|
| **search** | Pulls jobs from public APIs: Remotive, Jobicy (including its per-country filter), RemoteOK, Arbeitnow, Himalayas (jobs open to people in your `home_country`), We Work Remotely, DevOps Hunt's Australian feeds, MyCareersFuture (Singapore, without ads that pay too little for an Employment Pass), and the Greenhouse/Lever boards of companies you list (Coupang, Careem, Ninja Van, Deputy…). It keeps jobs in your regions, where "Remote" means open worldwide or to APAC. Then it applies your exclude list, blacklist and visa rules, scores each job 0–100 against your CV, and tracks it. |
| **company boards** | `companies.yaml` lists about 100 companies searched through Greenhouse, Lever, Ashby and SmartRecruiters public APIs, so there is no scraping and no login. `search` also scans the career pages in `company_careers` (such as SDOC and du) for roles matching your keywords. `search --days 7` keeps only this week's postings. |
| **watch** | For employers who post on their own site. Reads the pages in `watch:` in `config.yaml`, tries each fiscal year's address, follows links from Nepal Telecom's career page (addresses change from year to year: 2083/84 is `/post/vacancy-notices-208384`), and notifies you about new notices and PDFs. It also watches the e& and du careers portals for roles with matching titles. It can't read deadlines inside scanned notices, so open the notice to check. |
| **add / inbox** | Jobs you find yourself on LinkedIn, Bayt, Seek, Naukrigulf or company sites. `add <url>` fetches the job description through the ATS API, the page's JobPosting data, or a browser. Ads on LinkedIn, Indeed, Glassdoor and Naukrigulf are never read, because their terms ban automated tools: paste the text in **Add job**, or use `--text-file`. To add several, drop URLs into `data/pipeline.md` and run `inbox`. |
| **live** | Checks postings are still open. Closed ones are marked `discarded`. |
| **evaluate** *(Claude Code)* | Writes `applications/<id>/report.md`. It covers: the role summary, a CV-vs-requirements table, gaps and how to address them honestly, level and positioning, pay against your targets, a tailoring plan, interview STAR stories, a posting check and keywords. It ends with a **1–5 rating and verdict**. It blocks on work authorization (no visa sponsorship) and on your dealbreakers. Below 4.0 it advises against applying. |
| **cv build** | Builds the PDF from `cv.yaml`, your single source of truth. The layout is single-column with standard headings, real text, no icons, no ligatures and no hyphenation. It then runs the ATS check automatically. |
| **tailor** *(Claude Code)* | Copies `cv.yaml` for one job and rewords it in the ad's language. A **fact check** blocks any number, skill, known tool, employer, title, date or certification that isn't in your master CV. |
| **cover** *(Claude Code + `cover build`, or the dashboard)* | A 250–350-word letter built from your real achievements, saved per job as `applications/<id>/cover.yaml` and exported as `<Name>_Cover_Letter_<Company>.pdf`, `.docx` and `.txt` to attach to application forms. Numbers are fact-checked: any number not in `cv.yaml` (other than a year or one in the role's title) is refused. |
| **answers / contact / interview** *(Claude Code)* | Draft form answers (with truthful work-authorization and salary answers), LinkedIn notes of 300 characters or less to the hiring manager, recruiter or a peer, and an interview prep sheet plus your STAR story bank. |
| **apply** | Opens each job in a real browser and autofills your details and the long questions you drafted in that job's `answers.md`. It attaches the **tailored CV and cover letter for that job** if they exist, then lists what is still empty. **You review and click Submit.** It stops at `apply.daily_limit` (50 a day) and opens jobs on by-hand sites (see **accounts**) in your own browser without filling them. |
| **Visa & relocation** | Tags every ad: visa sponsorship, relocation support, open to relocating, or no sponsorship. The digest has its own section for these, with sponsorship searches per country. |
| **Tracker** | Stages are new, saved, evaluated, applied, responded, assessment, interview, offer, hired, rejected, discarded and skipped. Each job also stores its rating, report, CV and cover letter. |
| **self apply** *(dashboard, no Claude needed)* | Click **Self apply** on a job. It opens the form in a Chrome window and fills it from your CV, that job's `answers.md` and its cover letter, then lists every question in the dashboard so you can correct or complete it. **Review and send** shows the final answers, and **Send application** clicks Submit once. If the site confirms, the job is marked applied and the answers are kept in the job's folder as `submitted.md`. **My answers** saves what every form asks (where you may work, how you heard about the job, gender, ethnicity and so on), and **Remember for next time** keeps any other answer; both stay on your computer in `data/apply-answers.yaml`. On forms in another language that carry English beside it, such as Korean ones, it shows and matches the English. It never guesses a personal answer, ticks a consent box (unless you turned on accepting privacy notices in My answers, where you can also have it say no to optional consents), or reads passwords or ID numbers; it refuses forms that ask for payment, and doesn't run on by-hand sites (see **accounts**). Jobs found through listing sites such as Jobicy open on the employer's own Greenhouse, Ashby or Lever form when one has the same title; otherwise Self apply doesn't open the listing site, which may stop it with a bot check: open the posting in your normal browser, click Apply until you reach the employer's site, and paste that address under **Use a different form link**. Some sites, such as SmartRecruiters, may block automated browsers: try the check once in the window, and if it doesn't let you through, use **Copy details** and apply in your normal browser. |
| **mail** *(dashboard)* | Reads your job mail in Gmail with read-only permission: employers' replies matched to your jobs, new jobs from LinkedIn and Seek alert emails, and codes or links to confirm. A job's status changes only when you click. See [Connect Gmail](#connect-gmail-optional-read-only). |
| **assessments** *(dashboard)* | AI interviews and tests employers ask for, as due, completed or reviewed, with Windows reminders a day and 3 hours before the deadline. |
| **accounts** *(dashboard)* | The **Career sites** tab notes which sites you have an account on, the email you use, how you sign in, and when you last updated your CV there; it warns when that CV is older than your master CV. It never stores passwords: keep them in a password manager. Sites whose terms ban automated tools (LinkedIn, Indeed, Glassdoor, Naukrigulf), or whose rules haven't been checked (Bayt, GulfTalent, Seek, JobStreet, Jobsdb, Kumarijob, Wellfound, Wanted, JobKorea, Kowork), are marked **By hand**. Their jobs get **Apply by hand**: the posting opens in your own browser, with your details, answers and files ready to copy, and **I sent it** updates the tracker. |
| **followups** | Reminds you when to follow up: 7 days after applying (twice, then "cold"), 1 then every 3 days once they've responded or set an assessment, and a thank-you the day after an interview. |
| **stats** | Shows the funnel (evaluated, applied, responded, interview, offer) with response rates, plus applications by region and source. |
| **digest** | `data/digest.html`: your CV and its ATS score, your pipeline, visa jobs, and one section per region with LinkedIn, Indeed, Seek, Bayt, Naukrigulf, GulfTalent, Dubizzle and other search links. |
| **dashboard** | Live tracker at `http://127.0.0.1:8765`, modelled on career-ops' dashboard: funnel numbers, tabs (Pipeline, New matches, Follow-ups due, Mail, Assessments, Closed, All), search, region and visa filters, sorting, and a side panel with the evaluation report, job ad, CV and cover letter PDFs, the next step, and a status changer (same as `hunter mark`). **Add job** reads a job from its link, or takes its pasted title and description when a site blocks reading, and each job has **Self apply** (above), **Quick-tailor CV** (reorders your master CV for that ad, adding nothing) and **Tailor with Claude** (copies the command for full tailoring). Each job also has a **Cover letter** box: **Write / Edit cover letter** opens an editor (starting from a draft that quotes your best-matching CV bullets, adding nothing), **Save and build files** writes the PDF, Word and text files to attach, **Copy text** is for forms with an "Enter manually" box, and **Cover letter with Claude** copies `/job-hunter cover <id>`. Jobs with a letter show a *cover letter* chip in the list. The Career sites tab has **Job searches** (ready-made searches per region on LinkedIn, Seek, local job sites and visa-sponsor boards, ads that mention a visa first, opened in your own browser), **Regions** (add or remove the regions search keeps), **Add site** and **Remove** (saved in `data/sites.yaml`; `config.yaml` is left as you wrote it) and links to employers such as e& and du and your job sites. The Skill gaps tab has an **Add to CV** button: confirm you really have the skill, and it goes into `cv.yaml` and rebuilds your master PDF (backups in `data/cv-backups/`). Keys: `/` search, `j`/`k` move, `o` open posting, `r` reload. Local only; stop it with Ctrl+C. |
| **cv-check / update-cv** | `cv-check` gives the ATS score and keyword gaps against your jobs. `update-cv` attaches the newest CV on each career site (by-hand sites open in your own browser instead) and can fill the open form with your basic details or one experience, qualification or certificate; you click Save. `profile-kit` is a page with copy buttons for anything it can't fill. |

### What it will not do
- **Submit an application without your yes, or send a message.** It drafts and fills; you approve each application, and you send messages yourself.
- **Invent anything.** Tailored CVs and letters can only reword `cv.yaml`, and the build refuses new facts.
- **Read or fill sites that ban automated tools, or solve CAPTCHAs.** On other sites you sign in once in the tool's browser (`data/browser-profile`) and it remembers you. On Windows only your account can open that folder.

## Setup (Windows, Python 3.10+)

```powershell
cd job-hunter
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium      # only needed if you don't set browser.channel: chrome
copy config.example.yaml config.yaml     # search settings + autofill details
copy cv.example.yaml cv.yaml             # your master CV
copy profile.example.md profile.md       # target roles, regions, visa needs, dealbreakers, salary
python -m hunter cv build                # -> output\<Name>_<Role>_CV.pdf, set it as profile.resume
```

`config.yaml`, `cv.yaml`, `profile.md`, `story-bank.md`, `cv/`, `data/`, `output/` and `applications/` are git-ignored, so your personal data never reaches GitHub.

## Daily use

**In Claude Code, opened in this folder:**
```
/job-hunter scan                 # today's new jobs, closed postings dropped, follow-ups due
/job-hunter <paste a job URL>    # evaluate -> tailored CV -> cover letter -> answers
/job-hunter evaluate 62f55eab    # just the evaluation for a tracked job
/job-hunter batch                # shortlist this week's jobs, draft answers, prefill the forms
/job-hunter followup             # draft today's follow-ups
/job-hunter interview 62f55eab   # interview prep + mock interview
/job-hunter mail                 # employers' replies and what to do about them
/job-hunter assessments          # AI interviews and tests: what is due, with practice
/job-hunter patterns             # what's working, what to change
```

**In the terminal.** Run these with `.\.venv\Scripts\python.exe -m hunter …`, or activate `.venv` first and use `python -m hunter …`:
```powershell
python -m hunter search                  # fetch + score, opens data\digest.html
python -m hunter search --days 7         # only postings from the last 7 days
python -m hunter add <url>               # a job you found (LinkedIn: --text-file jd.txt)
python -m hunter inbox                   # every URL in data\pipeline.md
python -m hunter live                    # drop closed postings
python -m hunter list --region Australia --visa
python -m hunter apply 62f55eab          # guided apply with that job's tailored CV and answers
python -m hunter apply --top 20 --min-score 60   # work through your best new matches
python -m hunter mark 62f55eab applied   # then responded / assessment / interview / offer / rejected
python -m hunter followups               # who to nudge; --done <id> after you send it
python -m hunter stats                   # funnel + by region / source
python -m hunter cv build                # rebuild your master CV PDF
python -m hunter cv-check --job 62f55eab # ATS + keyword match for one job
python -m hunter update-cv               # attach the new CV and fill profile sections on each career site
python -m hunter update-cv --site dubizzle   # just one site
python -m hunter profile-kit             # page with copy buttons for your profile details
python -m hunter digest                  # rebuild the HTML page without fetching
python -m hunter watch                   # new notices on employers' vacancy pages (--test-notify to try it)
python -m hunter mail                    # check Gmail for replies, job alerts and codes (connect it in the dashboard first)
python -m hunter assessments             # list AI interviews and tests; add "2 done" to mark number 2 completed
python -m hunter dashboard               # live dashboard in your browser (Ctrl+C to stop)
python -m hunter retag                   # re-check stored ads for visa / foreign-worker signals
python -m hunter cv tex [--data applications/<id>/cv.yaml]   # ATS-safe LaTeX for Overleaf
python -m hunter cv import <overleaf.pdf> --job <id>          # check + link the PDF you edited in Overleaf
```

During `apply`, at each job:
- **Enter**: autofill the current page. Click the site's *Apply* button first if the form is on the next page.
- **a**: mark the job applied after you submitted it. **s**: skip it. **l**: save it for later. **q**: quit.

## Connect Gmail (optional, read-only)

The dashboard's **Mail** tab shows employers' replies, new jobs from your alert emails, and codes or links you need to confirm.

1. Open the **Mail** tab and follow its steps. You create a free Google Cloud project of your own, turn on the Gmail API, set the
   project to Personal mode and create a **Desktop app** client.
2. Click **Connect Gmail** and allow it to view your email. The permission is `gmail.readonly`, so Google refuses to send, change or
   delete anything.
3. While the dashboard runs, it checks every 10 minutes and shows Windows notifications. Run `Install-MailTask.ps1` to do the same
   when the dashboard is closed. `python -m hunter mail` checks once, and `mail --again` sorts the last 90 days afresh.

Only mail that looks like job mail is opened. The tracker keeps the sender, subject and one sentence, never the whole email or a code.
A job's status changes only when you click. **Disconnect** gives the key back to Google and clears the list.

### Assessments

The **Assessments** tab lists AI interviews and tests found in that mail, as **Due**, **Completed** or **Reviewed**. The deadline is the
earliest one the email gives; correct it with **Deadline**. You get a Windows notification a day before and 3 hours before. An
employer's "thanks for completing" email moves a test to Completed, and a rejection, interview or offer moves it to Reviewed; the
buttons do the same by hand. `python -m hunter assessments` lists them. Job Hunter never opens or takes a test for you.

## Run the search every morning (Task Scheduler)

```powershell
schtasks /Create /SC DAILY /ST 08:00 /TN "JobHunter" /TR "cmd /c cd /d D:\path\to\job-hunter && .venv\Scripts\python.exe -m hunter search"
```

To check for new vacancy notices at 09:00 and 18:00, open PowerShell as administrator in this folder and run `.\Install-WatchTask.ps1`. If the PC was off at those times, the check runs when it is next available.

## Tips
- The job APIs are mostly remote boards. For Dubai, New Zealand and Nepal, use the search links in the digest and put what you find in `data/pipeline.md`. You can also add companies hiring there to `greenhouse_boards` or `lever_companies`, using the slug after `boards.greenhouse.io/` or `jobs.lever.co/`.
- Fill in the salary table and dealbreakers in `profile.md`, so evaluations can judge pay and stop on your hard limits.
- Add companies you never want to see to `blacklist` in `config.yaml`.
- If a keyword returns no jobs, add synonyms such as `sysadmin`, `M365 administrator` or `site reliability`.
