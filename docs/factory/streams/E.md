# Stream E: land (notes)

## What I built

A new hidden skill `skills/land/` that stays with a feature's PRs until a person can merge them.

- `scripts/chopchop_land.py`: the one script. It keeps `work/land.json` (CONTRACTS 5.4) and the
  report (`land.md` in v2, `work/land.md` in v1 so the comments skill keeps `comments.md`), logs
  events and prints one `Next:` line after every call.
- `scripts/landlib/`: `state.py` (land.json, merging checks and threads, `decide()`: the feature
  state and the one next move), `gh.py` (every gh call land makes), `replies.py` (the reply
  checker and the verdict rules), `report.py` (land.md and the part of the PR text land owns).
- `SKILL.md`: a short conductor loop. `user-invocable: false`.
- `agents/triager.md`: a new "Land mode" section (facts, six verdicts, risk, changes_design,
  groups, the reply rules, the answer shape). The comments mode is unchanged.
- Tests: `skills/land/tests/` (44 tests, a fake gh on PATH, a git repo with a bare remote, a v2
  feature). No network.

## CLI (for the factory script, the dashboard and other streams)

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

## land.json: extras beyond CONTRACTS 5.4

Top level: `feature`, `number`, `me` (gh login), `next`, `groups` (`id`, `title`, `fix`, `files`,
`tries`, `commit`, `brief`), `lessons_written`. PR: `merge_state` (gh mergeStateStatus, lower case),
`head_sha`, `foreign` (lines `sha author: subject` of commits someone else pushed), `merging`,
`merge_brief`. Check: `rerun`, `acted` (the run url chopchop acted on), `brief`, `answer`,
`local_fails`. Comment: `kind`, `thread` (the replies), `hash`, `created`, `updated`, `ready_at`,
`risk`, `tries` (triager tries), `seen_replies`, `posted` (the reply link), `suggested` (the
triager's own verdict), `fix`, `was`, `decided_by`. Readers can ignore all of them.

## Decisions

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

## Not done

- The comments skill is moved only in part: repo paths and the ignore/keep lists now come from
  `config.load()` (so a new-shape config with paths relative to `_chopchop/` works). It still uses
  `load_config()` for the rest and builds `work/comments/` by hand (the same path in v1 and v2).
  Its report stays `comments.md`. Its tests pass.
- land does not fetch PR state through a host other than GitHub (the comments ingest path covers
  reading comments only).
- Rules for replies are checked by the script; the wording of the triager's `why` is not.
- `stage.land_view` is stream A's. The factory SKILL.md must route the land station to this skill.

## Changes outside my files

- `skills/init/tests/test_init.py` (stream A): one line, `land` added to the expected skill list,
  so the init tests stay green with the new skill. Streams that add skills (F, G) need the same.
