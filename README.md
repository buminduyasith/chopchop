# chopchop

A Claude Code plugin. You give it a tracker key or an idea. It gives you pull requests that are
green, reviewed and ready for a person to merge. You say yes at three points. Agents do the rest.

```text
/chopchop:factory PAY-120
/chopchop:factory let customers ask for a refund
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-works-dark.svg">
  <img alt="How chopchop works. 1 Intake: your tracker key, link or idea. 2 Triage: agents check each story against the code and ask you a few questions, then you approve the scope. 3 Design: the lead approves. 4 Spec: you approve. 5 Build: one task at a time, tests, code, checks, review, fix, commit. 6 Land: it opens one PR per repo, fixes failing checks and answers review comments, and a person merges. A live dashboard shows it all." src="docs/images/how-it-works-light.svg" width="100%">
</picture>

## Contents

- [What you need](#what-you-need)
- [Install](#install)
- [Your first feature](#your-first-feature)
- [What you can type](#what-you-can-type)
- [Many small features: the list](#many-small-features-the-list)
- [The dashboard](#the-dashboard)
- [What it never does](#what-it-never-does)
- [Where the files go](#where-the-files-go)
- [Settings](#settings)
- [Update](#update)
- [Work on chopchop](#work-on-chopchop)

## What you need

| You need | Why |
| --- | --- |
| [Claude Code](https://claude.com/claude-code) | chopchop is a plugin for it. |
| `git` | It works on branches in your repos. |
| Python 3.8 or newer | Its scripts use Python. Nothing to `pip install`. |
| `gh`, logged in | To open the PRs and stay with them on GitHub. |
| A tracker tool (optional) | To read a Jira, Linear, GitHub or Azure key. Without one, give it a file, paste the stories, or just say the idea. |

chopchop holds no logins. It uses what you already have and never asks for a token.

## Install

Run this in a terminal, in the folder that holds your repos (or inside one repo):

```bash
claude plugin marketplace add buminduyasith/chopchop
```

```bash
claude plugin install chopchop@chopchop --scope project
```

`--scope project` turns it on for this folder only. Leave it out to have it everywhere.

Then open Claude Code in that folder. If it was already open, run `/reload-plugins`.

## Your first feature

Start with a small feature, on a repo you own. chopchop posts replies on the PR by itself (you
can change that in [Settings](#settings)).

1. **Open Claude Code** in the folder that holds your repos.

2. **Type the command** with a tracker key, a link, or an idea in plain words.

   ```text
   /chopchop:factory let customers ask for a refund
   ```

3. **Answer the setup questions.** Only the first time. It asks which repos, which branch you
   work from, and the code style. It makes a `_chopchop/` folder and gives you a dashboard link.

4. **Answer its questions about the feature.** It checks your request against the real code and
   asks only what the code cannot answer. Each question has answers to pick.

5. **Approve the scope.** This is what will be built, in plain English. Say `approve`, or say
   what to change.

6. **Get the design approved.** It gives you a message to send to your lead. When they say yes,
   tell it: `approve Asha`. For small work it asks you, not the lead.

7. **Approve the spec.** This is the build plan: every file and every test.

8. **Wait.** It builds task by task, tests first, with a review of every task. Then it opens one
   PR per repo, as a draft, and marks it ready when the checks pass.

9. **Merge.** It fixes failing checks and answers review comments. When the PR is green and
   approved it says "ready to merge". You merge. It never does.

You can close the chat at any time. Everything is saved in files. `/chopchop:factory` with
nothing after it carries on from where it stood.

A run looks about like this (the words will differ):

```text
you       /chopchop:factory let customers ask for a refund
chopchop  Live dashboard: http://127.0.0.1:...
          Triage: 3 stories checked against the code. 2 questions for you.
you       (you pick the answers)
chopchop  The scope is ready. Say approve to go on, or tell me what to change.
you       approve
chopchop  Design: done. Here is the message for your lead.
you       approve Asha
chopchop  Spec: done, 14 tests named. It waits for your yes.
you       approve
chopchop  Build: task 1 of 5 ... task 5 of 5. Proof: done. PR opened.
chopchop  Ready to merge. A person merges.
```

## What you can type

You only need one command. What comes after it can be plain words.

| You type after `/chopchop:factory` | What happens |
| --- | --- |
| a key, a link or an idea | A new feature starts. |
| nothing, or a feature number | It carries on from where it stood. |
| `approve` | A yes at the open gate. For the lead's gate, add the name: `approve Asha`. |
| notes on a document ("change the limit to 14 days") | The document is written again, then it asks again. |
| "the story changed: ..." | It reads the change and opens again only what it touches. |
| "where are we" | Every feature: where it is and who it waits for. |
| "drop it" | The feature is dropped. Branches and PRs are kept. |
| `--auto` with a key or an idea | It asks no questions on the way. The three yeses are still yours. |

The commands you can type:

| Command | Use it to |
| --- | --- |
| `/chopchop:factory` | Take one feature from an idea to PRs. This is the main one. |
| `/chopchop:list` | Build many small features from one message, with one yes. |
| `/chopchop:update` | Get the latest release. |

The other skills are helpers. The factory starts them when it needs them.

## Many small features: the list

Use the list for a batch of small changes in a project that already exists, when you do not want
to approve each design and spec.

```text
/chopchop:list "add a refund reason and a refund export"
```

1. A writer agent turns your message into a feature list in plain words.
2. You say `approve`, or say what to change. This is the only yes.
3. For each feature, fresh agents write the design and the spec, another agent reviews them, and
   the build loop opens the PRs.
4. `/chopchop:list --status` shows where each one stands.

A reviewer may still stop to ask you, when a change goes against the goal or changes how
existing code works. Run `/chopchop:factory` one time first, so the setup exists.

| | Factory | List |
| --- | --- | --- |
| Start from | A tracker key, a link or an idea | One message, many features |
| You approve | The scope, the design (lead), the spec | The list, one time |
| Good for | A feature that needs a lead's eye | A batch of small, clear changes |

## The dashboard

The factory starts a local page and gives you the link. It updates by itself.

- One waiting list on top: everything that needs a person, across features.
- Every feature: its station, and who it waits for.
- The scope, the design and the spec. Compare shows the design and the spec side by side.
- The tasks, the proof, each PR with its checks, and each review comment with its reply.
- You can add notes on a document and copy them back into the chat.

It runs on your machine only (`127.0.0.1`) and sends nothing anywhere. You approve in the chat,
not on the page.

## What it never does

- It never approves by itself. People decide at the gates.
- It never merges or closes a PR, never force-pushes, never pushes your base branch.
- It never touches your own checkout. It builds in a separate working copy (a git worktree).
- It never asks for, stores or prints a login or a token.

## Where the files go

```text
platform/                 open Claude Code here
  payments-api/           your repos. chopchop only adds branches
  payments-web/
  docs/                   your documents. chopchop only reads them
  _chopchop/
    chopchop.yaml         the one config file
    rules/                your review rules: all.yaml, <repo>.yaml, learned.yaml
    notes/                chopchop's own notes about your code
    lessons/              what it learned, waiting for your yes
    features/
      001-PAY-120-refund-reason/
        requirement.md  scope.md  design.md  spec.md
        tasks/  proof.md  land.md
```

With one repo, `_chopchop/` sits inside it and is kept out of git.

What each station leaves behind:

| Station | What you get |
| --- | --- |
| Intake | `requirement.md`: what was asked, copied one time. |
| Triage | `scope.md`: each story checked against the code, then the scope in plain English. |
| Design | `design.md`: the real choices, a pick for each, two diagrams. |
| Spec | `spec.md`: every file, the tests by name, the work in packages. |
| Build | Commits on one branch per repo. |
| Land | `proof.md` and `land.md`: what was proved, the PRs, each check, each comment and reply. |

## Settings

The setup questions write `_chopchop/chopchop.yaml` for you. The smallest one that works:

```yaml
project:
  name: payments
  base_branch: main

repos:
  payments-api: ../payments-api
```

Everything else has a default. A full example with every setting is in
[`docs/factory/examples/`](docs/factory/examples/platform/_chopchop.example/chopchop.yaml).
The ones people change most:

| Setting | What it does | Default |
| --- | --- | --- |
| `lines.factory.gates` | Who says yes to the scope, the design and the spec. | you, lead, you |
| `land.replies` | What it may post on a PR without asking: `all`, `fixed` or `ask`. | `all` |
| `learning.lessons` | `ask`: a lesson waits for your yes. Or `auto`, or `off`. | `ask` |
| `agents` | The model and effort for each role. | sonnet, high |
| `limits.helpers_at_once` | How many helper agents run at the same time. Use 1 on a small machine. | 3 |

### Your review rules

chopchop has its own base review of 18 checks that works for any language. You add your team's
rules in `_chopchop/rules/`, each for the files it is about:

```yaml
rules:
  - for: "**/*.java"
    rule: New methods check required parameters for null.
  - for: "**/migrations/**"
    rule: A migration can run twice without harm.
    level: should        # must (the default) blocks the commit. should is a note in the PR
```

The builder gets the matching rules before it writes. The reviewer checks each one.

### Review comments

A review comment is a claim, not an order. chopchop collects the facts first, then picks one:
fix it, fix a part, decline with the reason, answer, or bring it to you. Replies are short: the
decision first, then one proof. It pushes back once. A second "no" from the reviewer comes to you.
It never declines a comment about security, money or lost data by itself.

### It learns

A lead's comment, a check that failed in CI but passed locally, or a question you answered can
become a lesson. After a merge it proposes them. You say yes or no. A yes becomes a rule or a
note for every later run.

## Update

```text
/chopchop:update
```

Then run `/reload-plugins`. It installs releases only, never unreleased work. chopchop reads only
the current folders (`_chopchop/features/`) and config. An old workspace (feature folders right in
`_chopchop/`, or `team:` at the top of `chopchop.yaml`) is not read: say "set up chopchop" and the
init skill writes a new config.

## Work on chopchop

Clone the repo and load it from the folder, so your changes are live:

```bash
git clone https://github.com/buminduyasith/chopchop.git
```

```bash
claude --plugin-dir ./chopchop
```

After a change, run `/reload-plugins` in that chat.

Run every test, from the repo root. Each line must say `OK`:

```bash
for s in skills/*/; do printf "%-22s " $s; (cd $s && python3 -m unittest discover -s tests 2>&1 | tail -1); done
```

How the repo is laid out:

```text
.claude-plugin/          plugin.json (the version), marketplace.json (the release)
agents/                  the helper agents: explorer, architect, builder, code-reviewer, ...
skills/<name>/SKILL.md   what the agent does at that step
skills/<name>/scripts/   Python for what must be the same every time
skills/<name>/tests/     unittest
skills/tasks/scripts/chopchoplib/   the shared library
docs/                    the plan, the contracts and the handoff guide
evals/                   agent evals (claude plugin eval .)
```

The rules of the code:

- Python 3 standard library only, and it must run on Python 3.8.
- Tests are `unittest`, with no network.
- Scripts keep the state and print the one next move. A `SKILL.md` is a short conductor.
- Simple English in every file, and no long dashes. Tests fail on them.

Read next: [`docs/HANDOFF.md`](docs/HANDOFF.md) is the guide for a new developer,
[`docs/factory/PLAN.md`](docs/factory/PLAN.md) is the plan, and
[`docs/factory/CONTRACTS.md`](docs/factory/CONTRACTS.md) says how the parts fit. Versions and
releases are in [`CLAUDE.md`](CLAUDE.md). To redraw the picture above, run
`python3 docs/images/make_how_it_works.py`.

## License

MIT. See [LICENSE](LICENSE).
