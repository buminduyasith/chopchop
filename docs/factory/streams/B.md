# Stream B: the git model

## What I built

- **Worktrees** (`skills/tasks/scripts/chopchoplib/worktrees.py`, new). One git worktree per
  feature and repo at `layout.workspace(ws).worktree(feature, repo)`. Make, find, list, sync,
  remove, clean up. Safe to call twice. Handles: the branch exists (locally, or only on the
  remote), the branch is checked out somewhere else (refused, that checkout is never touched), a
  stale folder in the way (moved aside to `<repo>.stale-<time>`, never deleted unless empty), a
  worktree folder deleted by hand (pruned, then made again), a repo with no remote (cut from the
  local base), a dirty user checkout (never touched).
- **The git model of a feature** (`worktrees.model`). `worktree` for new features: no build
  branch, no task branches, tasks are committed on `feature/{key}-{slug}` in the worktrees, one
  PR per repo into `cfg.land()["pr_into"]`. `build` for older ones: today's build branch in the
  user's checkout, PR into the feature branch.
- **`tasks --branch`** (`cmd_branch`): in the worktree model it cuts the branch from the base
  (after a fetch) and makes the worktree in every repo of the feature. It writes `git_model`,
  `feature_branch`, `base_branch` in `tasks/plan.md`. It now reads `config.load()`.
- **`auto`**: `make_plan` uses the worktree as the repo's work path and the feature branch as
  the build branch; the user's dirty checkout does not block; a dirty worktree does.
  `cmd_start` makes or resumes the worktrees and brings in what others pushed.
  `cmd_commit` fits the subject to the repo's commit style. `cmd_finish` (worktree model) merges
  in what others pushed (never force), pushes, opens one PR per repo with `gh` (draft when
  `land.open_as` is draft), records it (tasks go to in-review), then rewrites each PR text with
  links to the other PRs in merge order. `cmd_pr` shares `record_pr`.
- **PR text** (`pr_text`): follows the repo's PR template when there is one, links the other PRs
  and says the merge order (spec work packages first, then task `depends_on`), adds
  `proof.pr_section(feature)` and `rules.pr_notes(reports)` when those modules exist.
- **`code --start`** in the worktree model: no task branch; makes or resumes the worktree,
  syncs it, claims the task. `code --verify` and `context` run in the worktree.
- Events: `worktree` when a worktree is made or removed. `push` and `pr` as before.

## Public functions other streams can call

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

## Decisions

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

## Edits in other streams' code (small, marked with "stream B")

- `chopchop_code.context` and `cmd_verify` (A): one line each, `repo_of` became `work_path`, so
  the builder brief, the review pack and the checks use the worktree.
- `chopchop_auto.plan_lines` (A): worktree-model lines for `Repo:` and `PRs:`.
- `chopchop_tasks.py` imports: `worktrees` and `config as configlib`.

## Not done, for others

- A: `chopchop_tasks.refresh` still writes a "cut your task branch" `## Branch` part in task
  files, and `context_lines` prints a task branch. In the worktree model there is none: show
  the feature branch and the worktree path (`worktrees.work_path`).
- A: the `code` and `tasks` SKILL.md files and the `auto` description still speak of task and
  build branches only. The auto SKILL.md steps 2 and 4 now explain both models.
- A: `chopchop_code.repo_of` and `chopchop_tasks.repos_of` still resolve new-shape repo paths
  relative to the folder above `_chopchop/`. Absolute paths work. My own code uses
  `cfg.repos()`.
- D: the builder brief could list `gitops.commit_style(path)["examples"]` so the builder writes
  the subject in the repo's style from the start (`cmd_commit` fixes conventional or not anyway).
- E: call `worktrees.cleanup(ws, feature, {repo: path})` after the merge. Use `worktrees.sync`
  when someone else pushed. The PR urls are in `auto.json` `repos.<name>.pr`.
- The land watch (checks, comments) is stream E. B opens the PRs and stops.
