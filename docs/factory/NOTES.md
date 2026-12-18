# Factory: notes per part

## Summary

- **What:** for each part of the factory line: the functions and commands other code may call, the
  data keys that go beyond `CONTRACTS.md`, and the decisions made while building it, with the why.
- **Why:** `PLAN.md` says what to build and `CONTRACTS.md` says how the parts fit. This file keeps
  the smaller decisions, so nobody has to dig them out of the code or decide them twice.
- **Where it comes from:** the factory was built by eight agents in parallel, one "stream" each.
  Each left notes when it merged (2026-12-03). This file is those notes with the build diary
  taken out. The full notes are in the git history, in `docs/factory/streams/`.
- **Read it as:** a reference. The text is from the merge and was not checked against the code
  again. Where it and the code differ, the code is right.

Where the text says "stream" and a letter, read it as the part:

| Stream | Part |
| --- | --- |
| A | Foundation: layout, config, stage, factory, init |
| B | Git model: worktrees, branches, PRs |
| C | Triage (the groom skill) |
| D | Rules and review |
| E | Land |
| F | Proof |
| G | Learning (lessons) |
| H | Dashboard |
| I1, I2 | The two integration passes after the merge (fixes, tests, evals, docs) |

## Foundation: layout, config, stage, factory, init

### API

```python
from chopchoplib import layout, config as configlib, features, stage, migrate

w = layout.workspace(ws)            # Workspace: config, rules_all, rules_for(repo), rules_learned,
                                    # notes_dir, system_map_json/_md, repo_notes(repo), learned_notes,
                                    # team_decisions, lessons_inbox, lessons_log, worktree(feature, repo),
                                    # features_dir, version, feature_dirs(), new_feature_dir(name)
fl = layout.feature(folder)         # or feature.layout. requirement, scope, triage_notes, triage_json,
                                    # design, design_dir, options, architecture, flow, spec, spec_json,
                                    # tasks_dir, proof, proof_data, land, land_json, comments_dir,
                                    # review_report(tid), numbers, events, auto, dropped, workspace,
                                    # gates, scope_gate, gate_doc(gate), documents(), version, is_v2
layout.detect(folder); layout.feature_of(path)

cfg = configlib.load(ws)            # strict=False keeps defaults and lists cfg.errors
cfg.base_branch(); cfg.tracker(); cfg.repos(); cfg.repo(name)   # Repo: path, knowledge,
                                    # listed_knowledge, checks, agents
cfg.knowledge(repo=None); cfg.gate(doc, line, size); cfg.gates(); cfg.questions()
cfg.review_policy(); cfg.reviewers(); cfg.proof(); cfg.land(); cfg.lessons()
cfg.agent(role, repo=None); cfg.limit(name); cfg.branches(); cfg.dashboard(); cfg.auto_options()

features.all_features(ws); features.new_folder(ws, number, key, title)
stage.read(feature, cfg=None)       # stage, waiting_on, next, gate, gates, size, stages, layout, ...
stage.paths(feature); stage.triage_size(feature); stage.SHORT_FORM
stage.proof_view(fl), stage.land_view(fl), stage.lessons_view(ws, fl)   # the station readers
stage.STATION_FILES                 # a station is on when its file exists; tests may patch it
migrate.workspace_v1_to_v2(ws); migrate.feature_v1_to_v2(folder); migrate.needs_move(ws)
```

CLI:

```
chopchop_factory.py --where ["text"] [--json] [--no-dashboard]
chopchop_factory.py --list [--json]
chopchop_factory.py --approve REF scope|brief|design|spec --by NAME [--result ...] [--note ...]
chopchop_factory.py --reviewed REF GATE --by AGENT
chopchop_factory.py --feedback REF GATE --note "..." [--by NAME]
chopchop_factory.py --drop REF --why "..." [--by NAME]
chopchop_init.py --write answers.json | --check | --move-to-v2 | --detect
chopchop_design.py --scaffold [--size small|medium|large]   (default: the triage size)
```

### Decisions

- **A v1 workspace stays v1 until init moves it.** New features in it are v1, and its notes and
  system map stay in the v1 places. Otherwise the sample project that every stream's tests use
  would turn v2 halfway, and scripts not moved yet would break. `init --move-to-v2` (or
  `migrate.workspace_v1_to_v2` in a test) makes it v2.
- **v2 marks win in `layout.detect`.** A stray `requirements/` folder made by a script that still
  builds v1 paths never turns a v2 feature into v1.
- **v2 places for files the plan did not name:** triage notes `work/triage.md`, triage state
  `work/triage/`, design data and `options.md` in `work/design/`, proof data
  `work/proof-data.json` (`work/proof.json` stays the spec's sign-offs), numbers `work/numbers.json`,
  review reports `work/reviews/<TID>.json`, dropped `work/dropped.json`.
- **The old config never fails a run.** Its odd values are warnings, as before. The new shape is
  strict: a wrong key or value stops every command with its line.
- **A station is on when its code is installed** (`stage.STATION_FILES`). Until then the feature
  moves as it does today, so the line works before streams E, F and G land.
- **An `agent` gate** waits on an agent's review mark (`--reviewed`); **`none`** passes when the
  document exists. Small work with `small_work_skips_lead` gives the design gate to you.
- **Gate feedback** goes through `--feedback` so it is logged and kept as a lesson candidate
  before the document's skill changes the document.
- Init writes old settings that have no place in the new shape as comments, and says so
  (`Dropped:`), so nothing is lost silently.

## Git model: worktrees, branches, PRs

### API

`chopchoplib.worktrees`:

| Function | Returns |
| --- | --- |
| `path(ws, feature, repo)` | the worktree path (may not exist) |
| `work_path(ws, feature, repo, repo_path)` | the worktree when it exists, else `repo_path` |
| `make(ws, feature, repo, repo_path, branch, base, start=None)` | `{"status": created\|exists\|failed, "path", "branch", "message", "branch_made"}` |
| `find(ws, feature, repo, repo_path=None)` | `{"repo", "path", "branch", "registered", "pending"}` or None |
| `list_all(ws, feature=None)` | every worktree folder under `.worktrees/` |
| `sync(where, branch)` | "up to date", "no remote", "merged the latest origin/<branch>"; raises `gitops.GitError` on a conflict (merge undone) |
| `remove(ws, feature, repo, repo_path=None)` | `{"status": removed\|gone\|kept\|failed}`. Keeps the branch. Keeps a dirty worktree |
| `cleanup(ws, feature, repo_paths=None)` | **for stream E after a merge**: removes every worktree of the feature, keeps the branches |
| `model(feature, auto_state=None, repo_paths=None, build_branch=None)` | `"worktree"` or `"build"` |

`chopchoplib.gitops` (new): `push(path, branch)`, `recent_subjects(path)`, `commit_style(path)`
(`{"conventional": True|False|None, "examples": [...]}`), `fit_subject(subject, style)`,
`pr_template(path)`, `gh_ready()`, `gh(path, *args)`, `find_pr(path, head, base)`,
`open_pr(path, head, base, title, body_file, draft)`, `edit_pr_body(path, url, body_file)`.

`chopchop_auto`: `merge_order(run)`, `pr_links(run, name)`, `record_pr(run, ws, name, url)`,
`write_pr_file(run, name, done)`. `work/auto.json` in the worktree model has `git_model`,
`pr_into`, and per repo `worktree: true`, `repo_path` (the user's checkout), `path` (the worktree).

`chopchop_code.work_path(ws, cfg, feature, name)`: `(path, options)` for a task's repo.

### Decisions

- The model is decided in this order: `auto.json` (a run that started one way stays that way),
  then `git_model` in `plan.md`, then a v1 folder is `build`, then a build branch that already
  exists in a repo is `build` (a v1 feature moved to v2 by init), else `worktree`.
- In the worktree model the branch is not pushed when it is made, only when the PR opens.
  `--no-push` has no effect there.
- A branch checked out in another folder is refused with a clear message. `--force` worktrees
  (two checkouts of one branch) are never used.
- Commit style: with fewer than 3 commits the style is unknown and the subject stays as the
  builder wrote it. A subject typed with `--message` is never changed.
- PRs are opened with `gh` only. No `gh`, or `gh` fails: the run says so and a person opens it
  (`--pr repo url`), as before. `auto.pr: push` still means a person opens them.
- The PR file `work/auto/pr-<repo>.md` keeps the title on the first line; `pr-<repo>.body.md` is
  the text without it, for `gh`.
- Template filling: headings that ask for a summary, testing or links get chopchop's parts;
  other headings and checklists stay; HTML comments go; the rest goes under
  "Details from chopchop" at the end.
- Merge order: a repo whose spec package (or task) another repo depends on goes first. Ties:
  spec package order, then lowest wave, then name.

## Triage (the groom skill)

### CLI (`skills/groom/scripts/chopchop_groom.py`)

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

### Files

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

### Events

`intake` (an idea started, the stories changed), `scope` (stories checked, scope started, ready
for approval, notes, reopened), `question`, `answer`, and `approve` with `gate: "scope"`.

### Decisions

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

## Rules and review

### API

```python
from chopchoplib import rules, review
rules.base()                                   # [{"id", "group", "text"}] x 18
rules.load(ws, repo, repo_path=None, strict=True)   # RuleSet; RulesError with file and line
rules.match(ws, repo, files, repo_path=None)   # CONTRACTS 5.2 shape
rules.brief_lines(match), rules.base_lines(match)
rules.matched(match), rules.base_on(match), rules.rule_by_id(match, rid)
rules.glob_match(glob_or_list, path)
rules.reviewers_for(cfg.reviewers(), repo, files)   # adds "files" to each picked reviewer
rules.context(ws, repo, files, repo_path=None, touches=None)
    # {"match", "policy", "knowledge", "reviewers", "lessons", "agent", "problems"}, never raises
rules.pr_notes(reports)                        # reports: dicts or paths of work/reviews/*.json
rules.write_repeat_candidates(ws, feature_dir, lessons)
review.sort(findings, task_rules, changed, match)   # {"fix", "park", "stop", "note", "problems"}
review.write_round(folder, info, diff, reviewers)   # [{"reviewer", "pack", "findings", "model", "effort"}]
review.load_round(folder)                      # (pack info, findings of every reviewer)
review.build_report(tid, repo, rounds, match)  # CONTRACTS 5.3
review.write_report(path, report)
```

CLI: `chopchop_review.py --rules FILE [FILE ...] [--repo PATH] [--workspace WS] [--json]`.

`chopchop_auto.py --review T02` now prints `Rules:`, maybe `Problem:` and one `Extra:` line per
extra reviewer, and `--json` has `packs` and `rules`. `--sort` prints `, N note` in `Sorted:`
when there are notes.

### Decisions

- A glob with no `/` matches the file name in any folder (like `.gitignore`). Globs ignore case,
  so the example `**/*mapper*.xml` finds `UserMapper.xml`.
- `for:` may be one glob or a list. Missing `for:` means `**/*`. `level:` is case free.
- An unquoted glob (`for: **/*.java`) is a YAML alias error. The message says to quote globs.
- `repo:` is read in any rule file (meant for `learned.yaml`). A rule for another repo is left out.
- `base:` is allowed only in `rules/all.yaml`. An unknown base id is an error.
- Two rules with the same id in one file is an error (with the line and a free id to use).
- `rules.load` is strict (raises). The review and the brief use `strict=False`: a broken file is
  left out, named on a `Problem:` line and in the pack, and the review goes on.
- The rules folder is read for an old config too, so a v1 workspace can add `rules/` and get it.
- The builder brief matches rules against the task's `touches`: plain paths as they are, globs
  through `git ls-files`, plus probe paths for files that do not exist yet (`src/api/**` with a
  rule for `**/*.java` probes `src/api/x.java`). The probe shows as the touch glob.
- A finding that names a base check that is off is dropped (a problem line). A rule id not in
  the pack is kept as an unnamed finding (a problem line).
- A broken `must` rule is a fix even if the reviewer said park, kind `team-rule`. The guard still
  parks it when the file is outside the task. A high `stop` stays a stop.
- Extra reviewers run in round 1. In a later round only the ones that asked for a fix in the
  round before. Their finding ids get their name in front (`security-F1`). Model: the
  reviewer's own `agent`, else `cfg.agent("reviewer")`.
- Base reviewer model: the old `auto.reviewer_model`, else `cfg.agent("code-reviewer", repo)`.
- Review report: only rules that matched a file are listed (a rule with no file was not checked,
  so it should not count as checked in proof). Findings are unique by reviewer, rule, file and
  text across rounds; ids `F1`, `F2`... in report order. `state`: fixed when a later round did not
  find it again, open when it is in the last round. The report is written after every sort,
  also when the task stops.
- Lesson candidates `repeat_finding`: per repo and id, 3 tasks or more, once per feature. Only in
  a v2 workspace (making `lessons/` would turn a v1 workspace into v2), and not when
  `cfg.lessons()` is `off`. `lands_in` is `notes/<repo>.md`.
- `guidelines.md` stays the old-config path. It shows as "Team guidelines" in the brief and pack,
  as before.

## Land

### CLI

```
chopchop_land.py --start [REF]          find the PRs (auto.json, task files, else gh pr list by branch), catch up
chopchop_land.py --refresh [REF]        look once
chopchop_land.py --watch [REF] [--every 60] [--for 1800]   exit 0 move, 2 all merged/closed, 3 quiet, 1 gh failed 3x
chopchop_land.py --status [REF] | --stop [REF]
chopchop_land.py --ready PR
chopchop_land.py --fix-check PR CHECK   then a builder, then --check-done PR CHECK [--file ANSWER]
chopchop_land.py --pack                 then a triager, then --triage FILE
chopchop_land.py --fix-group G1         then a builder, then --commit-group G1 --message "..."
chopchop_land.py --post [IDS] [--yes]
chopchop_land.py --decide ID post|reply|fix|skip [--text "..."]
chopchop_land.py --sync REPO | --merge-base REPO | --merge-done REPO [--message "..."]
Options: --feature REF, --json, --workspace PATH, --settle SECONDS, --branch NAME
```

The stage hook (CONTRACTS 6.3) only needs `land.json`: `state`, `waiting_on`, `text`, and
`state == "merged"`. land.json also carries `next` (`{"who", "cmd", "say"}`) so the factory and the
dashboard can show the move without asking.

### land.json: keys beyond CONTRACTS 5.4

Top level: `feature`, `number`, `me` (gh login), `next`, `groups` (`id`, `title`, `fix`, `files`,
`tries`, `commit`, `brief`), `lessons_written`. PR: `merge_state` (gh mergeStateStatus, lower case),
`head_sha`, `foreign` (lines `sha author: subject` of commits someone else pushed), `merging`,
`merge_brief`. Check: `rerun`, `acted` (the run url chopchop acted on), `brief`, `answer`,
`local_fails`. Comment: `kind`, `thread` (the replies), `hash`, `created`, `updated`, `ready_at`,
`risk`, `tries` (triager tries), `seen_replies`, `posted` (the reply link), `suggested` (the
triager's own verdict), `fix`, `was`, `decided_by`. Readers can ignore all of them.

### Decisions

- The order of moves (`state.decide`): someone else's commits, then a merge in progress or a base
  conflict, then failing checks, then comments to sort, groups to fix, replies to post, then a
  green draft to mark ready. Only then the user's items, then waiting.
- "Wait until the review is finished": inline and review comments are only visible once a review
  is submitted, so they are ready at once. A general comment must be quiet for `--settle`
  seconds (default 120). Bots are ready at once.
- A check is one name in `statusCheckRollup` (the newest run). A failure on the same url chopchop
  already acted on counts as still running. `tries` counts every fix or rerun. At
  `limits.check_tries` the check stops and the feature is `stopped`, waiting on you.
- Flaky: the builder answers `kind: flaky|infra`. The first time gh runs the failed jobs again
  (`gh run rerun --failed`); a pass after that is `flaky` and the PR text says so. A second
  failure with no code cause stops. A check that is not a GitHub Actions run cannot be rerun: it
  stops.
- Risk words: the triager's `risk` flag OR a plain word match on the comment (security, money,
  lost data). Careful on purpose: in a refund feature most declines go to the user.
- The push-back limit counts posted declines per comment thread. A reviewer's new reply after
  ours opens the comment again (our own reply never does).
- A triager answer that fails the checks goes back once (exit 2); the second failure sends that
  comment to the user with the draft as a suggestion. Good items are taken in the same call.
- `land.replies`: `all` posts every checked reply, `fixed` posts fix and part replies only, `ask`
  posts nothing without `--post <ids> --yes`. The user's own words (`--decide reply`) are posted
  as they are, without the checker.
- A group's fix is one commit per repo. The commit sha goes into `{commit}` in each reply, then
  the reply is checked again.
- Base moved: chopchop merges the base in (never rebase, never force) when gh says CONFLICTING or
  mergeStateStatus is BEHIND (the branch must be up to date). Being behind alone is only noted.
- Someone else pushed: fast forward when we have nothing new, else a merge. A refused push says
  "run --sync first".
- Merged: tasks of that repo are set to done, stream B's cleanup is called when
  `chopchoplib.worktrees` has `cleanup`, `remove_feature` or `remove` (called as `fn(ws, feature)`),
  and lesson candidates are written once: `review_fix` (a fix or part with a commit),
  `decline_accepted` (a decline still `replied` at merge), `ci_after_local` (a check fixed in code).
  Nothing when `learning.lessons` is `off`.
- Opening PRs stays with the build loop (stream B's `cmd_pr`). With no PR, land says `opening`.
- No gh: land stops with exit 1 and points to `/chopchop:comments` and its `--ingest` path.
- A closed (not merged) PR makes the feature `stopped`. land never opens it again.

## Proof

### API and CLI

```python
from chopchoplib import proof
proof.pr_section(feature)    # str, the "### Proof" part for the PR text. None until the proof is done
proof.load(feature)          # the proof data (CONTRACTS 5.6), or None
proof.human_path(feature)    # proof.md (v2) or work/proof.md (v1)
proof.section(data)          # the PR part from a proof data dict
proof.spec_items(spec)       # the items the spec match checks
proof.rules_numbers(proof.review_reports(feature))   # {"checked", "broken", "fixed", "notes", "note_lines"}
proof.parse_tests(output), proof.new_tests(diff)
```

CLI (the `next` of `stage.proof_view` is `{"skill": "check", "args": "<n> --proof"}`):

```
chopchop_check.py <n> --proof                    start, or say where it stands
chopchop_check.py <n> --proof --match FILE       the spec-checker's results
chopchop_check.py <n> --proof --built            the builder is back: checks, one commit per repo
chopchop_check.py <n> --proof --no-run | --again
```

`--json` gives `{"step": "match"|"fix"|"done", ...}` with the pack, results and brief paths.

### Decisions

- **v1 proof file.** In v1 `layout.proof` is `check.md`, the design check. So a v1 proof goes to
  `work/proof.md`, and `check.md` is never touched by `--proof`.
- **v2 design check.** In v2 `proof.md` is the proof, so the design check report goes to
  `work/check.md`. Its design files are `design.md`, `work/design/options.md` and `spec.md`.
- **Item ids.** Rules, contracts and journeys keep the spec's ids (`R-1`, `C-1`, `J1`). A file is
  `file:<repo>/<path>`, a test is `test:<repo>/<name>`.
- **`spec_match.rounds`** is the number of spec match runs: 1 when clean, 2 after the extra round.
  `spec_match` is `null` when `proof.spec_match` is false.
- **Where it builds.** The feature worktree (`layout.worktree`) when it exists. Else the repo path
  of `auto.json` on its build branch (or feature branch), else the repo on its current branch.
  The fix round only builds where that branch is checked out. It never switches branches.
  Otherwise the item is listed as not proved.
- **The base** is `cfg.base_branch()`, else `auto.json` `base_branch`. `origin/<base>` is tried too.
- **Checks** for the fix round and the test command: `repos.<name>.checks` (new config), else the
  front matter of the repo notes (`layout.repo_notes`, the code skill's profile).
- **Fix round fails its checks, or the builder is blocked:** nothing is committed, the change is
  left in the repo for a person, and it is listed as not proved. No second try.
- **Commit message:** the builder's `commit` subject, else one in the repo's style
  (conventional when most of the last 10 subjects are).
- **Tests numbers.** `new` is counted in the diff (lines that start a test in a test file).
  `total`, `passed`, `failed` come from the suite's output (unittest, pytest, jest, vitest,
  maven, gradle, dotnet, cargo). Unknown output gives `null`. A failing suite is listed as not proved.
- **Rules numbers.** `checked` is one per rule or base check per task, `off` left out. `broken`
  is a broken check with a finding not `fixed`; a broken check whose findings were all fixed
  counts as `fixed` (an extra key). `notes` counts `note` results (or note lines, the larger).
  A still broken rule is also listed as not proved. Extra keys in proof data: `rules.fixed`,
  `rules.note_lines`, `tests_ran`, `fixes`.
- **PR part.** Numbers and not proved only. The `should` notes come from `rules.pr_notes` (D), so
  they are not repeated here.
- **Lessons.** CONTRACTS 5.5 gives stream F no signal, so the proof writes no lesson candidate.

## Learning (lessons)

### API

| Function | What |
| --- | --- |
| `write_candidate(ws, feature, signal, source, proposal, cfg=None, when=None)` | Write one candidate. Returns the item, or None when `cfg.lessons()` is `off`. Bad shape: `LessonError`. `feature` is a Feature, FeatureLayout, folder or folder name. Logs a `lesson` event. |
| `mode(ws, cfg=None)`, `enabled(ws, cfg=None)` | `ask`/`auto`/`off`. No or broken config: `ask`. |
| `read_inbox(ws, feature=None, state=None)` | Lesson items, oldest first. |
| `open_proposals(ws, feature=None)` | Items with `state: proposed`. For A's `lessons_view` (CONTRACTS 6.3) and H. |
| `find(ws, ref)` | One item by id or a unique end of the id (`001-2`). |
| `retro_pack(ws, feature, cfg)`, `check_retro`, `apply_retro(ws, feature, data, cfg)` | The retro. |
| `take(ws, ref, by, why, cfg)`, `drop(ws, ref, why, by)` | Decide. `take` returns `{"id", "lands_in", "written", "rule_id", "suggestion"}`. |
| `learned_rules(ws)` | Rules of `rules/learned.yaml` with ids `learned:R<n>`. |
| `stale_rules(ws)`, `propose_stale(ws, cfg)` | Forgetting. |
| `numbers(ws, feature)`, `write_numbers(ws, feature)` | CONTRACTS 5.7. |
| `trend(ws)` | `{"features": [numbers...], "average": {...}}` for the dashboard (H). |
| `read_log(ws, limit=50)` | Lines of `lessons/log.md`, newest first. |

CLI: `chopchop_lessons.py [FEATURE] | --retro F [--write FILE] | --take ID... [--by] [--why] |
--drop ID... --why [--by] | --stale | --numbers F | --trend | --log | --add FILE`, all with
`--workspace` and `--json`. `--add FILE` lets a non-Python step write a candidate.

### Decisions

1. **Retro covers only `candidate` items.** Proposed ones are not decided again. The pack lists
   the proposals that already wait, so the agent drops duplicates by naming them.
2. **The retro answer** is `{"proposals": [{"candidates": [ids], "lands_in", "repo", "for",
   "rule", "text", "evidence", "why"}], "dropped": [{"candidate", "why"}]}`. Every open candidate
   appears exactly once, or the whole answer is refused and nothing changes. The first candidate
   of a proposal becomes the proposal (`state: proposed`, plus `merged`, `sources`, `retro`); the
   others are dropped with "Same lesson as <id>." and logged with `by retro`.
3. **Shape check of a proposal:** a rule needs `for` and one sentence (at most 200 letters), no
   `text`; notes, `config` and `team_docs` need `text` (one paragraph, at most 400 letters);
   vague words ("write better", "best practices", "be careful", ...) are refused; `evidence`
   (`repo/path:line`) is needed for rules and repo notes. `notes/learned.md` and
   `notes/system-map.md` are not repo notes.
4. **`rules/learned.yaml`:** a taken rule is appended with an explicit `id: R<n>`, plus `repo`
   (when set), `for`, `rule`, `from`. `from` is "<feature>, <signal>, <source kind> <ref>, <date>".
   A new id is one more than any id in the file or ever written by a lesson, so a removed rule's
   id is never reused. Removing a rule writes the rules again with their ids and keeps the header
   comment; other comments inside the list are lost then. Strings are JSON-quoted (valid YAML,
   read by PyYAML and the built-in parser).
5. **Notes:** `notes/learned.md` gets a `# Learned` head and one line per lesson.
   `notes/<repo>.md` gets a `## Learned` part (made at the end when missing); it uses
   `layout.repo_notes`, so a v1 `repos/<repo>.md` is used when only that exists.
6. **`config` and `team_docs`** are never written. `take` marks them taken and returns the
   suggestion; the CLI says "not written. Suggest to the user".
7. **Log:** `lessons/log.md`, one line per yes or no, newest first, under a fixed header.
8. **Stale:** the window is the last 10 features that have review reports. A learned rule is
   stale when no report in the window lists it with files. Only when the window is full, and
   only for rules older than the window (the origin feature comes from the lesson that wrote
   it, or the number at the start of `from`; unknown means old). Also stale: 2 or more declined
   findings (`state: parked` or `group: park`) and more declined than fixed, in any feature.
   A removal is a lesson with the new signal **`stale_rule`**, `feature: null`, file number
   `000`, `proposal.remove: true` and `proposal.rule_id`. It goes straight to `proposed`. A yes
   removes the rule, a no keeps it. One open removal per rule.
9. **Numbers:** `started` is the first event (else `auto.json` `started`). `ready` is the first
   `land`/`done` event with `state: ready|merged`, or a `merge` event, else `land.json`
   `updated` when its state is ready or merged. `questions_asked` is the length of
   `triage_json.questions` (v1 `groom.json` too). `review_comments` from `land.json`: `real` is
   verdict `fix` or `part`; `per_pr` is null with no PRs. `fix_rounds` per task is review rounds
   after the first: the report's `rounds - 1`, else `auto.json` `round - 1` for reviewed tasks.
   `ci_failed_after_local` counts `land.json` checks with `state: fail` or `tries > 0`, not
   `flaky`. `gate_changes` counts events (not `approve`) whose text says "asked for changes" or
   "changes needed", by the event's `gate` extra or its kind (`brief`/`groom` mean scope). A
   missing or broken source gives null.
10. **Trend** reads each feature's `numbers.json`, or computes it without writing. Averages skip
    nulls.
11. **Events:** `lesson` events for a candidate, the retro pack, the retro result, take, drop and
    numbers. Removal lessons have no feature, so no event.

## Dashboard

### Data the page gets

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

### Decisions

1. **The line comes from `stage.read()`.** I map both the v2 stage values (CONTRACTS 6.2: intake,
   triage, design, spec, build, proof, land, done) and the v1 ones (groom and brief to triage,
   tasks to build, prs to land) to the six stations. `proof` is the last part of build. groom with
   no requirement file is intake. A legacy feature (groom and brief skipped) shows intake and
   triage as skipped.
2. **Factory mark:** a feature is "factory" when it uses the v2 layout, or when `stage.read()` says
   `line: "factory"`.
3. **v1 looks as today.** v1 keeps its tab names (Brief, Tasks, Review), its document keys
   (`brief`, `grooming`, `check`, `comments`) and has no Proof tab unless it has proof data. v2
   says Scope, Build, Land. The tab ids in the URL did not change (`#/f/2/doc/brief`, `/tasks`,
   `/review`), so old links work; `/proof` is new.
4. **Land replaces the Review tab when `land.json` exists.** The old comments view (work/comments,
   the comments skill) still shows below it when it has threads, and alone for v1 features.
5. **Waiting list kinds:** `gate` (you, the lead or the BA at triage, design or spec), `comment`
   (a `to_you` comment in land.json), `task` (a stopped task), `turn` (any other wait on a person,
   like v1 review comments), `lesson` (a `proposed` lesson in `ask` mode). Each has `do` (one
   sentence) and `say` (what to type). A feature with a `to_you` comment is not listed as a gate too.
6. **Lesson proposals** are inbox files with `state: proposed`, shown only when
   `cfg.lessons()` is `ask`. `candidate` files are counted, not decided (the retro turns them
   into proposals). The page never writes a lesson: the yes and no go through the lessons script.
7. **The numbers over time** are read from each feature's `work/numbers.json` (5.7), oldest first,
   as a table with a small bar trend per number. I did not call stream G's trend function, so
   there is no import of a module that may not exist.
8. **The lessons log** is shown as plain text, so the page keeps its three places that take HTML.

## Known limits after the trials

Left open by the integration passes and the two trial runs (humanize and datasette), as written
on 2026-12-07. Not checked again since.

- The spec match spends one build round on an item that can only be done after the PR opens (the
  builder says there is nothing to build). Land then fixes the red check.
- The retro reads the user's checkout, not the merged code.
- The comments skill alone still leaves out the author's own review threads by login. Land (the
  factory path) reads them.
- An origin with no hosted URL (a local path): chopchop opens no PR and says so.
- The walkthrough test (`skills/factory/tests/test_walkthrough.py`) fakes everything agents
  write and uses a fake `gh`. `land.replies: ask` and `all`, a base branch with conflicts,
  someone else's push, a flaky check and the `--watch` loop are covered by the land tests only.
- The safety tests check the words of the skills and agents, not what an agent does. An agent
  can still run a git command by hand. Only the scripts are guarded.
