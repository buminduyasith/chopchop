# Stream C: triage, notes

## What I built

- `skills/groom/scripts/chopchop_groom.py` now asks `layout` for every path and `config.load()`
  for settings (v1 too). It sends a v2 feature (a folder in `_chopchop/features/`) to the new
  triage commands. v1 features run the old groom flow, unchanged.
- `skills/groom/scripts/triage.py`: the triage core. Verdicts, the merge of checker reports, the
  checks, the ready rule, answers that move stories, decide mode, changed stories, lesson
  candidates, `work/triage.md`, and the `scope.md` checks.
- `skills/groom/scripts/triage_cli.py`: the commands for v2 features, each printing `Next:`.
- `skills/groom/templates/scope.md`: the scope template.
- `skills/groom/tests/test_triage.py`: 23 tests on a v2 feature. The 15 v1 tests are unchanged.
- `agents/groomer.md`: jobs `triage` (verdicts) and `scope` (writes scope.md), plus the old
  `groom` job.
- `skills/groom/SKILL.md`: a "New features: triage" part. Steps 2 to 7 stay for v1.

## CLI other streams can call (`skills/groom/scripts/chopchop_groom.py`)

All take `[REF] [--workspace PATH] [--json]`. Exit 0 ok, 1 not ready (scope), 2 bad input.

| Command | What it does (v2) |
| --- | --- |
| `--prepare` | where triage stands, `next`, `tracker_changes`, `recheck`, helper settings, files |
| `--findings DIR\|FILE` | merge the groomer reports (a folder of `<repo>.json` works), check, save |
| `--questions dev\|ba\|all` | open questions; `ba` prints the list to paste |
| `--answer Qn --text "..." [--by dev\|ba] [--assume] [--verdict fits\|extra]` | one answer |
| `--answers FILE` | many answers; `{"id", "ask": "ba"}` hands one to the BA |
| `--ask-ba Q1,Q2`, `--add-question --story ID --text ... --why ...`, `--round` | as v1 |
| `--changed` | the stories changed in the tracker: open them again, reopen the gate |
| `--scope` (or `--brief`) | start scope.md (refused while not ready), or check it |
| `--approve "Name" [--note ...]` | the scope gate. The factory script calls this |
| `--feedback "notes" [--by Name]` | notes on the scope: it is written again and approved again |
| `--status`, `--mode locked\|open` | as v1 |

Python, for the factory or the dashboard: `triage_cli.run(args, ws, feature, cfg)`,
`triage_cli.start_idea(feature, text, title)`, `triage.load(fl)`, `triage.tech_words(text)`.

## Files (v2)

- `layout.triage_json` (`work/triage/triage.json`): CONTRACTS 5.1. Extra working fields:
  `size_why`, `has_states_why`, `rounds`, `researched`, `summary`, `risks`, `suggestions`,
  `hashes` (one per story, to see a change), `feedback`, `idea`. A story may also carry `was`
  and `moved_by` (moved by answers), `recheck` (changed in the tracker), `removed`. A question
  also carries `guess`, `moves` (option text to verdict), `moves_to`, `on`.
- `layout.triage_notes` (`work/triage.md`): front matter `status` (researching, rechecking,
  questions, waiting-ba, ready, scoped), `ready`, `size`, `has_states`, `clash`, `unclear`,
  `open_dev`, `open_ba`, `questions`, `rounds`.
- `layout.scope` (`scope.md`): front matter `title`, `status` (draft, approved), `size`,
  `has_states`, `mode`, `version`, `created`, `updated`, `approved_by`, `approved_on`,
  `changed_since_approval`, `hash`, `notes`.
- `work/triage/reports/<repo>.json` and `work/triage/findings.json` (the merged reports).
- Lesson candidates in `lessons/inbox/`, CONTRACTS 5.5, signal `answered_question`, lands in
  `notes/learned.md`. Only for an answer a person gave, only for v2, never when
  `cfg.lessons()` is `off`.

## Events

`intake` (an idea started, the stories changed), `scope` (stories checked, scope started, ready
for approval, notes, reopened), `question`, `answer`, and `approve` with `gate: "scope"`.

## Decisions

1. v2 lives in two new files next to the old script, so v1 stays as it was.
2. A question to the BA has `ask: ba` and `state: to_ba` from the start. `open` means it waits
   for the developer. So `open.dev` counts `open` and `open.ba` counts `to_ba`.
3. An answer moves a story when its last open question closes: to `extra` when an answer cuts it
   (an option `{"text", "verdict": "extra"}`, or `--verdict extra`), else to `fits`. The story
   keeps `was` and `moved_by`. A new question on a fitting story makes it `unclear` again.
4. Every question must name a `clash` or `unclear` story, and every such story needs one. Every
   verdict but `unclear` needs evidence. These are exit 2, not warnings.
5. In `locked` mode a checker may not mark a tracker story `extra` (the BA owns the stories). It
   asks the BA, with an option that cuts it.
6. New gaps are `NEW-1`... in a report; the script gives them `GAP-n`. The same gap text from two
   repos becomes one gap.
7. Merging one story from two repos: the worst verdict wins (clash, unclear, fits, gap, extra);
   the biggest size wins; `has_states` is true if any repo says so.
8. `decide` mode: every question needs a `guess`; `--findings` takes each guess as assumed at once.
9. A changed story: requirement.md is hashed per story at triage time. `--changed` makes a
   changed or new story `unclear` with `recheck: true` (so the ready rule holds it), cuts a
   removed story (`extra`, "It is no longer in the tracker."), and marks an approved scope
   `changed_since_approval`.
10. scope.md: the first part (Summary, What you get, What you see, How to use it) may have no
    technical words. Backticks, file names, code names and a word list (API, endpoint,
    database, column, JSON...) are errors. Rules without an example are a warning.
11. Feedback is kept in `triage.json`. A note is done once `--scope` sees the body changed since
    the note. `--approve` refuses while a note is open.
12. Helper settings for v2 come from `cfg.agent("groomer")` (analyst) and
    `cfg.limit("helpers_at_once")`. An old-shape config keeps the `explorer` role as before.

## Not done, and for other streams

- Stream A: the stories skill still writes `requirements/requirement.md` (v1 path) on ingest,
  and `--idea` and `--rules` go through it. Until it writes `layout.requirement` for features in
  `features/`, a new idea becomes a v1 feature, and `--rules` on a v2 feature would add a
  `requirements/` folder (which flips it to v1). My code is ready for it: `cmd_idea` calls
  `triage_cli.start_idea` when the new folder is v2.
- Stream A: `stage.py` reads only v1 files today. For v2 it should read `layout.triage_json`
  (`ready`, `open`, `size`) and the scope front matter. `triage.json` `ready` is the ready rule.
- `--auto` in the skill works on v2 with `--answer --assume` and `--ask-ba`; I did not add a
  separate path for it.
- No eval for triage yet.
