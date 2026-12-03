# Stream E: land

Goal: after the PRs are open, chopchop stays with them until a person can merge. PLAN section 9
is your spec: read every line of it. CONTRACTS 5.4, 6.3 (the land hook), 5.5.

You own: the `comments` skill (with `commentslib/` and `SCHEMA.md`), a new skill `land`
(SKILL.md, `scripts/chopchop_land.py`, tests), and `agents/triager.md`.

Read first: the comments skill end to end (fetch, ingest for hosts without `gh`, pack, triage,
decide, fix, replies, watch and wait), how its tests fake `gh`, and how `auto.json` records PRs.

Build the `land` skill. One script that keeps `work/land.json` (CONTRACTS 5.4) and `land.md`, and
prints the one next move. The SKILL.md is a short conductor loop.

1. Start: read the PRs of the feature (from `auto.json`, or from `gh` by branch), write
   `land.json`. Catch up first when the chat was closed.
2. Watch: one command polls (about once a minute, with a time limit) and returns when something
   needs action: a check finished, a review was submitted, the base moved, someone else pushed,
   a PR was merged or closed.
3. Checks. All pass on a draft: mark the PR ready (`gh pr ready`). A check fails: fetch the
   failing log, write a brief for a builder agent (cause first, then the fix), then run the local
   checks, commit, push. Count tries per check; at `cfg.limit("check_tries")` stop and tell the
   user what was found. A check that fails once and has no code cause: run it one more time
   (flaky), and note it in the PR text.
4. Review comments, when `cfg.land()["fix_reviews"]`. Wait until the review is finished. The
   triager agent collects facts (code, spec, tests, rules, history) and gives each comment a
   verdict: `fix`, `part`, `decline`, `answer`, `to_you`, `none`. The script then enforces:
   - never `decline` a comment about security, money or lost data: it becomes `to_you`;
   - at most `cfg.limit("push_back")` declines per comment thread, then `to_you`;
   - a comment that asks for another design or changes the spec is `to_you`;
   - comments with one cause are one group: one builder fix, one commit, a reply each.
5. Replies. The script checks every reply before it can be posted: the decision first ("Fixed in
   <commit>.", "Fixed in part.", "Not changing this.", or the answer), then one reason with
   proof, at most three sentences, none of the banned words of PLAN section 9, no long dash. A
   reply that fails is sent back to the triager once. Posting follows `cfg.land()["replies"]`:
   `all`, `fixed` or `ask`. A `part` verdict adds a follow-up line to the PR text.
6. The base moved and there is a conflict: merge the base into the branch in the worktree, give
   the conflict to a builder agent, run the checks, push. Never force-push. Someone else pushed:
   pull it in first.
7. Ready: every check passes, the review state allows a merge, no open thread. Set `state: ready`,
   tell the user. Never merge.
8. Merged: set `state: merged`, call stream B's cleanup when it exists, write lesson candidates
   (`review_fix`, `decline_accepted`, `ci_after_local`), and say the next move (lessons, system map).
9. `to_you`: post nothing. Show the comment, the facts and a suggested reply. The user's answer
   in chat ("post it", "fix it", or their own words) goes back through the script.
10. Work in the feature's worktree (`layout.workspace(ws).worktree(feature, repo)`), or the repo
    path when there is none. Hosts without `gh`: keep the ingest path the comments skill has.
11. v1 features and loose PRs keep the comments skill as it is. `triager.md` learns the verdicts,
    the facts and the reply rules.
12. Log `land`, `check`, `comment`, `reply` and `merge` events.

Done when: tests with a faked `gh` cover: draft to ready, a failing check fixed and pushed, the
tries limit, a flaky check, each verdict with its reply, the reply checker (good and bad
replies), the security rule, the push-back limit, the three reply modes, a conflict, a foreign
commit, ready, merged with lesson candidates, and catching up after a gap. The comments skill's
own tests still pass.
