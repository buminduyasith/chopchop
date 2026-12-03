# Stream A: foundation, notes

Branch: `claude/factory-a-foundation-295290`. Milestone 1 is `dfe2f3f` (every other stream is cut
from it). Milestone 2 and the addendum come after it on the same branch.

## What is built

- `chopchoplib/layout.py` (new): every workspace and feature path, for the v1 and the v2 layout.
  A copy lives in `skills/stories/scripts/chopchoplib/` (a test keeps them the same).
- `chopchoplib/config.py`: `load()` returns one normalized `Config` for the old and the new
  `chopchop.yaml` shape, with the defaults of PLAN section 4 and line-numbered errors.
- `chopchoplib/migrate.py` (new): moves a v1 feature folder, or a whole v1 workspace, to v2 with
  a backup. `guidelines.md` rules become `rules/all.yaml`.
- `chopchoplib/stage.py`: the v2 line (intake, triage, design, spec, build, proof, land, done),
  gate owners from the config (`you`, `lead`, `agent`, `none`, small work skips the lead), a
  dropped state, and the hooks where the proof, land and lessons stations plug in.
- `chopchoplib/events.py`, `reviewed.py`, `systemmap.py`, `helpers.py`, `features.py`,
  `board.py`, `specdata.py`: paths from the layout, settings from the Config.
- Skill `factory` (new): the front door. `run` is a second name for the same script.
- Skill `init`: writes the new config shape, makes `features/`, `rules/` (with a starter
  `all.yaml`), `notes/`, `lessons/inbox/`, checks the config, moves a v1 workspace to v2.
- Skills `tasks`, `code`, `auto` (A's functions), `learn`, `stories`, `design`, `diagram`, `spec`,
  `list`: paths from the layout, settings from the Config. v2 tests for each flow.
- Small work: design and spec write the short form when triage says `size: small`.
- `gate_change` lesson candidates when a person asks for changes at a gate.
- 14 helper skills hidden from the slash menu. Visible: factory, run, list, update.
- `docs/factory/CONTRACTS.md`: the APIs, the ownership cut, the data shapes, the stage hook, and
  dated notes on what changed after milestone 1.

## Public API other streams can call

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

## Decisions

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

## Not done

- Stream C: groom still writes `requirements/brief.md` and `grooming.md` by hand. `--approve REF
  scope` on a v2 feature calls `chopchop_groom.py --approve`, which must write `scope.md`. One list
  test that approves on v2 is skipped until then.
- Streams B and D: their functions in `chopchop_auto.py` that build v1 paths, if not moved yet.
  The moved A code passes them `cfg.raw` in two places (`make_plan`, `guidelines.info`).
- `tasks --new design.md` on a v2 feature copies the file into `work/design/`; it does not become
  the top-level `design.md`.
- The "story changed" flow is in the factory SKILL.md (stories resync, then step 1). There is no
  script that maps a changed story to the documents it touches.
- Not tried end to end with a real agent yet.
