# Stream F: proof, notes

## What I built

- `skills/tasks/scripts/chopchoplib/proof.py` (new): spec items, the shape check of the
  spec-checker's results, the rules numbers from review reports, test counting (diff and suite
  output), the proof text (`proof.md`) and the PR part.
- `skills/check/scripts/proofrun.py` (new): the `--proof` steps of the check skill. State in
  `work/proof/state.json`, packs in `work/proof/match-<n>/`, fix briefs in `work/proof/fix-1/<repo>/`.
- `skills/check/scripts/chopchop_check.py`: `--proof`, `--match`, `--built`, `--again`, `--no-run`.
  The design check now finds its files through `chopchoplib.layout` (v1 and v2).
- `agents/spec-checker.md` (new): says built, partly or missing for every item, with where.
- `skills/check/SKILL.md`: a "Proof" part. The description says when to use `--proof`.
- Tests: `skills/check/tests/test_proof.py` (20 tests). The v1 tests in `test_check.py` are unchanged.

## For other streams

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

## Decisions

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
- **The `user-invocable` line** of the check SKILL.md is stream A's. I did not touch it.

## Not done

- No eval in `evals/`. Unit tests only.
- The `auto` skill's `pr_text` (stream B) does not call `proof.pr_section` yet; B said it would.
- The factory skill (A) must run `--proof` after the build; it comes from `stage.proof_view`.
- Go test output (`go test`) is not counted (no total in its normal output): it shows as `null`.

## Edits outside my files

- `skills/init/tests/test_init.py`: one line, the list of agents now has `spec-checker` (CONTRACTS 1 allows a one-line fix to keep tests green).

## Test results

Every skill says OK: auto, check (47 tests, 20 new), code, comments, dashboard, design, diagram, groom, init, learn, list, review, run, spec, stories, tasks, update.
