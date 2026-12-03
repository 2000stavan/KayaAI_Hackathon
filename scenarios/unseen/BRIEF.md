# Brief for the person writing Foreman's unseen jobs

Thank you for helping. Please read only this page; don't look at the code or prompts.

## The project
Project Alpha is a **fictional** data center build (a 12 MW shell plus the first data hall). It's 11 January 2027.
Foreman is an assistant for the project manager. It can see:
- **Submittals**: 15 vendor document packages (shop drawings, product data) with due dates and status. Some are late.
- **Purchase orders**: 6 orders for big equipment (switchgear, transformers, generator, UPS, chillers, computer room AC units) with promised delivery dates.
- **Schedule**: 25 activities from roofing to the data hall's integrated systems test, with two milestones that have target dates (permanent power energized; data hall 1 ready for service).
- **Vendors and people**: 8 fictional companies and their contacts, plus our own project team (project manager, project engineer, site superintendent, MEP coordinator).
- **Mailbox**: about 16 recent emails with vendors, including promises like "we'll send it by Friday".

## What Foreman can do
Read any of the above; work out schedule impact (what a late item does to the milestones); track promises made in emails;
email vendors or our team (only after the PM approves each email); update a submittal's status in the log; write drafts
without sending them; add internal notes. It works across simulated days, waiting for replies and chasing again.

## What we'd like from you
Write **5 jobs** a project manager might hand an assistant, in your own words, one per line, in `jobs.json` (copy
`jobs.template.json`). Mix them up: questions, things to do, things to chase. **Make at least one job something you
think Foreman can't do.** Don't make jobs about things outside this project. Please don't share them with the team
before they're run: they're run once, exactly as written, and graded honestly, including failures.
