# Stream B: the git model

Goal: one branch per repo for a feature, built in a git worktree, and one PR per repo into the
base branch. The user's own checkout is never touched. PLAN sections 6 and 9 (the first bullets).

You own: `chopchoplib/gitops.py`, a new `chopchoplib/worktrees.py`, and the functions CONTRACTS
4.1 gives you in `skills/auto/scripts/chopchop_auto.py`, `skills/tasks/scripts/chopchop_tasks.py`
(`cmd_branch`) and `skills/code/scripts/chopchop_code.py`.

Read first: those functions, `gitops.py`, how `auto.json` records branches and PRs, the auto
tests, and how tests fake `git` remotes and `gh`.

Build:

1. `worktrees.py`: make, find, list and remove the worktree of a feature and repo at
   `layout.workspace(ws).worktree(feature, repo)`. Safe to call twice. Handles: the branch
   exists already, the branch is checked out somewhere else, a stale worktree folder, a repo
   with no remote, a dirty user checkout (never touch it).
2. The branch: `feature/{key}-{slug}` (or the pattern in `cfg.branches()` when set), the same
   name in every repo of the feature, cut from the base branch (fetch first when there is a remote).
   For a new feature there is no separate build branch and no task branches: the feature branch
   is where tasks are committed.
3. `tasks --branch`: makes the branch and the worktree. `auto`: the plan uses the worktree as the
   repo's work path, commits there, pushes the feature branch, and opens ONE PR per repo into
   `cfg.land()["pr_into"]`, as a draft when `open_as` is `draft`.
4. The PR text (`pr_text`): follows the repo's PR template when there is one
   (`.github/pull_request_template.md` and the usual other places). It links the other PRs of the
   feature and says the merge order (the repo others depend on goes first; use the spec's work
   package order). It adds `proof.pr_section(feature)` and `rules.pr_notes(reports)` when those
   modules exist.
5. Commit messages follow the repo's own style: look at recent `git log` subjects (conventional
   commits or not) and match it.
6. The `code` skill's git functions work in the worktree.
7. Features already in flight with the old model (a build branch in `auto.json`, v1 folders)
   keep working as they are. Decide by what `auto.json` and the branches say, and test it.
8. A function to clean up after a merge (remove the worktrees of a feature, keep the branch),
   for stream E to call.
9. Log `worktree` events.

Done when: a test builds a two-repo feature in temp git repos with bare remotes and shows that
the user's checkout and current branch did not change, tasks were committed on the feature
branch in the worktrees, the branch was pushed, and the PR call (faked `gh`) targets the base
branch as a draft. The old build-branch flow still passes its tests.
