# Mode: assessments (AI interviews and tests)

1. `hunter assessments` lists them with their deadlines: Due, Completed, Reviewed, Missed or Not doing. If Gmail is connected, run
   `hunter mail --no-notify` first.
2. Lead with anything due within two days, with the time and how long is left.
3. Offer practice: questions from the job's `interview.md` (write it with `modes/interview.md` if it's missing), one at a time, with
   feedback. The answers in the real test must be the user's own: never open, take or answer one, and never write answers to paste into it.
4. When the user tells you:
   - finished: `hunter assessments <number> done`
   - the employer answered: `hunter assessments <number> reviewed --result "<what they said>"`, and `hunter mark <id> <status>`
   - another deadline: `hunter assessments <number> date --due "2027-01-15 17:00"`
   - not doing it: `hunter assessments <number> skipped`

Personality tips after an AI interview aren't the employer's answer: leave it Completed.
