# Stream D: rules and review, notes

Branch: `worktree-agent-a9dec9dd48242d818`, cut from `01768e4` (milestone 1).

## What is built

- `chopchoplib/rules.py` (new): the base review B1 to B18, the rule files, the glob matcher,
  stable ids, `skip`, `base: {off: [...]}`, extra reviewers, the review setup for a builder or a
  reviewer, PR notes, and `repeat_finding` lesson candidates.
- `chopchoplib/review.py`: findings name a `rule`. A broken `must` rule is a fix, a broken
  `should` rule goes to a new group `note` (never blocks). The pack has a `## Review rules` part
  (base checks on, team rules for the files, skipped files), `## Policy documents` and
  `## Knowledge`. Extra reviewer packs, merging their findings, and the review report of
  CONTRACTS 5.3.
- `chopchoplib/guidelines.py`: `path()` takes a normalized `Config` too, paths from `layout`.
- Skill `review`: the same pack outside a feature (rules, policy, knowledge, extra reviewers),
  the report for a task, and `--rules FILE...`.
- `chopchop_auto.py` (D's functions only, CONTRACTS 4.1): the builder brief lists the rules for
  the task's files, the base review, policy and knowledge. `cmd_review` writes one pack per
  reviewer. `cmd_sort` merges, sorts, keeps `t["notes"]`, writes `work/reviews/<TID>.json`,
  writes lesson candidates, logs `rule` events. `known_risks`, `assumptions`, `review_notes`
  read paths from `layout`.
- Agents `code-reviewer.md` (the 18 base checks, rule ids in every finding, should rules, extra
  passes) and `builder.md` (read the rules before writing, `--rules` for a new file).
- SKILL.md steps about review in `review` and `auto`.

## Public API other streams can call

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

## Decisions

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

## For other streams

- B (`pr_text`): `rules.pr_notes([fl.review_report(t) for t in done])` gives the should notes.
  The run state also keeps `tasks[tid]["notes"]`.
- F (proof): rules checked = entries of `report["rules"]`, broken = `result == "broken"`,
  notes = `result == "note"`.
- H (dashboard): reports are in `work/reviews/<TID>.json`, shape CONTRACTS 5.3. The pack folders
  of auto are `work/auto/<TID>/review-<n>[-<reviewer>]/`; of the review skill
  `work/reviews/<TID>-r<n>[-<reviewer>]/`.
- A: `chopchop_code.context()` still reads the raw config; my code does not depend on it moving.

## Not done

- No eval for the reviewer agent's use of rule ids.
- The `review` skill does not offer a dashboard view of the rules. That is H's.
- Learned rules are not put up for removal when they match nothing (PLAN 10). That is G's,
  `rules.match` gives what it needs.
