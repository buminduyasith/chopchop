# Factory: build plan

This file is the agreed product plan for the `feature/factory` branch. Every agent that works on
this branch reads it first. It says WHAT to build. `CONTRACTS.md` (next to this file) says HOW the
parts fit together: module names, function names, file shapes.

Simple English everywhere: skills, scripts, agent files, output, comments. Short sentences. Never
use a long dash.

## 1. Goal and scope

`/chopchop:factory` takes one feature from a tracker key or an idea to pull requests that are
green, reviewed and ready for a person to merge. People say yes at three gates. Agents do the
rest, and they stay with the PR until it is ready.

In this branch:

- The factory command, end to end: intake, triage, design, spec, build, land.
- The new folder layout, the new config file, review rules, proof, the learning loop.
- The dashboard (the "portal") for all of it.

Not in this branch (do not build, do not break):

- The dark factory. `/chopchop:list` stays as it is.
- The TLA+ model check. Triage only records `has_states: true|false` for later.
- Changing the tracker (Jira status, PR links on stories).
- End-to-end and manual test steps.

## 2. The line

```
intake -> triage -> design -> spec -> build -> land
            you      lead     you             reviewers approve, a person merges
```

| Station | What happens | Gate | Main file |
| --- | --- | --- | --- |
| Intake | Copy the epic and its stories, or the idea, into one file. The tracker is read one time. | none | `requirement.md` |
| Triage | Check every story against the code. Ask short questions. Write the scope in plain English. | `scope`: you | `scope.md` |
| Design | Real choices, a pick for each, two diagrams. For the lead. | `design`: lead | `design.md` |
| Spec | Files, tests by name, work packages. | `spec`: you | `spec.md` |
| Build | Task by task: tests first, checks, review, fix, commit. | none | commits |
| Land | Open the PR, watch it, fix checks, handle review comments. | none | `land.md` |

What the user types to `/chopchop:factory`:

| Typed | Meaning |
| --- | --- |
| a tracker key or link, or an idea in plain words | start a new feature |
| nothing, or a feature number | carry on from where it stood |
| `approve`, "looks good", with or without a name | a yes at the open gate |
| notes about a document | feedback at the open gate: the document is written again |
| "the story changed" | read the tracker again, show what changed, reopen only what it touches |
| "where are we", `--list` | status |
| "drop it" | mark the feature dropped. Keep the branch. Never close a PR. |

`/chopchop:run` was a second name for factory for one release (0.12). It is removed now.
The helper skills are hidden from the slash menu (`user-invocable: false`): stories, groom, learn,
design, diagram, spec, tasks, auto, code, review, check, comments, dashboard, init, and the new
helpers. Visible: `factory`, `run`, `list`, `update`.
Init runs by itself the first time. The dashboard starts by itself.

## 3. Folders

The user has one folder (like `platform/`) that holds several repos. chopchop keeps everything it
makes in `_chopchop/` at that level. Claude Code is opened there, or inside any listed repo.
With one repo only, `_chopchop/` sits inside the repo and is kept out of git (as today).

```
platform/
  docs/                           the team's shared documents. chopchop only reads them
  payments-api/                   repos. chopchop only adds branches
    docs/                         the repo's own documents. Read here too
  _chopchop/                      everything chopchop makes. Can be its own git repo
    chopchop.yaml                 the one config file
    rules/
      all.yaml                    the team's rules for every repo
      <repo>.yaml                 rules for one repo
      learned.yaml                rules it learned. Each one says where it came from
    notes/                        chopchop's own notes, not the team's documents
      system-map.md               the map it made of the code (and system-map.json)
      <repo>.md                   how each repo codes and tests
      <repo>-style.md             the repo's style, written by init from the code
      learned.md                  facts it learned from answers
    lessons/
      inbox/                      lesson candidates, one small JSON file each
      log.md                      every lesson taken or dropped, and why
    features/
      001-PAY-120-refund-reason/
        requirement.md
        scope.md
        design.md
        spec.md
        tasks/
        proof.md
        land.md
        work/                     machine files and agent notes
    .worktrees/                   a git worktree per feature and repo, while it is in flight
```

Rules:

- chopchop reads only this layout. An older workspace (feature folders directly
  in `_chopchop/`, with `requirements/`, `design/` and `spec/` folders) is set up again with the
  init skill.
  All code asks one layout module for paths. No script builds these paths by hand.
- The team's documents are never copied into `_chopchop/`. The config points to them.
- Machine files (spec.json, diagram data, packs, findings, events) live under `work/`.

## 4. Config

`_chopchop/chopchop.yaml`. The full example is `examples/platform/_chopchop.example/chopchop.yaml`.
Read it. It is the reference for key names.

- Only `project` and `repos` are needed. Everything else has a default.
- Paths are relative to the config file. Inside a repo entry they are relative to that repo.
- chopchop reads only this config. Code reads one normalized config. A key of
  an older config (`team`, `base_branch` at the top, `repos.<name>.style`, `guidelines`, `auto`,
  `comments`, `agents.max`) is an error that says to set chopchop up again with the init skill.
- A wrong key or value is reported with its line and how to fix it. Nothing runs on a broken file.
- Init writes this config.

Defaults:

| Key | Default |
| --- | --- |
| `lines.factory.questions` | `ask` |
| `lines.factory.gates` | `scope: you, design: lead, spec: you` |
| `lines.factory.small_work_skips_lead` | `true` |
| `review.policy`, `review.reviewers` | none |
| `proof.tests` | `first` |
| `proof.spec_match` | `true` |
| `land.pr_into` | `base` |
| `land.open_as` | `draft` |
| `land.fix_checks`, `land.fix_reviews` | `true` |
| `land.replies` | `all` |
| `learning.lessons` | `ask` |
| `agents.default` | `model: sonnet, effort: high` |
| `limits.fix_rounds` | `2` |
| `limits.check_tries` | `3` |
| `limits.push_back` | `1` |
| `limits.helpers_at_once` | `3` |
| `limits.run_hours` | `6` |

Gate values: `you`, `lead`, `agent`, `none`. Agent roles: `analyst` (triage), `architect` (design),
`developer` (build and fixes), `reviewer` (documents and code). A repo entry may override a role.

Knowledge: `project.knowledge` and `repos.<name>.knowledge` list files or folders. With nothing
listed, chopchop looks in `docs/` next to the repos and in each repo's `docs/`, plus the repo's
README, CLAUDE.md and AGENTS.md. Agents get the list of paths and read what they need.

## 5. Triage

Today's groom step, made sharper.

- Checker agents read every story against the code, one per repo. Each story gets one verdict:

| Verdict | Means | What happens |
| --- | --- | --- |
| `fits` | The system can do it. | In the scope. |
| `gap` | Work the story needs that nobody wrote down. | Added to the scope, marked as added. |
| `extra` | Not needed, or it exists already. | Cut from the scope, with the reason. |
| `clash` | It goes against how the system works today. | A question for the developer or the BA. |
| `unclear` | The code cannot answer it. | A question for the developer or the BA. |

- Ready rule: triage is done when no `clash` and no `unclear` is open.
- Questions: a few at a time, each with answers to pick and an "ask the BA" choice. BA questions
  become a list to paste.
- Size: `small`, `medium` or `large`. Small work gets a short design (about 80 lines) and a short
  spec (about 200 lines). With `small_work_skips_lead: true`, the design gate of small work is
  approved by the developer, not the lead.
- `has_states`: true when the feature has states that move, steps that can come in another order,
  retries, or two things at once. Recorded only.
- Output: `scope.md` in plain English: what you get, what you see, how to use it, in and out,
  rules with examples, what was assumed, the verdict of each story.

## 6. Build

- One branch per repo for the feature, same name in every repo: `feature/{key}-{slug}`.
- It is built in a git worktree under `_chopchop/.worktrees/<feature>/<repo>`. The user's own
  checkout is never touched. Two features can be in flight at the same time.
- Per task: a fresh builder writes the tests first, then the code, and runs the repo's checks.
  A fresh code reviewer reviews. Fixes inside the spec are made, at most `limits.fix_rounds`.
  Then one commit.
- The builder gets the review rules that match the files it will touch, before it writes.
- Commit messages follow the repo's own style.

## 7. Review rules

Two layers.

**The base review** ships with the plugin and is always on. Any language, any stack. Numbered:

- Does it work: B1 it does what the task says. B2 empty, zero, huge and missing values.
  B3 errors are handled, not hidden. B4 a second click, a retry, two things at once.
- Is it safe: B5 no secrets in code or logs. B6 input is checked where it comes in.
  B7 who may call it is checked. B8 no injection. B9 personal data stays out of logs.
- Data: B10 a data change can run twice, or be undone. B11 nothing that worked is removed
  without saying so.
- Tests: B12 each test can fail and checks a real value. B13 the failure cases are tested.
- Fit: B14 it looks like the code next to it. B15 no dead code, debug prints or leftovers.
  B16 only the task's files changed.
- Promises: B17 a public API or event keeps its shape, or the change is called out.
- Waste: B18 nothing clearly wasteful, like a query inside a loop.

`base: { off: [B18] }` in `rules/all.yaml` switches one off.

**The team's rules** live in `_chopchop/rules/`. See the example files.

```yaml
rules:
  - for: "**/*.java"            # a glob. ** crosses folders. {a,b} is allowed
    rule: New methods check required parameters for null.
    level: must                 # must (default) blocks the commit. should is a note in the PR
skip:
  - "**/generated/**"           # never reviewed
```

- `all.yaml`: every repo. `<repo>.yaml`: that repo. `learned.yaml`: learned rules, each with
  `repo` (optional), `for`, `rule`, `from`. A repo may also carry `.chopchop/rules.yaml`.
- Every matching rule applies. The base review always stays on.
- A script matches changed files to rules. The model never chooses which rules apply.
- Each rule gets a stable id (`R1`, `R2`... per file, like `all:R1`, `payments-api:R2`).
- The builder's brief and the reviewer's pack both list the matching rules.
- A finding names its rule id or base id. A broken `must` rule is a fix. A broken `should` rule is
  a note that goes in the PR text.
- The review report of each task lists every rule, the files it matched and the result.
- Extra reviewers (`review.reviewers`): a name, a `policy` document, optional `for` globs,
  optional `repos`, optional `agent`. Each runs as one more code review pass on the tasks it
  matches, with its policy as the brief.
- Policy documents (`review.policy`) are given to every reviewer.

## 8. Proof

- Spec match: before the PR opens, a fresh agent compares the finished change with the spec, item
  by item, and says built, partly or missing. Missing items go back to the build once.
- `proof.md` per feature: tests (new and total, pass or fail), rules (checked, broken), spec
  match, and what was not proved.
- The PR text has a short "Proof" part with the same numbers, and the `should` notes.

## 9. Land

chopchop opens the PR and stays with it until a person can merge it.

- One PR per repo, from the feature branch into `land.pr_into` (`base` = `project.base_branch`).
- It opens as a draft (`land.open_as: draft`) and is marked ready when the checks pass.
- The PR text follows the repo's PR template when there is one. PRs of one feature link to each
  other and say the merge order.
- It watches: checks, review comments, the base branch, commits by other people.

| Event | What chopchop does | Limit |
| --- | --- | --- |
| A check fails | Read the failing log, find the cause, fix on the same branch, run the local checks, push. | `limits.check_tries` per check, then stop and tell the user what was found. |
| A flaky check | Run it one more time. If it passes, say so in the PR text. | once |
| A review comment | Collect the facts, give a verdict, act, reply. See below. | |
| The base branch moved and conflicts | Merge the base in, fix the conflicts, run the checks, push. | never force-push |
| Someone else pushed to the branch | Pull it in, carry on from it. | never overwrite |
| All green, approved, nothing open | Tell the user: ready to merge. | a person merges, always |
| Merged | Mark the feature done, remove its worktrees, refresh the system map, write lessons. | |

Review comments. A comment is a claim, not an order. First collect the facts (the code, the spec,
the tests, the rules, the history). Then one verdict:

| Verdict | When | Action |
| --- | --- | --- |
| `fix` | A real problem inside this change. | Fix, push, reply with the commit. |
| `part` | Right, but part of it does not belong in this PR. | Fix the part that belongs. Say what is left, and list it as a follow-up in the PR text. |
| `decline` | Not a problem: already handled, a false alarm, against the spec or a team rule. | Reply with the reason and the proof. No code change. |
| `answer` | It was a question. | Answer with file and line. |
| `to_you` | It changes the plan or the design. Or it is about security, money or lost data and is not a clear fix. Or the reviewer said no a second time. | Post nothing. Show the user the comment, the facts and a suggested reply. |
| `none` | Praise, or out of date. | No reply. |

Rules for replies:

- The decision comes first: "Fixed in <commit>.", "Fixed in part.", "Not changing this.", or the answer.
- Then one reason with proof: a commit, a file and line, a test name, or a part of the spec.
- At most three sentences. Simple English.
- Never: thanks, praise, "great catch", "good point", "done!", sorry.
- chopchop pushes back at most `limits.push_back` times on one comment. After that: `to_you`.
- It never declines a comment about security, money or lost data by itself.
- A bot's comment gets the same check as a person's.
- Comments with the same cause are fixed together, in one commit. Each still gets its own reply.
- It waits until a review is finished before it acts.
- `land.replies`: `all` posts every reply by itself. `fixed` posts only fix replies, the rest
  wait for a yes. `ask` posts nothing without a yes.
- Everything is kept in `land.md` (for people) and `work/land.json` (for the dashboard): each PR,
  each check, each comment, its facts, verdict, reply and state.

Watching: it polls while the chat is open (about once a minute, with a time limit per wait). When
the chat was closed, the next `/chopchop:factory` catches up first.

Never: merge a PR, close a PR, force-push, push to the base branch, ask for or print a token.

## 10. Learning

- Each run writes lesson candidates to `lessons/inbox/` as it goes:

| Signal | Proposed lesson | Lands in |
| --- | --- | --- |
| A review comment with verdict `fix` or `part` | A review rule, so our reviewer catches it next time. | `rules/learned.yaml` |
| A `decline` the reviewer accepted | A note on why it is done this way here. | `notes/learned.md` |
| A check that failed in CI after the local checks passed | A local check, or a fact about the pipeline. | a suggested config change, shown to the user |
| The same review finding in three or more tasks | A line in that repo's notes. | `notes/<repo>.md` |
| A change asked for at a gate | A standing note for the writer of that document. | `notes/learned.md` |
| A triage question the user answered | A fact, so it is not asked again. | `notes/learned.md` |

- After a feature's PRs are merged (or when the user asks), a retro agent groups the candidates,
  drops duplicates, checks each against the code, and writes proposals: small, exact, one rule for
  the files it is about, each with its source.
- `learning.lessons: ask`: a proposal waits for a yes or a no (in chat, or in the dashboard).
  `auto`: taken at once. `off`: nothing is collected.
- A yes writes the lesson to its file. `lessons/log.md` records every yes and no, with the why.
- chopchop never edits the team's own documents. When a lesson belongs there, it says so.
- A learned rule that matched nothing in the last 10 features, or caused declined findings, is put
  up for removal.
- Numbers per feature, kept so the dashboard can show a trend: review comments per PR and how
  many were real, fix rounds per task, checks that failed in CI after passing here, questions
  asked, hours from the command to ready.

## 11. The portal (dashboard)

- One page per feature with the line on top: the six stations, the one it is on, who it waits for.
- The documents of the feature: requirement, scope, design, spec, proof, land.
- The tasks, the PRs, each check and each review comment with its verdict and reply.
- The proof: tests, rules checked, spec match.
- A lessons page: proposals with yes and no, the log, the numbers over time.
- One waiting list across features: everything that needs a person.
- It starts by itself.

## 12. Rules for all work on this branch

- Python 3 standard library only. Tests are `unittest`, no network. Run a skill's tests with
  `(cd skills/<name> && python3 -m unittest discover -s tests)`. Every skill's tests must pass
  before a commit.
- `skills/stories/scripts/chopchoplib/config.py` and `features.py` are copies of the ones in
  `skills/tasks/scripts/chopchoplib/` and must stay identical.
- Scripts keep the state and say the one next move. Skills (SKILL.md) are short conductors.
  Agents do the reading and writing. The main chat never reads code or writes documents.
- Every SKILL.md starts with `---\nname: <folder>\n`. No long dash anywhere.
- People decide at gates. Agents never approve, merge, or mark a feature done.
- Commit on your own branch only. Never push. Never touch `main`.
