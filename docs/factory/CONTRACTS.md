# Factory: contracts between the streams

## Changes after the streams merged (integration, I2)

2026-12-03. Streams B to H are merged on `feature/factory`. This file now says what was built.
What changed against the text below it:

- **`stale_rule` is a lesson signal** (stream G, section 5.5). A learned rule that matched nothing
  in the last 10 features, or caused more declined than fixed findings, is put up for removal: a
  lesson with `feature: null`, file number `000`, `proposal.remove: true`, `proposal.rule_id`,
  that goes straight to `proposed`.
- **Learned rules keep a fixed id.** `lessons.take` writes each rule to `rules/learned.yaml` with
  `id: R<n>`, one more than any id the file ever had. A removed rule's id is never used again.
  `rules.load` keeps a written id (`learned:R7`), as section 5.2 allows for every file.
- **Review report** (section 5.3): a broken `should` rule is a finding in group `note`, and only
  rules that matched a file are listed.
- **Land state** (section 5.4) has more keys than listed (`next`, `groups`, `me`, per PR
  `merge_state` and `foreign`, per comment `thread`, `risk`, `posted` ...). Readers may ignore
  them. See `NOTES.md`, part Land. The report is `land.md` in v2 and `work/land.md` in v1.
- **Proof** (section 5.6): a v1 proof goes to `work/proof.md` (`check.md` stays the design
  check); in v2 the design check goes to `work/check.md`. Extra keys: `rules.fixed`,
  `rules.note_lines`, `tests_ran`, `fixes`. `spec_match` is null when `proof.spec_match` is off.
- **Triage** (section 5.1): a question for the BA starts as `state: to_ba`. Working fields
  (`size_why`, `hashes`, `feedback`, `idea` ...) are listed in `NOTES.md`, part Triage.
- **Stage hooks** (section 6.3): `lessons_view` returns counts by state
  (`{candidate, proposed, taken, dropped}`); `stage.read()` waits on you at `done` while a
  proposal of the feature is open.
- **The dashboard** reads all of it: `/api/features` rows have `line` (`after: "lessons"` when a
  done feature waits for lessons) and `waiting` kinds `gate`, `comment`, `task`, `merge`, `turn`,
  `lesson`. A yes or no on a lesson runs `chopchop_lessons.py --take|--drop ID --workspace WS --by NAME`.
- **Config**: `review.reviewers` is a map by name (`{security: {policy, for, repos, agent}}`);
  `cfg.reviewers()` gives the list of section 3.
- **The example workspace is tested.** `skills/dashboard/tests/test_examples.py` loads
  `examples/platform/_chopchop.example/` with `config.load()` and `rules.load()`.

## Changes since milestone 1 (dfe2f3f)

2026-12-03, stream A milestone 2. Names from milestone 1 are unchanged. What changed:

- **A v1 workspace stays v1 until init moves it.** `Workspace.new_feature_dir(name)` and
  `features.new_folder(...)` give `features/<name>` in a v2 workspace (or one that does not exist
  yet) and `_chopchop/<name>` in a v1 workspace. A path with a v1 twin (`system_dir`,
  `repo_notes`) gives the place that exists, v2 first; when neither exists, the place of the
  workspace's own layout. So old test fixtures (the sample project) stay v1, and
  `migrate.workspace_v1_to_v2(ws)` (or `init --move-to-v2`) makes a v2 one for v2 tests.
- **A station is on when its code is installed** (section 6.3): proof when
  `chopchoplib/proof.py` exists, land when `skills/land/SKILL.md` exists, lessons when
  `skills/lessons/SKILL.md` exists (`stage.STATION_FILES`). Off: the feature moves as before.
  On, with no data file yet: the station is not passed and `next` names its skill.
- **New, additive:** `FeatureLayout.workspace` (the `_chopchop/` folder), `FeatureLayout.dropped`
  (`work/dropped.json`, `{"by", "when", "why"}`), `layout.feature_of(path)` (the feature that
  holds a file), `chopchoplib/migrate.py` (`workspace_v1_to_v2`, `feature_v1_to_v2`, `plan`,
  `needs_move`, `STARTER_RULES`), `helpers.settings(cfg)` takes a Config, `Repo.listed_knowledge`,
  `Workspace.team_decisions` (`notes/team-decisions.md`, v1 `team-decisions.md`).
- **`stage.read(feature, cfg=None)`** loads the Config when none is given, and its result has
  more keys: `layout` (1 or 2), `stages` (the step list of that layout), `gate` (the open gate's
  name or None), `gates` (`{gate: owner}`), `size`, `triage`, `proof`, `land`, `lessons`,
  `dropped`. `waiting_on` can be `agent`. `stage.paths(feature)` keeps its keys (`brief` is the
  scope file in both layouts) and adds `scope`, `triage`, `proof`, `proof_data`, `land`,
  `land_json`, `dropped`.
- **The factory script** (`skills/factory/scripts/chopchop_factory.py`, `run` is a second name)
  adds `--approve REF scope|brief|design|spec`, `--reviewed REF GATE --by AGENT`,
  `--drop REF --why` and `--feedback REF GATE --note ... [--by]`. Feedback at a gate, and a
  design approved with conditions or changes, write one `gate_change` lesson candidate per note
  (section 5.5) unless `cfg.lessons()` is `off`.
- **Small work:** `stage.triage_size(feature)` gives the triage size (v2 `triage.json`, else the
  scope's front matter). design and spec `--prepare` print `Size: small` and a `short_form`
  (design under about 80 lines, spec under about 200 lines); design `--scaffold` takes that size. `--approve REF scope` calls `chopchop_groom.py N --approve NAME`, as
  `brief` did: stream C makes that write the v2 `scope.md` (`fl.scope`).
- **Helper skills are hidden.** Every new skill other than factory, run, list and update must
  have `user-invocable: false` in its frontmatter; `skills/init/tests/test_init.py` checks it.
  That test now asks for a minimum set of skills and agents, so new ones do not break it.
- **`layout.detect` order:** v2 marks now win over v1 marks, so a stray `requirements/` folder
  made by a script that still builds v1 paths does not turn a v2 feature into v1.
- **Fixed:** `config.find_workspace` read repo paths of a new-shape config as relative to the
  folder above `_chopchop/`. They are relative to the config file.

`PLAN.md` says WHAT to build. This file says HOW the parts fit: module names, function names,
file shapes, and who owns which file. Every stream reads it before it writes code. A change to
this file is made by stream A (or the orchestrator) and told to every stream.

## 1. Rules for every stream

- No code builds a workspace or feature path by hand. Ask `chopchoplib.layout`.
- No code reads a raw config key. Ask the `Config` from `chopchoplib.config.load()`.
- Each stream moves its OWN scripts to the layout and config API. Nobody moves another
  stream's scripts. Stream A moves only the files A owns (section 4).
- Edit only files you own. A one-line import fix in another stream's file, to keep tests green,
  is allowed: say so in your report.
- v1 feature folders keep working. Tests that use v1 fixtures stay as they are. New tests run
  the same flow on a v2 feature too.
- Python standard library only. `unittest`, no network. Simple English. No long dash.

Import from a skill script (the tasks skill holds the library):

```python
sys.path.insert(0, str(SKILLS / "tasks" / "scripts"))
from chopchoplib import layout
from chopchoplib import config as configlib
```

## 2. Layout API (`skills/tasks/scripts/chopchoplib/layout.py`)

A copy lives in `skills/stories/scripts/chopchoplib/layout.py`. `tasks/tests/test_tasks.py`
fails if `config.py`, `features.py` or `layout.py` differ between the two.

### Workspace: `layout.workspace(ws) -> Workspace`

`ws` is the `_chopchop/` path. Every attribute is a `Path`. Nothing is created.

| Name | Returns |
| --- | --- |
| `root` | `_chopchop/` |
| `config` | `chopchop.yaml` |
| `rules_dir`, `rules_all`, `rules_learned` | `rules/`, `rules/all.yaml`, `rules/learned.yaml` |
| `rules_for(repo)` | `rules/<repo>.yaml` |
| `guidelines` | v1 only: `guidelines.md` (the old team rules file) |
| `notes_dir` | `notes/` |
| `system_dir`, `system_map_json`, `system_map_md` | `notes/system-map.*`, or v1 `system/system-map.*` when only that exists |
| `repo_notes(repo)` | `notes/<repo>.md`, or v1 `repos/<repo>.md` when only that exists |
| `learned_notes` | `notes/learned.md` |
| `lessons_dir`, `lessons_inbox`, `lessons_log` | `lessons/`, `lessons/inbox/`, `lessons/log.md` |
| `worktrees_dir`, `worktree(feature, repo)` | `.worktrees/`, `.worktrees/<feature folder>/<repo>` |
| `loose_prs_dir` | `prs/` (review comments of a PR with no feature) |
| `features_dir` | `features/` |
| `version` | `2` when `features/`, `rules/`, `notes/` or `lessons/` exists (or no workspace yet), else `1` |
| `feature_dirs()` | every feature folder, v1 (in `_chopchop/`) and v2 (in `features/`), by number |
| `new_feature_dir(name)` | `features/<name>`, or `_chopchop/<name>` in a v1 workspace init has not moved |
| `feature(folder)` | a `FeatureLayout` |

Fallback rule: a path with a v1 twin gives the place that exists (v2 first). When neither exists,
the place of the workspace's own layout (`version`).

### Feature: `layout.feature(folder) -> FeatureLayout`

`folder` is a path, a `features.Feature` or a `FeatureLayout`. `features.Feature` has it as
`feature.layout`. `layout.detect(folder)` returns `layout.V1` or `layout.V2`: v2 marks (a
document on top, like `requirement.md`) win, then v1 marks (`requirements/`, `design/`, `spec/`
folders), then the place (`features/` means v2).

| Name | v1 | v2 |
| --- | --- | --- |
| `version`, `is_v2` | `1`, False | `2`, True |
| `requirement` | `requirements/requirement.md` | `requirement.md` |
| `requirements_dir` | `requirements/` | the feature folder |
| `scope` | `requirements/brief.md` | `scope.md` |
| `triage_notes` | `requirements/grooming.md` | `work/triage.md` |
| `triage_dir` | `work/groom/` | `work/triage/` |
| `triage_json` | `work/groom/groom.json` (old shape) | `work/triage/triage.json` (section 5.1) |
| `design` | `design/design.md` | `design.md` |
| `design_dir` | `design/` | `work/design/` |
| `options`, `architecture`, `flow`, `sources` | `design/options.md`, `.../architecture.json`, `.../flow.json`, `.../SOURCES.md` | the same names in `work/design/` |
| `options_json` | `work/options.json` | `work/options.json` |
| `spec` | `spec/spec.md` | `spec.md` |
| `spec_dir`, `spec_json` | `spec/`, `spec/spec.json` | `work/`, `work/spec.json` |
| `signoffs` | `work/proof.json` (manual checks a person signed, spec skill) | same |
| `verify_dir` | `work/verify/` | same |
| `tasks_dir` | `tasks/` | `tasks/` |
| `proof` | `check.md` | `proof.md` |
| `proof_data` | `work/proof-data.json` (section 5.6) | same |
| `land` | `comments.md` | `land.md` |
| `land_json` | `work/land.json` (section 5.4) | same |
| `comments_dir` | `work/comments/` (the comments skill, `skills/comments/SCHEMA.md`) | same |
| `review_report(tid)` | `work/reviews/<TID>.json` (section 5.3) | same |
| `numbers` | `work/numbers.json` (section 5.7) | same |
| `work`, `events`, `auto`, `dashboard_notes`, `reviews_dir` | `work/`, `work/events.jsonl`, `work/auto.json`, `work/.dashboard-notes.json`, `work/reviews/` | same |
| `gates`, `scope_gate` | `("brief", "design", "spec")`, `"brief"` | `("scope", "design", "spec")`, `"scope"` |
| `gate_doc(gate)` | the document a gate approves. `brief` and `scope` both mean `scope` | |
| `documents()` | `{key: Path}` of the documents that exist, in line order: requirement, scope, triage_notes, design, options, spec, proof, land | |
| `as_dict()` | every path as a string, plus `version` | |

### Features (`chopchoplib/features.py`)

- `features.all_features(ws)` lists v1 and v2 features. `next_number(ws)` counts both.
- `features.new_folder(ws, number, key, title)` is the path of a new feature folder (v2, unless
  the workspace is still v1).
- `Feature.file` is `layout.requirement`. `Feature.layout` is the `FeatureLayout`.

## 3. Config API (`chopchoplib/config.py`)

`cfg = config.load(ws)` returns a `Config`. A wrong key or value raises `ConfigError` with every
problem, one per line, like
`chopchop.yaml line 7: lines.factory.gates.scope is 'boss'. Use one of: you, lead, agent, none.`
`config.load(ws, strict=False)` returns the Config with defaults in place of wrong values;
`cfg.errors` and `cfg.problems()` list the problems (for init and status screens).
`config.load_config(ws)` still returns the raw map for code that is not moved yet.

The old shape (`team`, `base_branch`, `repos` with `style`, `guidelines`, `agents` with
`max/model/effort/roles`, `auto`, `comments`, `branches`, `dashboard`) is read too. Its odd
values are warnings (`cfg.warnings`), never errors, as before. Paths: new shape relative to the
config file, old shape relative to the folder that holds `_chopchop/`. Both come back absolute.

| Accessor | Returns |
| --- | --- |
| `cfg.shape` | `"new"` or `"old"` |
| `cfg.path`, `cfg.workspace`, `cfg.base_dir` | the config file, `_chopchop/`, the folder config paths are relative to |
| `cfg.warnings`, `cfg.errors`, `cfg.problems()` | strings, strings, `[{"line", "key", "message"}]` |
| `cfg.project_name()` | `project.name` (old `team`), else the folder name |
| `cfg.base_branch()` | `project.base_branch` (old `base_branch`). None only in an old config that lacks it |
| `cfg.tracker()` | `jira`, `github`, `linear`, `azure`, `none`, or None (not set) |
| `cfg.update_tracker()` | bool, default False |
| `cfg.repos()` | `{name: Repo}` in order. With no repos (old shape), the git repo that holds `_chopchop/` |
| `cfg.repo(name)` | one `Repo`. Unknown name: `ConfigError` |
| `cfg.repos_listed()` | False when the stand-in repo is used |
| `Repo` | `.name`, `.path` (Path), `.knowledge` (list of str), `.listed_knowledge` (as written in the file, old `style`), `.checks` (`{"test": "npm test"}`), `.agents` (`{role: {model, effort}}`), `.as_dict()` |
| `cfg.knowledge(repo=None)` | absolute paths: the project list, plus the repo's list when a repo is given. Defaults in section 3.1 |
| `cfg.guidelines_file()` | old shape: the guidelines file path (str). New shape: None |
| `cfg.gate(doc, line="factory", size=None)` | `you`, `lead`, `agent` or `none`. `doc` is `scope` (or `brief`), `design`, `spec`. With `size="small"` and `small_work_skips_lead`, a `lead` design gate gives `you` |
| `cfg.gates(line="factory", size=None)` | `{"scope", "design", "spec"}` |
| `cfg.questions(line="factory")` | `ask` or `decide` |
| `cfg.small_work_skips_lead(line="factory")` | bool |
| `cfg.stop_when(line="dark")` | list of str |
| `cfg.review_policy()` | absolute paths of policy documents for every reviewer |
| `cfg.reviewers()` | `[{"name", "policy" (abs path), "for": [globs], "repos": [names], "agent": {"model", "effort"}}]` |
| `cfg.proof()` | `{"tests": "first"\|"after", "spec_match": bool, "model_check": "auto"\|"always"\|"off"}` |
| `cfg.land()` | `{"pr_into": <branch, base resolved>, "open_as": "draft"\|"ready", "fix_checks", "fix_reviews", "replies": "all"\|"fixed"\|"ask", "ignore": [logins], "keep": [logins]}` |
| `cfg.lessons()` | `ask`, `auto` or `off` |
| `cfg.agent(role, repo=None)` | `{"model", "effort"}`. None means leave the parameter out |
| `cfg.limit(name)`, `cfg.limits()` | an int, or all of them |
| `cfg.branches()` | `{"feature", "task", "build"}` patterns, or None (built-in ones) |
| `cfg.dashboard()` | `{"auto": bool, "open": bool, "port": int or None}` |
| `cfg.auto_options()` | `{"pr": "draft"\|"ready"\|"push", "pause": "wave" or None}` (old `auto:`) |
| `cfg.as_dict()` | everything above, for `--json` and the dashboard |

`cfg.agent(role, repo)`: roles are `analyst`, `architect`, `developer`, `reviewer`. Agent file names
map to them: `groomer`, `explorer`, `retro` -> analyst; `builder`, `triager` -> developer;
`code-reviewer`, `verifier` -> reviewer (`config.ROLE_OF`). Order per key: the repo's override for
the role, `agents.<role>`, `agents.<mapped role>`, `agents.default`. Old shape roles (`explorer`,
`architect`, `reviewer`, `verifier`) are read under their own names.

### 3.1 Defaults

Gates `scope: you, design: lead, spec: you`; `questions: ask`; `small_work_skips_lead: true`.
Dark line: `questions: decide`, gates `scope: none, design: agent, spec: agent`.
`proof`: `tests: first`, `spec_match: true`, `model_check: auto`. `land`: `pr_into: base`,
`open_as: draft`, `fix_checks: true`, `fix_reviews: true`, `replies: all`. `learning.lessons: ask`.
Agents: new shape `model: sonnet, effort: high`; old shape `inherit` (None).
Limits: `fix_rounds 2` (1..3), `check_tries 3` (1..10), `push_back 1` (0..3),
`helpers_at_once 3` (0..20, old `agents.max`), `run_hours 6` (1..48).
Old `auto.rounds` is `fix_rounds`, old `auto.pr` is `land.open_as`, old `comments.ignore/keep`
is `land.ignore/keep`.

Knowledge with nothing listed: project level, `docs/` next to `_chopchop/` when it is a folder.
Repo level, the repo's `docs/`, `README.md`, `CLAUDE.md`, `AGENTS.md` that exist. Listed paths
are returned whether or not they exist. Old shape: a repo's `style` files are its knowledge.

### 3.2 YAML gotcha

With PyYAML, and in the built-in parser, a bare `off`, `no` or `false` is the boolean False, also
as a KEY. The config turns `lessons: off` and `model_check: off` into `"off"`. Stream D: in
`rules/all.yaml`, `base: {off: [B18]}` reads as `{False: ["B18"]}`. Accept both keys.

## 4. Who owns which file

A stream edits only its own files. Where a file is shared, the functions are split below.

| Stream | Owns |
| --- | --- |
| A foundation | `chopchoplib/`: `layout.py`, `config.py`, `features.py`, `stage.py`, `tasks.py`, `specdata.py`, `designdoc.py`, `options.py`, `diagrams.py`, `systemmap.py`, `requirements.py`, `board.py`, `changes.py`, `lists.py`, `helpers.py`, `events.py`, and the small ones nobody else names (`plain.py`, `cite.py`, `mdhtml.py`, `reviewed.py`). The stories copies (`skills/stories/scripts/chopchoplib/*`). Skills `tasks`, `run`, `factory` (new), `stories`, `design`, `diagram`, `spec`, `learn`, `code`, `list`, `init`, `update`. Agents `architect.md`, `explorer.md`, `reviewer.md`. The `user-invocable` line in every SKILL.md frontmatter. |
| B git model | `chopchoplib/gitops.py`, a new `chopchoplib/worktrees.py`. The branch and PR functions named below in `tasks`, `code` and `auto`. |
| C triage | Skill `groom` (all of it), `agents/groomer.md`. |
| D rules and review | `chopchoplib/review.py`, `chopchoplib/guidelines.py`, a new `chopchoplib/rules.py`. Skill `review`. The brief and pack functions named below in `auto`. `agents/code-reviewer.md`, `agents/builder.md`. |
| E land | Skill `comments` (with `commentslib/` and `SCHEMA.md`), a new skill `land`, `agents/triager.md`. |
| F proof | Skill `check`, a new `chopchoplib/proof.py`, a new spec match agent (`agents/spec-checker.md`). |
| G learning | A new skill `lessons`, a new `chopchoplib/lessons.py`, a new `agents/retro.md`. |
| H dashboard | Skill `dashboard` (with `dashlib/` and `assets/`). |
| I1 core fixes | The core scripts after the merge. |
| I2 integration | Skill `dashboard`, `README.md`, `docs/`, `evals/`, the description in `.claude-plugin/plugin.json`. |
| Orchestrator | `README.md`, `.claude-plugin/*`, `docs/` other than this file, `evals/` it did not hand out, `CLAUDE.md`. |

New evals go in `evals/<stream-name>-*`, owned by the stream that adds them.

### 4.1 Shared files, by function

`skills/auto/scripts/chopchop_auto.py`:

| Stream | Functions |
| --- | --- |
| B | `make_plan` (branches, repo paths, base), `open_build_branch`, `cmd_start`, `own_pending`, `cmd_commit`, `cmd_finish`, `cmd_pr`, `cmd_close`, `earlier_pr`, `pr_text` |
| D | `write_brief`, `cmd_review`, `write_fix`, `ask_fix`, `fixed_count`, `cmd_sort`, `review_notes`, `known_risks`, `assumptions`, `read_report` |
| A | everything else: `emit`, `settings`, `ids`, `q`, `Run`, `open_run`, `read_verify`, `order`, `plan_lines`, `cmd_plan`, `skip`, `pick_next`, `cmd_next`, `stop`, `waves`, `wave_ended`, `task_subject`, `ids_or_paths`, `cmd_stop`, `revive`, `write_retry`, `cmd_retry`, `feature_title`, `list_notes`, `next_step`, `cmd_status`, `build_parser`, `main`, the constants |

`pr_text` (B) builds the PR body. It calls `proof.pr_section(feature)` (F) for the "Proof" part
and `rules.pr_notes(reports)` (D) for the `should` notes. Until those exist it leaves the part out.

`skills/tasks/scripts/chopchop_tasks.py`: B owns `cmd_branch`. A owns the rest.

`skills/code/scripts/chopchop_code.py`: B owns `git`, `current_branch`, `dirty_files`,
`cmd_start`. A owns the rest (`context` included).

`chopchoplib/stage.py` (A) reads files of C, E, F and G only through the shapes in section 5.
`chopchoplib/events.py` (A): any stream may log any kind from `events.KINDS`. Ask A for a new kind.

## 5. Data shapes

Times are local, like `2026-12-03T10:00:00`. Paths inside the data are `repo/path` or
`repo/path:line`. Every file has a `version`.

### 5.1 Triage result (C writes, A reads): `layout.triage_json` in v2

```json
{"version": 1, "updated": "2026-12-03T10:00:00", "mode": "locked",
 "size": "small", "has_states": false, "ready": false,
 "stories": [
   {"id": "PAY-121", "verdict": "fits", "plain": "The refund API can take a reason.", "repos": ["payments-api"],
    "touches": ["payments-api/src/refund/RefundService.java"], "evidence": ["payments-api/src/refund/RefundService.java:42"],
    "reason": null, "added": false},
   {"id": "GAP-1", "verdict": "gap", "plain": "The reason needs a column in refunds.", "repos": ["payments-api"],
    "touches": [], "evidence": ["payments-api/db/V12__refunds.sql:3"], "reason": null, "added": true},
   {"id": "PAY-123", "verdict": "unclear", "plain": "Who may see the reason is not said.", "repos": [],
    "touches": [], "evidence": [], "reason": null, "added": false}],
 "questions": [
   {"id": "Q1", "story": "PAY-123", "text": "Who may read the refund reason?", "why": "Support and finance both read refunds.",
    "ask": "dev", "options": ["Support only", "Support and finance"], "blocking": true,
    "state": "open", "answer": null, "by": null}],
 "open": {"clash": 0, "unclear": 1, "dev": 1, "ba": 0}}
```

- `verdict`: `fits`, `gap`, `extra`, `clash`, `unclear`. `reason` is needed for `extra`.
  `added: true` for a story triage made (a `gap`), with ids `GAP-1`, `GAP-2`...
- `size`: `small`, `medium`, `large`. `has_states`: bool, recorded only.
- `ready`: true when no story is `clash` or `unclear`. An answer moves the story to another verdict.
- `questions[].ask`: `dev` or `ba`. `state`: `open`, `answered`, `assumed`, `to_ba`.
- `scope.md` front matter (same rules as `brief.md` today): `status` (`draft`, `approved`),
  `approved_by`, `approved_on`, `changed_since_approval`, `size`.

### 5.2 Rules matcher (D builds `chopchoplib/rules.py`)

```python
rules.base() -> [{"id": "B1", "group": "Does it work", "text": "It does what the task says."}, ...]
rules.load(ws, repo) -> RuleSet          # raises rules.RulesError("rules/all.yaml line 4: ...")
rules.match(ws, repo, files) -> dict     # files: repo-relative paths. The model never picks rules
rules.brief_lines(match) -> [str]        # Markdown lines for the builder brief and the review pack
rules.pr_notes(reports) -> [str]         # the broken `should` rules of review reports, for the PR text
```

`rules.match` returns:

```json
{"repo": "payments-api",
 "rules": [{"id": "all:R1", "source": "rules/all.yaml", "for": "**/*", "rule": "No secrets, keys or passwords in code.",
            "level": "must", "from": null, "files": ["src/refund/RefundService.java"]},
           {"id": "payments-api:R1", "source": "rules/payments-api.yaml", "for": "**/*.java",
            "rule": "New methods check required parameters for null.", "level": "must", "from": null,
            "files": ["src/refund/RefundService.java"]},
           {"id": "learned:R1", "source": "rules/learned.yaml", "for": "src/**/controller/**",
            "rule": "A new endpoint has a test for a caller who has no rights.", "level": "must",
            "from": "PR 212, a lead's comment, 2026-12-10", "files": []}],
 "base": [{"id": "B1", "on": true}, {"id": "B18", "on": false}],
 "skipped": ["src/generated/Api.java"]}
```

Ids: `<file>:R<n>`, n counted from 1 in file order. `<file>` is `all`, the repo name, `learned`,
or `<repo>.local` for `<repo>/.chopchop/rules.yaml`. A rule may carry `id: R7` to keep its id
when rules above it are removed. Learned rules always carry one (`lessons.take` writes it, and
never uses an id twice). `rules` lists every rule that applies to this repo; `files` is
the given files it matched, and may be empty. Learned rules for another repo are left out.
`brief_lines` shows only rules with files. Findings name a rule id or a base id.

### 5.3 Review report per task (D writes): `layout.review_report(tid)`

```json
{"version": 1, "task": "T03", "repo": "payments-api", "rounds": 2, "updated": "2026-12-03T11:00:00",
 "verdict": "fixed",
 "rules": [{"id": "all:R1", "level": "must", "files": ["src/refund/RefundService.java"], "result": "pass", "findings": []},
           {"id": "payments-api:R1", "level": "must", "files": ["src/refund/RefundService.java"], "result": "broken",
            "findings": ["F2"]}],
 "base": [{"id": "B2", "result": "pass", "findings": []}, {"id": "B18", "result": "off", "findings": []}],
 "reviewers": [{"name": "base", "rounds": 2}, {"name": "security", "rounds": 1}],
 "findings": [{"id": "F2", "rule": "payments-api:R1", "reviewer": "base", "group": "fix", "severity": "high",
               "file": "src/refund/RefundService.java", "line": 42, "text": "reason is not checked for null.",
               "state": "fixed", "commit": null}],
 "notes": ["all:R2 (should): the migration cannot run twice. Left as a note."]}
```

`verdict`: `clean`, `fixed`, `stopped`. Rule `result`: `pass`, `broken`, `note` (a broken `should`),
`off`. Finding `group`: `fix`, `park`, `stop`, `note` (a broken `should` rule). `state`: `open`,
`fixed`, `parked`, `note`. Only rules that matched a file of the task are listed.

### 5.4 Land state (E writes, A and H read): `layout.land_json`

```json
{"version": 1, "updated": "2026-12-03T12:00:00",
 "watch": {"on": true, "since": "2026-12-03T11:30:00", "last": "2026-12-03T12:00:00"},
 "state": "working", "waiting_on": "chopchop", "text": "1 check failed. Fixing it.",
 "prs": [{"id": "payments-api#212", "repo": "payments-api", "url": "https://github.com/o/payments-api/pull/212",
          "number": 212, "branch": "feature/PAY-120-refund-reason", "into": "dev", "order": 1,
          "state": "draft", "review": "changes-requested", "behind_base": false, "conflicts": false,
          "checks": [{"name": "build", "state": "fail", "tries": 1, "url": "https://...", "cause": "A test needs a reason.",
                      "commit": null, "stopped": false}]}],
 "comments": [{"id": "payments-api#212:r2001", "pr": "payments-api#212", "author": "asha", "bot": false,
               "file": "src/refund/RefundService.java", "line": 42, "url": "https://...", "body": "Reason can be empty.",
               "facts": [{"kind": "code", "ref": "payments-api/src/refund/RefundService.java:42", "says": "No empty check."},
                         {"kind": "spec", "ref": "spec.md#rules R2", "says": "A reason is 3 to 200 letters."}],
               "verdict": "fix", "why": "R2 in the spec says a reason is never empty.",
               "reply": "Fixed in 1a2b3c4. RefundService now refuses an empty reason (test refuses_empty_reason).",
               "commit": "1a2b3c4", "pushed_back": 0, "group": "G1", "follow_up": null, "state": "replied"}],
 "follow_ups": []}
```

- Feature `state`: `opening`, `working` (chopchop acts), `waiting` (reviewers), `to_you` (a person
  must decide), `ready` (green, approved, nothing open), `merged`, `stopped`.
  `waiting_on`: `chopchop`, `reviewers`, `you`, or null.
- PR `state`: `draft`, `open`, `merged`, `closed`. Check `state`: `pass`, `fail`, `running`, `flaky`.
- Comment `verdict`: `fix`, `part`, `decline`, `answer`, `to_you`, `none`. `state`: `new`, `checking`,
  `fixing`, `reply_ready`, `to_you`, `replied`, `done`.
- The comments skill's files in `work/comments/` stay as `SCHEMA.md` says, for v1 features.

### 5.5 Lesson candidate (any stream writes, G reads): one file in `lessons/inbox/`

File name `<YYYYMMDD-HHMMSS>-<feature number>-<n>.json`, like `20261203-120500-001-1.json`.

```json
{"version": 1, "id": "20261203-120500-001-1", "created": "2026-12-03T12:05:00",
 "feature": "001-PAY-120-refund-reason", "signal": "review_fix",
 "source": {"kind": "comment", "ref": "payments-api#212:r2001", "url": "https://...", "text": "Reason can be empty."},
 "proposal": {"lands_in": "rules/learned.yaml", "repo": "payments-api", "for": "src/**/refund/**",
              "rule": "A refund reason is checked for empty text.", "text": null},
 "state": "candidate", "why": null, "decided_by": null, "decided": null}
```

- `signal`: `review_fix` (verdict fix or part), `decline_accepted`, `ci_after_local`,
  `repeat_finding`, `gate_change`, `answered_question`, `stale_rule` (a learned rule put up for
  removal).
- A `stale_rule` lesson has `feature: null` (file number `000`), `proposal.remove: true` and
  `proposal.rule_id` (like `learned:R3`), and starts as `proposed`. A yes removes the rule, a no
  keeps it. At most one open removal per rule.
- A proposal made by the retro may also carry `proposal.evidence` (`repo/path:line`), `merged`,
  `sources` and `retro`.
- `lands_in`: `rules/learned.yaml`, `notes/learned.md`, `notes/<repo>.md`, `config` (a suggestion
  shown to the user), `team_docs` (chopchop says so, never edits them).
- `state`: `candidate` (written by a run), `proposed` (the retro agent checked it), `taken`, `dropped`.
- Writers: E (`review_fix`, `decline_accepted`, `ci_after_local`), D (`repeat_finding`),
  A (`gate_change`), C (`answered_question`), G (`stale_rule`). Nothing is written when
  `cfg.lessons()` is `off`. `lessons.write_candidate()` checks the shape; use it when you can.

### 5.6 Proof data (F writes, A and H read): `layout.proof_data`

```json
{"version": 1, "updated": "2026-12-03T11:40:00", "state": "done",
 "tests": {"new": 12, "total": 340, "passed": 340, "failed": 0,
           "repos": {"payments-api": {"new": 12, "total": 340, "passed": 340, "failed": 0}}},
 "rules": {"checked": 14, "broken": 0, "notes": 1},
 "spec_match": {"built": 9, "partly": 1, "missing": 0, "rounds": 1,
                "items": [{"id": "R2", "kind": "rule", "result": "built", "where": "payments-api/src/refund/RefundService.java:42",
                           "note": null}]},
 "not_proved": ["The refund email was not sent in a test."],
 "pr_section": "### Proof\n- Tests: 12 new, 340 in all, all pass.\n..."}
```

`state`: `running`, `back` (missing items went back to the build), `done`. Item `kind`: `rule`,
`file`, `test`, `journey`, `contract`. `result`: `built`, `partly`, `missing`. Item ids: the
spec's own (`R-1`, `C-1`, `J1`), `file:<repo>/<path>`, `test:<repo>/<name>`.

### 5.7 Feature numbers (G writes from the other files): `layout.numbers`

```json
{"version": 1, "feature": "001-PAY-120-refund-reason", "updated": "2026-12-04T09:00:00",
 "started": "2026-12-03T09:00:00", "ready": "2026-12-03T15:30:00", "hours_to_ready": 6.5,
 "questions_asked": 4,
 "review_comments": {"total": 8, "real": 3, "prs": 2, "per_pr": 4.0},
 "fix_rounds": {"tasks": 5, "total": 7, "per_task": 1.4},
 "ci_failed_after_local": 1,
 "gate_changes": {"scope": 0, "design": 1, "spec": 0}}
```

G computes it from `events.jsonl`, `triage.json`, `auto.json`, review reports and `land.json`.
Nobody else writes it.

### 5.8 Event kinds (`events.KINDS`)

Existing: `groom question answer brief design spec tasks approve run build review fix commit stop
push pr comment triage reply merge done note list`. New: `intake` (C, A), `scope` (C), `worktree`
(B), `rule` (D), `proof` (F), `land` (E), `check` (E, a CI check), `lesson` (G), `drop` (A).
An entry is `{"ts", "kind", "text", ...extra}`; extras are free (for example `task`, `repo`, `pr`).

## 6. The stage machine

### 6.1 Today

`stage.read(feature)` reads only files and returns one dict: `stage`, `waiting_on`, `waiting`
(one sentence), `next` (`{"skill", "args", "say"}`), `steps`, `docs`, `status`, `tasks`, `auto`,
`comments`, `prs`. It keeps no state. The order of checks:

```
groom  no brief.md yet          -> chopchop/you/ba, skill groom
brief  brief not approved       -> you, say "approve the brief"
design no design.md, changes-needed, or not approved/reviewed -> chopchop (skill design) or lead
spec   no spec.json or draft    -> chopchop, skill spec; not approved/reviewed -> you
tasks  no tasks                 -> chopchop, skill tasks
build  open tasks               -> chopchop (skill auto) or you (a task stopped)
prs    built, no PR / comments  -> chopchop or you (skills auto, comments) or reviewers
done   every task done
```

A legacy feature (a design but no brief and no grooming) skips groom and brief.
`chopchop_factory.py --where` prints the stage; `--approve REF brief|design|spec --by Name` calls the
gate's own script: groom (`--approve`), design (`--approve --result`), spec (`--approve`).

### 6.2 Factory stations (A builds this in milestone 2)

v2 `stage` values, in order: `intake`, `triage`, `design`, `spec`, `build`, `proof`, `land`, `done`.
Gates: `scope` (end of triage), `design`, `spec`. v1 features keep today's names and order.
`tasks` becomes the first part of `build` in v2 (`next` is the tasks skill when there are none).
The gate owner comes from `cfg.gate(doc, "factory", size)`, with `size` from the triage result:

- `you` or `lead`: the stage waits on that person. Approval: `--approve REF scope|design|spec`.
- `agent`: an agent review mark (`reviewed_by` in the front matter, `reviewed.py`) passes it.
- `none`: the gate passes once the document exists and its checks pass.

### 6.3 The hook for a new station

A station plugs in through its data file. `stage.py` has one reader per station. Each returns
None while its file does not exist. A station is on when its code is installed
(`stage.STATION_FILES`); while it is off, today's behaviour holds:

| Station | Reader in `stage.py` | Reads | Passes when | Next while not passed |
| --- | --- | --- | --- | --- |
| proof (F) | `proof_view(fl, cfg)` | `fl.proof_data` | `state == "done"`, or `cfg.proof()["spec_match"]` is false | `{"skill": "check", "args": "<n> --proof"}`, who chopchop |
| land (E) | `land_view(fl)` | `fl.land_json` | `state == "merged"` | `{"skill": "land", "args": "<n>"}`. `waiting_on` and `waiting` come from the file's `waiting_on` and `text` |
| lessons (G) | `lessons_view(ws, fl, cfg)`: counts `{candidate, proposed, taken, dropped}` | `lessons/inbox/*.json` with this `feature` | `proposed` is 0, or `cfg.lessons()` is not `ask` | at `done`: `{"skill": "lessons", "args": "<n>"}`, who you |

Order after build: all tasks committed -> proof (when the reader says it is not passed) -> land
(when `land.json` exists; else today's `prs` logic from `auto.json` and `work/comments/`) ->
done. A station's skill writes its file in the shape of section 5; it never edits `stage.py`.
The factory script asks `stage.read()` and runs `next`; it never decides a step on its own.

## 7. Milestones

- A milestone 1 (done, dfe2f3f): `layout.py`, `config.load()`, this file.
- A milestone 2 (done): A's scripts move to the API, `init` writes the new shape and moves v1
  to v2, `skills/factory/`, the stage readers of section 6.3, helper skills hidden.
- Other streams start from milestone 1 and move their own scripts.
- Streams B to H (done): merged on `feature/factory` (344e9f3). What is worth keeping from their notes is in `NOTES.md`.
- Integration (I1 core fixes, I2 dashboard, docs and evals): after the merge.
