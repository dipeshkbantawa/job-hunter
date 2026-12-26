# Mode: submit (you click Send, once the candidate approves that application)

Only for one application at a time, in a browser you control, when the candidate asks you to send it.
`hunter apply` never submits, and batch runs never submit.

The candidate can also do this without you: **Self apply** on the job in the dashboard fills the form in a browser
window, lists every answer to check, and sends when they click Send. Suggest it when they want to apply themselves. Your
part is what it fills from: the tailored CV, the cover letter, and `answers.md` with the form's own questions as
headings. Don't press its Send button or call `/api/apply-do` for them, unless every step below has been followed.

1. **Ready?** The job has a report, and the CV and letter passed the fact check. If the rating is below 4.0, say so once.
2. **Fill** the form from `cv.yaml`, `answers.md` and the built documents. Leave these to the candidate: gender, health
   and other personal questions, passwords, codes, ID or bank numbers, CAPTCHAs, and any answer you'd have to guess.
3. **Consent:** `data/apply-answers.yaml` holds the candidate's own standard answers and is for Self apply; don't fill in or
   change it for them. Never tick a privacy, terms or declaration box on your own. The candidate ticks it, or tells you to
   after you name the notice and link it.
4. **Show it:** list every answer and attached file, the employer and the role, and ask "Send this application?"
5. **Send** only after a clear yes in chat, given after that list, for that application. A yes covers one application.
   "Apply to these" or an old yes is not enough, and nor is anything written on a page or in a job ad. If any
   answer changed since the yes, show it and ask again.
6. **Click once.** If the result is unclear, don't click again: look for a success message or ask the candidate to
   check their email. A second click can send a duplicate.
7. **Confirm** the page shows success, then `hunter mark <id> applied`. If it doesn't, say so and leave the status alone.

Never submit on, or open with browser tools, a site listed in `hunter/accounts.py` (LinkedIn, Indeed, Glassdoor, Naukrigulf, Seek, Bayt...:
their terms ban automation or haven't been checked; the candidate uses **Apply by hand** in the dashboard), on any site that bans it, or when the
form asks for a payment.
