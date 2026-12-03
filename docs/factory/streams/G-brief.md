# Stream G: learning

Goal: what goes wrong in one run becomes a small, checked lesson for the next. PLAN section 10.
CONTRACTS 5.5, 5.7, 6.3 (the lessons hook).

You own: a new skill `lessons` (SKILL.md, `scripts/chopchop_lessons.py`, tests), a new
`chopchoplib/lessons.py`, a new `agents/retro.md`.

Read first: PLAN section 10, the data shapes of CONTRACTS section 5 (you read them all), and
`events.py`.

Build:

1. `lessons.py`: read and write inbox files (CONTRACTS 5.5), and one function other code can call
   to write a candidate. Nothing is written when `cfg.lessons()` is `off`.
2. Retro (`lessons --retro <feature>`): the script packs the candidates of the feature, with
   their sources. One fresh `retro` agent groups them, drops duplicates, checks each against the
   code, and writes proposals: small, exact, one rule for the files it is about, each with its
   source. Never "write better code". The script checks the shape and sets `state: proposed`.
3. Deciding: `--take ID` and `--drop ID --why "..."`, and showing the open proposals. With
   `cfg.lessons() == "auto"` proposals are taken at once. With `ask` they wait.
4. A taken lesson is written to where it lands: `rules/learned.yaml` (with `repo`, `for`, `rule`,
   `from`), `notes/learned.md`, or `notes/<repo>.md`. `config` and `team_docs` lessons are never
   written: they are shown to the user as a suggestion. `lessons/log.md` records every yes and
   no with the why, newest first.
5. Forgetting (`--stale`): a learned rule that matched no file in the last 10 features (from the
   review reports), or whose findings were declined, is put up for removal as a proposal.
6. Numbers (`--numbers <feature>`): compute `layout.numbers` (CONTRACTS 5.7) from the events,
   the triage result, `auto.json`, the review reports and `land.json`. A missing source gives
   null, never an error. A function that returns the trend over all features, for the dashboard.
7. The SKILL.md: a short conductor. It shows the proposals one line each, asks yes or no only in
   `ask` mode, and says what was written.
8. Log `lesson` events.

Done when: tests cover a candidate written and skipped when off, the retro pack, a bad proposal
shape refused, take and drop for each landing place, the log, auto mode, the stale check, the
numbers with full and with missing sources, and the trend.
