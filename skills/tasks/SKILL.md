---
name: tasks
description: Cut a spec into small, independent tasks that each fit one PR in one repo, then track where each one stands. For a chopchop feature it cuts them straight from spec/spec.json (one task per work package, one prove task per end-to-end journey); it also takes design or spec files you hand it. Use when the user gives design or spec files and asks for tasks, a plan or a work breakdown, asks for the task status (--status), or sets a task's status (--set). Writes _chopchop/<NNN-feature>/design/ and tasks/ in Markdown, each file with a Summary on top, and creates the feature branch after the user approves it.
argument-hint: "<design files or folder> [--name <short-name> | --feature <ref>] | --status [<ref>] | --set <task> <status>"
user-invocable: false
---

# Tasks

**Paths.** File names below are those of an older (v1) feature folder. In a v2 feature (in
`_chopchop/features/`) the documents sit on top (`requirement.md`, `scope.md` for the brief,
`design.md`, `spec.md`), the design's data is in `work/design/`, `spec.json` is in `work/`, and the
notes are in `_chopchop/notes/`. Always use the paths the script prints.

Turn a design into tasks that people (or agents) can build in parallel. Each task is one
PR in one repo, big enough to matter, small enough to review in one sitting, and tested
with unit tests only.

```
_chopchop/
├── chopchop.yaml
└── 001-PAY-120-refunds/
    ├── requirements/requirement.md   from stories (optional)
    ├── design/                       copies of the files the user gave
    └── tasks/
        ├── plan.md                   waves, graph, branches (script writes)
        ├── status.md                 where every task stands (script writes)
        ├── changelog.md              changes found while building
        ├── T01-refund-contracts.md   one task (you write it)
        └── T02-refund-api.md
```

A script does everything that must be the same every time: copying, checks, branches and
status. You do the thinking: reading the design and the code, and cutting the tasks. The
script is `${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py`. Run it with `python3` from the
user's project folder.

Everything is Markdown, and every file starts with a `## Summary`: 2 to 5 short lines a busy
reader can stop after. The live dashboard (`/chopchop:dashboard`) shows the tasks as a board,
so there is no page to build or open.

## What the user typed

| User typed | Do this |
| --- | --- |
| files or a folder | Steps 1 to 6 below. |
| a feature (`1`, `PAY-120`) that has `spec/spec.json`, from `/chopchop:spec` | "From the spec" below. You do not cut tasks by hand. |
| a feature with a design from `/chopchop:design` but no spec | Do not cut tasks from the design. Say the spec comes first, and offer `/chopchop:spec <ref>`. |
| `--status [ref]` | `python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --status <ref>`, then reply with one line per column. |
| `--set T02 in-review` | `python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --set T02 in-review --feature <ref>`. Statuses: `todo`, `in-progress`, `in-review`, `done`. |
| `--list` or nothing | `python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --list`, then ask what they want. |

`ref` is a feature number (1, 001), an epic key (PAY-120) or part of the folder name. With
only one feature it can be left out.

## From the spec

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --from-spec <ref>
```

The script writes one task per work package (waves 0 to 2) and one prove task per
end-to-end journey (wave 3), with the rules, contracts, code to copy, sketches and test names
taken word for word from the spec. Then it checks them.

- It refuses when the spec is not ready. Tell the user to run `/chopchop:spec <ref>`.
- It warns, and goes on, when no person approved the spec, or the spec changed after the
  approval. Say the warning to the user in one line: a person approves it with
  `/chopchop:spec --approve "Name"`.
- Each task file it writes starts with a Summary: what the task does, its repo and wave, how
  many tests, and what it depends on.
- When tasks already exist it writes nothing, and lists packages that have no task. Ask the
  user before adding any. Never rewrite a task.
- Then go to step 6 (the plan and the branch).

## 1. Setup (first run only)

If the script says there is no `chopchop.yaml` or no base branch, run `/chopchop:init` first. It asks for the repos, the base branch and code styles in one go. After that,
you never ask again.

## 2. Copy the design in

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --new <files or folders> --name <short-name>       # new feature
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --new <files or folders> --feature <ref>           # existing feature
```

Use `--feature` when the work belongs to a feature that already exists (for example one made
by stories). Add `--epic PAY-120` to `--name` when there is an epic but no
requirement yet. If you are not sure which, run `--list` and ask.

If tasks already exist and a design file shows `(changed)`, do not rewrite any task. Tell
the user which files changed and ask what to do.

## 3. Read before you cut

- Every file in `design/`, and `requirements/requirement.md` if it is there.
- The code in each repo (read only): folder layout, where similar features live, how tests
  are written and run. You need real file paths for `touches`, and real test names.
- The repo's code style file, if `chopchop.yaml` sets `repos.<name>.style`. Name files and
  tests the way it says.
- `check.md` in the feature folder, if `/chopchop:check` was run. If its result is "not
  ready", tell the user the open conflicts first and ask whether to cut tasks anyway. If
  there is no check yet, suggest running `/chopchop:check` first.
- If the design is unclear or two parts disagree, stop and ask. Do not guess.

## 4. Cut the tasks

Write one file per task in `tasks/`, named `T01-short-name.md`, using
`${CLAUDE_SKILL_DIR}/templates/task.md` as the shape. Number tasks in wave order.

**Rules for every task**

1. **One repo, one PR.** Never two repos in one task. When the feature crosses repos (api
   and web), each side is its own task. They meet at a contract written in the design: the
   API task builds it, the web task codes against it with a mock.
2. **It has weight.** It delivers something a reviewer can call done by reading its tests.
   A lone DTO, enum or single method is never a task. Fold it into the task that uses it.
   The one exception is a contract that two or more tasks need.
3. **One sitting to review.** Size `S` (about half a day) or `M` (about a day). Roughly 4 to
   12 files and 150 to 500 changed lines, tests included. Anything bigger: split it.
4. **Unit tests only.** `## Done when` names each unit test and what it proves. The tests
   must pass with only this task's dependencies merged. Mock or fake everything else. No
   end-to-end tests in build tasks. End-to-end tests live in prove tasks (`kind: prove`,
   wave 3), which only come from a spec.
5. **Few dependencies.** Use waves:
   - Wave 0: contracts. One task per repo with all the shared types, interfaces, schemas,
     migrations and stubs that others code against. Small, so it merges first.
   - Wave 1: slices. Each depends only on wave 0. They all run in parallel.
   - Wave 2: wiring, only when something must join the slices. Usually none.
   A task may only depend on an earlier wave. No chains inside a wave.
6. **No clashes.** Two tasks in the same wave and repo may not touch the same file. List
   every file or folder in `touches` (globs are fine).
7. **It stands alone.** `## Context` quotes the parts of the design it needs, word for word,
   with where they come from. A builder reads one task file and the code, nothing else.
8. **Say what not to change.** Contracts from wave 0, shared files, other tasks' areas.
9. **A Summary first.** `## Summary`, right under the title, as in the template: what the task
   adds in one line, the repo and wave, how many tests, what it depends on.
10. **Simple English.** Short sentences (25 words or fewer), everyday words, no long dashes.
    A quote from the design stays word for word.

Leave `## Branch` as it is in the template. The script fills it in.

## 5. Check

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --check <ref>
```

Fix every error and run it again until the result is OK. Fix warnings too, unless you have
a reason. Then say the reason in the reply.

The check also reads each task file for the Summary and for simple English. These are
warnings, never errors: a task file cut before the Summary rule keeps working. Add the
Summary to a task you write. Do not rewrite an old task file only for this.

## 6. Show the plan and the branch

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --branch <ref>
```

Reply with:

1. One line: how many tasks, waves and repos.
2. A short table: task, title, repo, wave, size, depends on.
3. Questions you still have about the design, if any.
4. The branch it suggests, for example "`feature/PAY-120-refunds` from `dev` in payments-api
   and payments-web. Create it?"

Only when the user says yes. When the factory started you with "go without questions" (the
user approved the spec), that yes is already given: do not ask, run it at once.

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_tasks.py --branch <ref> --create
```

That creates the branch in each repo and writes where to work into every task file. New
features (the worktree model): the branch is cut from the base and built in a git worktree per
repo under `_chopchop/.worktrees/`; it is pushed only when the PRs open, and the user's own
checkout is never touched. Older features: the branch is pushed now, and each task cuts its own
branch from it. If the user wants another name, pass `--branch-name <name>`. Then run
`--status <ref>` and say where to see the board: the dashboard, Tasks tab.

## Safety rules

- Only push the new feature branch chopchop just created. Never push to the base branch, main,
  or any branch that already exists. Never merge, never force-push, never check out.
- New features: one PR per repo, from the feature branch into the base branch, opened after the
  proof. Older features: task PRs go into the feature branch. Only a person merges anything.
- Never edit `plan.md` (except its `## Notes`), `status.md` or any `## Branch` section by
  hand. The script rewrites them. It also keeps the Summary of `changelog.md` up to date.
- Markdown only. Never write HTML.
- Change a status only with `--set`.
- `changelog.md` is for changes found while building. Add entries in the format at the top
  of the file. Never delete old entries.
- If `_chopchop/style.md` exists, follow it.
