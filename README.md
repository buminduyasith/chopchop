# chopchop

A Claude Code plugin that takes a feature from a tracker key, or an idea in plain words, to pull
requests that are green, reviewed and ready for a person to merge.
People say yes at three gates. Agents read the code, build, review, test, fix and stay with the PR.

```text
/chopchop:factory PAY-120
/chopchop:factory let customers ask for a refund
```

chopchop holds no logins and talks to no tracker or git host by itself. It uses what your team
already has in the session: a connected tool (an MCP server), a CLI that is already logged in
(like `gh`), or a file you give it. If there is nothing, it asks you.

## Install

For one project (everyone who opens it gets chopchop), from a shell in that project:

```bash
claude plugin marketplace add buminduyasith/chopchop
claude plugin install chopchop@chopchop --scope project
```

Or in Claude Code: `/plugin marketplace add buminduyasith/chopchop`, then
`/plugin install chopchop@chopchop`. Leave out `--scope project` to install it only for you.

### Update

| You type | What it does |
| --- | --- |
| `/chopchop:update` | Gets the latest release (never unreleased work on main). Then run `/reload-plugins`. |
| `/chopchop:update --version 0.10.1` | Installs that release and stays on it. |
| `/chopchop:update --auto on` | Lets Claude Code update chopchop by itself from now on. |

## `/chopchop:factory`: the one command

The first time, it sets chopchop up for your folder (it asks a few questions and writes
`_chopchop/chopchop.yaml`). It starts the live dashboard by itself and says its link.

| You type | What happens |
| --- | --- |
| a tracker key or link, or an idea in words | A new feature starts and goes as far as it can. |
| nothing, or a feature (`1`, `PAY-120`, `refunds`) | It carries on from where things stood. |
| `approve`, "looks good", `approve Asha` | A yes at the open gate. For the design: who approved it. |
| notes on a document ("make the limit 14 days") | Feedback at the open gate. The document is written again, then it asks again. |
| "the story changed" | It reads the tracker again, shows what changed, and opens again only what the change touches. |
| "where are we", `--list` | Every feature: where it is and who it waits for. |
| "drop it" | The feature is marked dropped. Branches and PRs are kept. It never closes a PR. |
| `--auto` | No interview: guesses become listed assumptions. The gates still need their person. |

Everything is saved in files. You can close the chat at any point: `/chopchop:factory` carries on.

## The line and the three gates

```text
intake -> triage -> design -> spec -> build -> land
            you      lead     you             reviewers approve, a person merges
```

| Station | What happens | Gate | Main file |
| --- | --- | --- | --- |
| Intake | The epic and its stories, or your idea, are copied into one file. The tracker is read once. | | `requirement.md` |
| Triage | Agents check every story against the code. Each gets a verdict: fits, gap (work nobody wrote down), extra, clash or unclear. Then a few short questions, each with answers to pick and an "ask the BA" choice. The scope, in plain English. | **scope**: you | `scope.md` |
| Design | The real choices, a pick for each, two diagrams. A 10 minute read for the lead. | **design**: the lead | `design.md` |
| Spec | Every file, every test by name, the work packages. | **spec**: you | `spec.md` |
| Build | Task by task: tests first, then code, checks, a review by a fresh agent, fixes, one commit. Then the proof. | | commits, `proof.md` |
| Land | It opens one PR per repo, watches it, fixes failing checks and handles review comments. | | `land.md` |

- Triage is done when no story clashes and nothing is unclear. Questions only the BA can answer
  become a list you can paste.
- **Small work** (triage says `small`) gets a short design and a short spec, and the developer
  says yes at the design gate instead of the lead.
- Who says yes at each gate is set in the config: `you`, `lead`, `agent` (an agent review passes
  it) or `none`.
- **Stories from the tracker are locked**: chopchop never changes what the BA wrote, and every
  idea it has becomes a question. **Your own idea is open**: it suggests better ways and you pick.

## Where everything lives

Keep your repos in one folder. chopchop keeps all it makes in `_chopchop/` next to them. Open
Claude Code in that folder, or inside any of the repos. With only one repo, `_chopchop/` sits
inside the repo and is kept out of git.

```text
platform/
  docs/                           the team's shared documents. chopchop only reads them
  payments-api/                   repos. chopchop only adds branches
    docs/                         the repo's own documents. Read here too
  _chopchop/                      everything chopchop makes. Can be its own git repo
    chopchop.yaml                 the one config file
    rules/
      all.yaml                    the team's review rules for every repo
      <repo>.yaml                 rules for one repo
      learned.yaml                rules it learned. Each one says where it came from
    notes/                        chopchop's own notes, not the team's documents
      system-map.md               the map it made of the code (and system-map.json)
      <repo>.md                   how each repo codes and tests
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

- Your team's documents are never copied in. The config points to them.
- Each feature is built in its own git worktree, on one branch per repo
  (`feature/{key}-{slug}`, the same name in every repo). Your own checkout is never touched, and
  two features can be in flight at once.
- Every file a person reads is Markdown, in simple English, with a Summary on top.

## The config file

`_chopchop/chopchop.yaml`. The smallest one:

```yaml
project:
  base_branch: dev          # PRs go here. Only a person merges into it.
repos:
  payments-api:
    path: ../payments-api   # relative to this file
```

Everything else has a default: the gates (`scope: you, design: lead, spec: you`), drafts for new
PRs, replies posted by themselves, lessons that wait for your yes, two review rounds per task,
three tries per failing check. Your documents, per project and per repo, are listed under
`knowledge`; with nothing listed chopchop reads `docs/` next to the repos and each repo's `docs/`,
README, CLAUDE.md and AGENTS.md.

The full example, with every part explained, is
[`docs/factory/examples/platform/_chopchop.example/chopchop.yaml`](docs/factory/examples/platform/_chopchop.example/chopchop.yaml).
A wrong key or value stops every command with its line and how to fix it.

## Review rules

Two layers. Every matching rule applies, and a script (not the model) decides which rules match
the changed files.

**The base review** ships with chopchop and is always on, for any language:

| | |
| --- | --- |
| Does it work | B1 it does what the task says. B2 empty, zero, huge and missing values. B3 errors are handled, not hidden. B4 a second click, a retry, two things at once. |
| Is it safe | B5 no secrets in code or logs. B6 input is checked where it comes in. B7 who may call it is checked. B8 no injection. B9 personal data stays out of logs. |
| Data | B10 a data change can run twice, or be undone. B11 nothing that worked is removed without saying so. |
| Tests | B12 each test can fail and checks a real value. B13 the failure cases are tested. |
| Fit | B14 it looks like the code next to it. B15 no dead code or leftovers. B16 only the task's files changed. |
| Promises | B17 a public API or event keeps its shape, or the change is called out. |
| Waste | B18 nothing clearly wasteful, like a query inside a loop. |

**Your team's rules** live in `_chopchop/rules/`:

```yaml
rules:
  - for: "**/*.java"            # a glob. Quote it. ** crosses folders
    rule: New methods check required parameters for null.
    level: must                 # must (the default) blocks the commit. should is a note in the PR
skip:
  - "**/generated/**"           # never reviewed
base:
  off: [B18]                    # only in all.yaml: switch off one base check
```

- Each rule has a stable id (`all:R1`, `payments-api:R2`, `learned:R1`). Every finding names its
  rule, and the review report of each task lists every rule, the files it matched and the result.
- The builder gets the rules for the files it will touch before it writes a line.
- Extra reviewers (`review.reviewers`, like a security reviewer for `**/auth/**`) each run one more
  review pass with their own policy document.

## Proof

Before the PRs open, a fresh agent compares the finished change with the spec, item by item:
built, partly or missing. Missing items go back to the build once. `proof.md` gives the numbers
(new tests, all tests, rules checked and broken, the spec match) and what was not proved. Each PR
gets a short "Proof" part with the same numbers.

## Landing the PR

chopchop opens one PR per repo into the base branch, as a draft, and marks it ready when the checks
pass. The PRs of one feature link to each other and say the merge order. Then it stays with them:

| When | What chopchop does |
| --- | --- |
| A check fails | Reads the log, finds the cause, fixes it on the same branch, runs the local checks, pushes. At most 3 tries, then it tells you what it found. |
| A check is flaky | Runs it once more and says so in the PR. |
| A review comment comes | Collects the facts (code, spec, tests, rules, history), gives a verdict, acts and replies. |
| The base branch moved and conflicts | Merges the base in, fixes the conflicts, runs the checks, pushes. Never a force-push. |
| Someone else pushed | Pulls it in and carries on from it. |
| All green, approved, nothing open | Tells you: ready to merge. **A person merges, always.** |
| Merged | Marks the feature done, removes its worktrees, writes the lessons. |

A comment is a claim, not an order. Each gets one verdict: **fix** (fix, push, reply with the
commit), **part** (fix what belongs here, list the rest as a follow-up), **decline** (reply with
the reason and the proof), **answer** (a question, answered with file and line), **to you** (it
changes the plan, or it is about security, money or lost data, or the reviewer said no twice:
chopchop posts nothing and shows you the facts and a suggested reply), or **none** (praise, or out
of date).

How replies are written:

- The decision comes first: "Fixed in 1a2b3c4.", "Fixed in part.", "Not changing this.", or the answer.
- Then one reason with proof: a commit, a file and line, a test name, or a part of the spec.
- At most three sentences, in simple English.
- Never thanks, praise, "great catch", "good point", "done!" or sorry.
- It pushes back at most once on one comment. After that the comment comes to you.

`land.replies` says what it may post without asking: `all` (the default), `fixed` (only fix
replies), or `ask` (nothing without your yes).

## The learning loop

Each run writes small lesson candidates as it goes: a review comment that was a real fix, a
decline the reviewer accepted, a check that failed in CI after passing here, the same finding in
three tasks, a change asked for at a gate, a question you answered. After the PRs are merged a
retro agent groups them, drops duplicates, checks each against the code, and proposes small,
exact lessons: a review rule for `rules/learned.yaml`, or a line in chopchop's notes.

- With `learning.lessons: ask` (the default) each lesson waits for your yes or no, in chat or on
  the dashboard. `auto` takes them at once. `off` collects nothing.
- A yes writes the lesson. `lessons/log.md` keeps every yes and no, with the why.
- A learned rule that matched nothing in the last 10 features, or caused declined findings, is put
  up for removal.
- chopchop never edits your team's own documents. When a lesson belongs there, it says so.
- Numbers per feature (review comments per PR, fix rounds per task, CI failures after local
  passes, questions asked, hours to ready) are kept so you can see the trend.

## The dashboard

It starts by itself with `/chopchop:factory` and runs on your machine only (`127.0.0.1`).

- **Home:** one waiting list across features: every gate, every review comment for you, every
  stopped task, PRs ready to merge, every lesson. Each says what to do and what to type, with a
  Copy button. Below it, one card per feature.
- **A feature:** the line on top (six stations, the one it is on, who it waits for), then what you
  do next. Tabs: Scope (each story's verdict and the questions), Design, Spec, Build (the task
  board, each task's review report with every rule it was checked against), Proof, Land (each PR,
  each check, each comment with its verdict and reply), Activity, and Compare (design and spec side
  by side). Select text in a document to leave a note.
- **Lessons:** the proposals with yes and no buttons, the log, and the numbers over time. A yes or
  a no runs the lessons script; the page itself writes nothing.
- **Live:** it updates by itself when a file changes. Dark by default, with a light toggle.

It loads two fonts from Google Fonts and, only on pages that need them, the diagram and code
colour scripts from a pinned link. No file from your workspace is ever sent anywhere.

## Old folders and old config

Nothing you made with an older chopchop breaks.

- Old feature folders (straight in `_chopchop/`, with `requirements/`, `design/`, `spec/` and
  `brief.md`) keep working, with their old steps (groom, brief, design, spec, tasks, build, review)
  and their old names on the dashboard.
- The old config (`team`, `base_branch`, `repos` with `style`, `guidelines.md`, `agents` with
  `max`, `model` and `effort`, `auto`, `branches`) is still read. Odd values are warnings, never
  errors.
- Init can move an old workspace to the new layout, with a backup. Until then it stays as it is.

## Other commands

| Command | What it does |
| --- | --- |
| `/chopchop:run` | Still works: the older name of `/chopchop:factory`, kept for one release. |
| `/chopchop:list "<message>"` | Unchanged. One message becomes a feature list in plain words. You approve the list, and that is the only yes. Then for each feature fresh agents write the design and spec, a separate reviewer checks them, and the build loop opens the PRs. |
| `/chopchop:update` | Updates the plugin (see above). |

The other skills (stories, groom, learn, design, diagram, spec, tasks, auto, code, review, check,
comments, land, lessons, dashboard, init) are helpers. They are hidden from the slash menu, and
the factory starts each one at its station.

## Safety rules

- People decide at the gates. chopchop never approves a document by itself.
- It pushes only branches it made, with your own git login. Never the base branch, never a
  force-push.
- It never merges a PR, never closes one, and never touches your own checkout.
- It posts review replies by itself only as `land.replies` allows. A comment about security,
  money or lost data is never declined without you.
- In locked mode it never changes what the BA wrote.
- It never asks for, stores or prints logins or tokens.
- The dashboard listens on your machine only. It writes your review notes
  (`work/.dashboard-notes.json`); a lesson yes or no is written by the lessons script.

## Without the plugin

Copy the folders in `skills/` into a repo's `.claude/skills/`, and `agents/` into
`.claude/agents/` (`update` is only for the plugin). Every other skill needs `tasks` next to it.
Every script also runs without an agent, for example:

```sh
python3 skills/factory/scripts/chopchop_factory.py --list
python3 skills/factory/scripts/chopchop_factory.py --where 1
python3 skills/dashboard/scripts/chopchop_dashboard.py --start
python3 skills/lessons/scripts/chopchop_lessons.py --trend
```

## Try it on the sample

```sh
python3 evals/sample-project/setup.py --to /tmp/refunds
cd /tmp/refunds && claude
```

Then type `/chopchop:factory PAY-120`. The sample has 4 small repos and a few traps: two error
styles, a ledger service nobody mentions, and code that changed after it was cited.

## Develop

```sh
claude --plugin-dir .                 # try local changes; /reload-plugins after each edit
claude plugin validate . --strict
for s in skills/*/; do (cd $s && python3 -m unittest discover -s tests 2>&1 | tail -1); done
claude plugin eval . --scaffold       # agent evals on the sample project (slow: real runs)
```

Standard library only, Python 3.8+. The tests use local git repos and a fake `gh`, so no account
is needed. The factory plan is in `docs/factory/PLAN.md` and how its parts fit in
`docs/factory/CONTRACTS.md`. `docs/HANDOFF.md` is the guide for the next developer, and the
dashboard's look is in `docs/ui-style-guide.md`.

To release: set the new `version` in `.claude-plugin/plugin.json` and the same tag as `ref` in
`.claude-plugin/marketplace.json` (`"ref": "v0.10.2"` for 0.10.2), commit, push, then create
the `v0.10.2` tag and GitHub release on that commit. Installed copies only move when the
version changes, and the marketplace only installs release tags, so work on main between
releases reaches nobody. `skills/update/tests` fails if the two numbers disagree.

## License

MIT. See [LICENSE](LICENSE).
