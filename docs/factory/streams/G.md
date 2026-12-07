# Stream G: learning, notes

## What I built

- `skills/tasks/scripts/chopchoplib/lessons.py`: the inbox (CONTRACTS 5.5), the retro pack and
  its check, take and drop with the log, the stale check, the numbers (CONTRACTS 5.7) and the trend.
- `skills/lessons/`: `SKILL.md` (a short conductor, `user-invocable: false`),
  `scripts/chopchop_lessons.py` (the CLI), `tests/test_lessons.py` (40 tests).
- `agents/retro.md`: the retro agent. Reads the pack, writes `proposals.json`. Role `analyst`
  (`config.ROLE_OF`), so the script prints `cfg.agent("analyst")`.

## Public functions (`from chopchoplib import lessons`)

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

## Decisions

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

## For other streams

- A: `lessons_view(ws, fl, cfg)` can be `len(lessons.open_proposals(ws, fl.name))`, passed when 0
  or `cfg.lessons() != "ask"`. At `done`, `next` is `{"skill": "lessons", "args": "<n>"}`. The
  factory should run `--retro <n>`, `--stale` and `--numbers <n>` after a merge. Please add
  `stale_rule` to the signal list in CONTRACTS 5.5 (G only).
- C, D, E, A writers: you may call `lessons.write_candidate` inside `try/except ImportError`.
- H: `lessons.open_proposals`, `lessons.read_log`, `lessons.trend`. Yes and no from the
  dashboard can run `chopchop_lessons.py --take ID --by NAME` or `--drop ID --why ... --by NAME`.
  A proposal may carry `proposal.remove` (a removal) and `proposal.evidence`.
- D: learned rules now carry `id: R<n>`. Your `rules.load` should keep that id (CONTRACTS 5.2
  already allows it).

## Edits in another stream's file

- `skills/init/tests/test_init.py` (A): added `"lessons"` to the list of skill folders and
  `"retro"` to the list of agents in `test_manifest_and_skills`, so the test stays green. Other
  new skills and agents (for example `land`, `spec-checker`) touch the same two lines: merge by
  keeping every name, sorted.

## Tests

Every skill's tests pass on this branch (`for s in skills/*/; ...`), lessons 40 tests.

## Not done

- No eval in `evals/`. The retro agent was not run against a real feature.
- The factory, stage and dashboard hooks are other streams' files; I did not touch them.
