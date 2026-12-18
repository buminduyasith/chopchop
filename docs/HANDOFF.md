# chopchop: handoff

Written on 2026-12-03, after the factory streams were merged. Read this whole file before you
touch anything. The older v2 handoff (2026-11) is in the git history of this file.

Version: 0.12.0 (in `.claude-plugin/plugin.json`).

## Summary

- **What:** chopchop is a Claude Code plugin (skills, agents, Python scripts). The factory line
  (`/chopchop:factory`) takes a feature from a tracker key or an idea to PRs that are green,
  reviewed and ready for a person to merge. People say yes at three gates: scope, design, spec.
- **Where:** the plan is `docs/factory/PLAN.md` (what), `docs/factory/CONTRACTS.md` (how the parts
  fit: module names, data shapes, the stage machine). The smaller decisions of each part, with the
  why, are in `docs/factory/NOTES.md`.
- **Status:** every station is built and unit tested. The dashboard was checked in a browser on a
  realistic workspace. **No station has been run end to end by a real agent yet.**
- **Your job:** read section 7 (what is not built) and section 8 (risks) before you plan.

## 1. Rules

1. Python 3 standard library only. Code runs on Python 3.8: no `match`, no `X | Y` types.
2. Tests are `unittest`, no network, no real `gh` (the land tests put a fake `gh` on `PATH`).
3. Simple English everywhere: files, messages, questions. Short sentences, everyday words.
4. No long dashes (U+2013, U+2014) in any file. Tests fail on them.
5. Every Markdown file a person reads starts with a Summary.
6. No code builds a workspace or feature path by hand: ask `chopchoplib.layout`. No code reads a
   raw config key: ask the `Config` from `chopchoplib.config.load()`.
7. Scripts keep the state and print the one next move (`Next:`). A SKILL.md is a short conductor.
   Agents read code and write documents. The main chat never reads code.
8. People decide at gates. Agents never approve, merge, close a PR, or mark a feature done.
9. `skills/stories/scripts/chopchoplib/{config,features,layout}.py` are copies of the ones in
   `skills/tasks/scripts/chopchoplib/`. `skills/tasks/tests/test_tasks.py` fails if they differ.
10. Every SKILL.md starts with `---\nname: <folder>\n`. Every skill other than factory, run, list
    and update has `user-invocable: false` (`skills/init/tests/test_init.py` checks it).

## 2. Where things are

```text
.claude-plugin/          plugin.json (version, description), marketplace.json (the release ref)
agents/                  architect, builder, code-reviewer, explorer, groomer, retro (new),
                         reviewer, spec-checker (new), triager (land mode is new)
skills/<name>/SKILL.md   what the agent does
skills/<name>/scripts/   what must be the same every time
skills/<name>/tests/     unittest
skills/tasks/scripts/chopchoplib/   the shared library (every skill puts it on sys.path)
docs/factory/            PLAN.md (what), CONTRACTS.md (how the parts fit), NOTES.md (decisions per
                         part), examples/ (a full example workspace, loaded by a test)
docs/ui-style-guide.md   the rules every dashboard screen follows
docs/images/             the picture in the README and the script that draws it
evals/                   agent eval suites (see section 6) and sample-project/setup.py
```

## 3. The new modules (`skills/tasks/scripts/chopchoplib/`)

| Module | What it does | Main calls |
| --- | --- | --- |
| `layout` | Every workspace and feature path, for the new layout (v2: `_chopchop/features/`, `rules/`, `notes/`, `lessons/`) and the old one (v1: folders straight in `_chopchop/`). | `layout.workspace(ws)`, `layout.feature(folder)`, `layout.detect(folder)` |
| `config` | Reads `chopchop.yaml` in the new shape and the old one, and gives one normalized `Config` with the defaults of PLAN section 4. A wrong key stops with its line. | `config.load(ws, strict=True)`, `cfg.gate()`, `cfg.land()`, `cfg.lessons()`, `cfg.agent(role, repo)`, `cfg.limit(name)` |
| `rules` | The base review B1 to B18, the team's rule files, the glob matcher, stable ids, extra reviewers, PR notes. | `rules.load(ws, repo)`, `rules.match(ws, repo, files)`, `rules.brief_lines(match)`, `rules.pr_notes(reports)` |
| `worktrees` | One git worktree per feature and repo under `_chopchop/.worktrees/`. The user's checkout is never touched. | `worktrees.make()`, `find()`, `sync()`, `remove()`, `cleanup()`, `model()` |
| `proof` | Spec items, the spec match check, test and rules numbers, `proof.md` and the PR's "Proof" part. | `proof.load(f)`, `proof.save(f, data)`, `proof.pr_section(f)`, `proof.rules_numbers(reports)` |
| `lessons` | The lesson inbox, the retro pack and its check, take and drop with the log, stale learned rules, the numbers per feature and the trend. | `lessons.write_candidate()`, `apply_retro()`, `take()`, `drop()`, `propose_stale()`, `write_numbers()`, `trend()` |
| `migrate` | Moves a v1 feature or workspace to v2, with a backup. | `migrate.workspace_v1_to_v2(ws)` |
| `gitops` | Push, commit style, PR template, `gh` calls for opening PRs. | `gitops.push()`, `commit_style()`, `open_pr()` |

The public API of each is in `docs/factory/NOTES.md`, under its part: Foundation (layout, config,
stage, migrate), Git model (worktrees, gitops), Rules and review (rules, review), Proof (proof),
Learning (lessons).

## 4. The new skills

| Skill | What it does | Script |
| --- | --- | --- |
| `factory` | The front door. Classifies what the user typed, asks `stage.read()` where the feature is, and starts the skill of that station. Gates: `--approve`, `--feedback`, `--reviewed`, `--drop`. | `skills/factory/scripts/chopchop_factory.py` |
| `run` | The older name of factory, kept for one release. Its SKILL.md says so and follows factory's. | `skills/run/scripts/chopchop_run.py` |
| `land` | Stays with a feature's PRs: checks, review comments (with the triager agent in land mode), replies, base moves, other people's commits, the merge. Keeps `work/land.json` and `land.md`. | `skills/land/scripts/chopchop_land.py` (`landlib/`) |
| `lessons` | The retro after a merge, yes and no on proposals, stale rules, numbers and trend. | `skills/lessons/scripts/chopchop_lessons.py` |

Changed: `groom` runs triage for v2 features (`triage.py`, `triage_cli.py`, verdicts, `scope.md`);
`check --proof` runs the proof with the spec-checker agent; `review` and `auto` use the rules;
`auto` builds in worktrees and opens one PR per repo into the base branch; `init` writes the new
config shape and can move a v1 workspace (`--move-to-v2`); `dashboard` shows the factory line.

## 5. The stage machine and its hooks

`chopchoplib/stage.py` reads only files and returns one dict per feature. It keeps no state.
`stage.read(feature, cfg=None)` gives `stage`, `waiting_on` (`you`, `lead`, `ba`, `agent`,
`reviewers`, `chopchop`), `waiting` (one sentence), `next` (`{"skill", "args", "say"}`), `gate`,
`gates` (`{gate: owner}`), `size`, `steps` and the station views.

```text
v2:  intake -> triage -> design -> spec -> build -> proof -> land -> done
              scope     design    spec
v1:  groom -> brief -> design -> spec -> tasks -> build -> prs -> done
```

- A gate's owner comes from `cfg.gate(doc, "factory", size)`: `you` or `lead` wait for
  `--approve`, `agent` waits for an agent's review mark (`--reviewed`), `none` passes once the
  document exists. Small work with `small_work_skips_lead` gives the design gate to you.
- **Station hooks** (CONTRACTS 6.3). A station plugs in through its data file and one reader:
  `proof_view` (`work/proof-data.json`), `land_view` (`work/land.json`), `lessons_view`
  (`lessons/inbox/`). A station is on when its code is installed (`stage.STATION_FILES`: proof
  when `chopchoplib/proof.py` exists, land when `skills/land/SKILL.md` exists, lessons when
  `skills/lessons/SKILL.md` exists). While it is off, the feature moves as before. Tests turn
  stations on or off by patching `STATION_FILES`.
- After build: all tasks committed, then proof (until `state == "done"`, or `proof.spec_match`
  is off), then land (until `state == "merged"`), then done. At done, open lesson proposals make
  it wait on you.
- A station's skill writes its file in the shape of CONTRACTS section 5. It never edits `stage.py`.

## 6. How to run the tests and the evals

Every skill's tests, from the repo root:

```sh
for s in skills/*/; do printf "%-22s " $s; (cd $s && python3 -m unittest discover -s tests 2>&1 | tail -1); done
```

Each line must say `OK`. The slow ones (groom, land, auto, factory, dashboard) take up to a
minute each because they make git repos.

- `skills/dashboard/tests/factory_real.py` builds a realistic v2 workspace with the real scripts
  (two repos, seven features, one at each place a person can meet). `test_factory_real.py` checks
  what the dashboard serves for each. Reuse it when you need a workspace that looks real.
- `skills/dashboard/tests/test_examples.py` loads `docs/factory/examples/` with the real code.

Evals: `evals/<suite>/case.yaml`, `prompt.md`, `scaffold.sh` and `graders/*.md`. Run them with
`claude plugin eval .` from a trusted folder (it makes real agent runs, slow and costly). The
factory suites are `factory-triage-first`, `factory-scope-approve` and `factory-land-reply`. None
of the factory suites has been run yet.

## 7. What is not built

| Not built | Where it would go |
| --- | --- |
| The dark factory (`/chopchop:dark`, `lines.dark` in the config). The config reads it; nothing runs it. `/chopchop:list` stays as it is. | a new skill, PLAN section 1 |
| The TLA+ model check. Triage only records `has_states: true or false`; `proof.model_check` is read and ignored. | `check --proof` |
| Tracker updates (moving the story, adding the PR link). `project.update_tracker` is read and ignored. | `land` after the PR opens and after the merge |
| End-to-end and manual test steps of the spec. The spec names journeys; nothing runs them. | `check`, `spec` |
| A script that maps "the story changed" to the documents it touches. The factory SKILL.md resyncs the stories, then carries on. | `factory`, `groom --changed` |
| Land for a host other than GitHub (it needs `gh`). The comments skill's `--ingest` covers reading comments only. | `landlib/gh.py` |
| No real agent has run triage, land, proof or the retro yet. | section 8 |

Smaller gaps:

- The proof does not count `go test` output (it has no total): the numbers show as `null`.
- No eval for the code reviewer's use of rule ids, for the proof, or for the retro.
- More are in `docs/factory/NOTES.md`, "Known limits after the trials".

## 8. Known risks

- **No end-to-end run.** Each station is tested as a script with files an agent would write.
  The wording of the SKILL.md files and the agent files has not met a real agent. Expect fixes.
- **Headless runs cannot ask questions.** Try the triage interview once by hand in a normal chat:
  `claude --plugin-dir <repo>` in a trial folder, then `/chopchop:factory <idea>`.
- **Land posts replies by itself** with the default `land.replies: all`. Try it on a repo you own
  first.
- **The sample project is v1** on purpose (old tests use it). v2 tests run
  `migrate.workspace_v1_to_v2()` on it, or use `factory_real.py`.

## 9. Decisions already made (do not reopen without the owner)

| Decision | Why |
| --- | --- |
| A v1 workspace stays v1 until init moves it. | Old features and old tests keep working. |
| One branch per repo per feature, built in a worktree, one PR per repo into the base branch. | The user's checkout is never touched, and two features can be in flight. |
| A script matches rules to files. The model never picks rules. | The same change gets the same rules every time. |
| Gates are `you`, `lead`, `agent` or `none`. An agent's mark is never an approval. | People decide. |
| A comment is a claim, not an order. Replies: decision first, one reason with proof, at most three sentences, no thanks or praise. | Short, checkable replies. The land script checks them. |
| The dashboard writes only reviewer notes. A lesson yes or no runs the lessons script. | Simpler and safer. |
| Only the owner releases. | The marketplace installs release tags only. |

## 10. Quick reference

```sh
# where a feature stands, and the list
python3 skills/factory/scripts/chopchop_factory.py --where "<text>" --no-dashboard --workspace <ws>
python3 skills/factory/scripts/chopchop_factory.py --list --workspace <ws>

# a gate
python3 skills/factory/scripts/chopchop_factory.py --approve <n> scope|design|spec --by "<name>" --workspace <ws>

# triage, land, lessons
python3 skills/groom/scripts/chopchop_groom.py <n> --prepare --workspace <ws>
python3 skills/land/scripts/chopchop_land.py --status <n> --workspace <ws>
python3 skills/lessons/scripts/chopchop_lessons.py --trend --workspace <ws>

# the dashboard
python3 skills/dashboard/scripts/chopchop_dashboard.py --start --no-open --workspace <ws>
python3 skills/dashboard/scripts/chopchop_dashboard.py --stop --workspace <ws>

# a sample workspace (v1) with 4 small repos and one feature
python3 evals/sample-project/setup.py --to /tmp/refunds
```

`<ws>` is the `_chopchop` folder.
