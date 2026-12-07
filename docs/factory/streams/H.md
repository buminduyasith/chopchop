# Stream H: the dashboard (notes)

## What I built

All in `skills/dashboard/`.

- `scripts/dashlib/factory.py` (new): the factory views. It only reads files, in the shapes of
  CONTRACTS section 5. A missing, half-written or odd file gives None (no data yet), never an error.
- `scripts/dashlib/data.py`: every path comes from `chopchoplib.layout` now (no `stage.paths()`).
  Features are listed from `layout.workspace(ws).feature_dirs()`, so v1 (in `_chopchop/`) and v2
  (in `features/`) both show. The system map is read from `notes/` (v2) or `system/` (v1).
- `scripts/dashlib/watch.py`: watches `features/<NNN-...>/` (v2), `lessons/` and `notes/` too.
  The "changed" message has a new `lessons` flag.
- `scripts/chopchop_dashboard.py`: `GET /api/lessons` and `POST /api/lessons/<id>`.
- `assets/dashboard.html`: the line, Scope, Build reviews, Proof, Land, Lessons, the waiting list.
- `tests/factory_fixture.py` (a v1, a v2 and a bare v2 feature, lesson files, in the 5.x shapes)
  and `tests/test_factory.py` (45 tests, server side and page functions run in node with a tiny
  fake DOM).

## Data the page gets

`/api/features` rows have new keys: `layout` (1 or 2), `factory` (bool), `line`.
The home answer has `waiting` (the waiting list) and `lessons` (`{mode, open}`).

`line` = `{stations: [{id, label, state, gate, who, parts?}], at, factory, waiting_on, waiting_who, part}`.
Stations: intake, triage, design, spec, build, land. `state`: done, now, waiting, todo, skipped.
`gate` on triage, design and spec: you, lead, agent, none (v2 from `cfg.gate(doc, "factory", size)`,
size from the triage result; v1: you, lead, you). Build has `parts`: tasks, code, proof.

`/api/feature/<n>` adds: `paths` (`{requirement, scope, triage_notes, design, options, spec, proof,
land}`: paths inside the feature folder), `scope` (5.1), `reviews` (`{task id: report}`, 5.3),
`land` (5.4), `proof` (5.6), `numbers` (5.7), `lessons` (this feature's open proposals). `docs` is
in line order and each has a `station`. `gates` has `gate_who`, `station` and `path`.

`/api/lessons`: `{mode, script, proposals, candidates, decided, log: {raw}, trend, how}`.
`POST /api/lessons/<id>` body `{"action": "take"}` or `{"action": "drop", "why": "..."}`: runs
`skills/lessons/scripts/chopchop_lessons.py --take ID` or `--drop ID --why TEXT` with
`CHOPCHOP_HOME` set to the workspace, cwd the project folder. Same rules as the notes POST (JSON,
256 KB, no Origin or our own). 400 for a bad id, action or a no without why. 409 with the command
when the script is missing or says no.

Public Python functions (in `dashlib.factory`): `line(row, fl, cfg, size, proof)`, `doc_paths(fl)`,
`scope_view(fl)`, `review_report(path)`, `review_reports(fl, ids)`, `land_view(fl)`,
`proof_view(fl)`, `numbers_view(fl)`, `inbox(ws)`, `open_proposals(ws, cfg)`, `trend(ws)`,
`lessons(ws, cfg)`, `decide(ws, id, action, why)`, `waiting(ws, rows, cfg, lands)`.

## Decisions

1. **The line comes from `stage.read()`.** I map both the v2 stage values (CONTRACTS 6.2: intake,
   triage, design, spec, build, proof, land, done) and the v1 ones (groom and brief to triage,
   tasks to build, prs to land) to the six stations. `proof` is the last part of build. groom with
   no requirement file is intake. A legacy feature (groom and brief skipped) shows intake and
   triage as skipped.
2. **Until stream A's milestone 2 lands, `stage.read()` reads v1 paths only.** A v2 feature then
   shows a wrong station (the fixture's v2 feature says "design"). I did not copy A's logic into
   the dashboard. Once A moves `stage.read()` to the layout, the line is right with no change here.
3. **Factory mark:** a feature is "factory" when it uses the v2 layout, or when `stage.read()` says
   `line: "factory"`.
4. **v1 looks as today.** v1 keeps its tab names (Brief, Tasks, Review), its document keys
   (`brief`, `grooming`, `check`, `comments`) and has no Proof tab unless it has proof data. v2
   says Scope, Build, Land. The tab ids in the URL did not change (`#/f/2/doc/brief`, `/tasks`,
   `/review`), so old links work; `/proof` is new.
5. **Land replaces the Review tab when `land.json` exists.** The old comments view (work/comments,
   the comments skill) still shows below it when it has threads, and alone for v1 features.
6. **Waiting list kinds:** `gate` (you, the lead or the BA at triage, design or spec), `comment`
   (a `to_you` comment in land.json), `task` (a stopped task), `turn` (any other wait on a person,
   like v1 review comments), `lesson` (a `proposed` lesson in `ask` mode). Each has `do` (one
   sentence) and `say` (what to type). A feature with a `to_you` comment is not listed as a gate too.
7. **Lesson proposals** are inbox files with `state: proposed`, shown only when
   `cfg.lessons()` is `ask`. `candidate` files are counted, not decided (the retro turns them
   into proposals). The page never writes a lesson: the yes and no go through the lessons script.
8. **The numbers over time** are read from each feature's `work/numbers.json` (5.7), oldest first,
   as a table with a small bar trend per number. I did not call stream G's trend function, so
   there is no import of a module that may not exist.
9. **The lessons log** is shown as plain text, so the page keeps its three places that take HTML.
10. Fixed a bug on the way: the "Decide on the review comments" card never showed (an `else if`
    sat inside a comment in `actionSteps`).

## Checks

- Every skill's tests pass (see the final report).
- Checked in a real browser on the fixture: home with the waiting list, the line on a v1 feature,
  the scope page, Land, the task drawer with its review report, Proof, Lessons. No console errors.
- No long dash in the page, the scripts or SKILL.md.

## Not done

- The line of a v2 feature is only right once stream A's `stage.read()` reads the layout
  (decision 2).
- The home page reads `land.json` once per feature for the waiting list. 63 features take well
  under a second here; there is no cache.
- No "Lessons" link from a lesson's source feature page other than the waiting list and the nav.
