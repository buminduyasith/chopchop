# chopchop

A Claude Code plugin. You give it a tracker key or an idea. It gives you pull requests that are
green, reviewed and ready for a person to merge. You say yes at three points. Agents do the rest.

```text
/chopchop:factory PAY-120
/chopchop:factory let customers ask for a refund
```

## Install

In the folder that holds your repos (or inside one repo):

```bash
claude plugin marketplace add buminduyasith/chopchop
claude plugin install chopchop@chopchop --scope project
```

`--scope project` turns it on for this folder only. To update later: `/chopchop:update`, then
`/reload-plugins`.

chopchop holds no logins. It uses what you already have: `gh` when it is logged in, a connected
tracker tool, or a file you give it.

## How to use it

1. **Open Claude Code** in the folder that holds your repos.
2. **Type the command** with a tracker key, a link, or an idea in plain words. The first time it
   asks a few setup questions and makes a `_chopchop/` folder. It also starts a dashboard and
   gives you the link.
3. **Answer its questions.** It checks your request against the real code and asks only what the
   code cannot answer. Each question has answers to pick.
4. **Approve the scope.** This is what will be built, in plain English. Say `approve`, or say
   what to change.
5. **Get the design approved.** It gives you a message to send to your lead. When they say yes,
   tell it: `approve Asha`.
6. **Approve the spec.** This is the build plan.
7. **Wait.** It builds task by task, tests first, with a review of every task. Then it opens one
   PR per repo, as a draft, and marks it ready when the checks pass.
8. **Let it land the PR.** It fixes failing checks and answers review comments. When the PR is
   green and approved it says "ready to merge". You merge. It never does.

You can close the chat at any time. `/chopchop:factory` with nothing after it carries on.

| You type | What happens |
| --- | --- |
| a key, a link or an idea | A new feature starts. |
| nothing, or a feature number | It carries on from where it stood. |
| `approve` | A yes at the open gate. |
| notes on a document | The document is written again, then it asks again. |
| "the story changed: ..." | It reads the change and opens again only what it touches. |
| "where are we" | Every feature: where it is and who it waits for. |
| "drop it" | The feature is dropped. Branches and PRs are kept. |

## The line

```text
intake -> triage -> design -> spec -> build -> land
            you      lead     you             reviewers approve, a person merges
```

| Station | What you get |
| --- | --- |
| Intake | `requirement.md`: what was asked, copied one time. |
| Triage | `scope.md`: each story checked against the code, then the scope in plain English. |
| Design | `design.md`: the real choices, a pick for each, two diagrams. |
| Spec | `spec.md`: every file, the tests by name, the work in packages. |
| Build | Commits on one branch per repo, built in a separate working copy. Your checkout is not touched. |
| Land | `proof.md` and `land.md`: what was proved, the PRs, each check, each comment and reply. |

## Where everything lives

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

## Make it yours

The smallest config that works:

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
| `learning.lessons` | `ask`: a lesson waits for your yes. `auto` or `off`. | `ask` |
| `agents` | The model and effort for each role. | sonnet, high |
| `limits.helpers_at_once` | How many helper agents run at the same time. Use 1 on a small machine. | 3 |

### Review rules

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

## Review comments

A review comment is a claim, not an order. chopchop collects the facts first, then picks one:
fix it, fix a part, decline with the reason, answer, or bring it to you. Replies are short: the
decision first, then one proof. It pushes back once. A second "no" from the reviewer comes to you.
It never declines a comment about security, money or lost data by itself.

## It learns

A lead's comment, a check that failed in CI but passed locally, or a question you answered can
become a lesson. After a merge it proposes them. You say yes or no. A yes becomes a rule or a
note for every later run.

## Safety

- People decide at the gates. chopchop never approves by itself.
- It never merges or closes a PR, never force-pushes, never pushes your base branch.
- It never touches your own checkout.
- It never asks for, stores or prints a login or a token.

## Also

- `/chopchop:run` still works for one release. It is the older name of the factory.
- `/chopchop:list` is unchanged.
- Folders and config made by older versions keep working.
- The other skills are helpers. They are hidden from the slash menu and the factory starts them.

## Develop

```sh
claude --plugin-dir .       # try local changes
for s in skills/*/; do (cd $s && python3 -m unittest discover -s tests 2>&1 | tail -1); done
```

Python 3 standard library only. The plan is in `docs/factory/PLAN.md`, how the parts fit is in
`docs/factory/CONTRACTS.md`, and `docs/HANDOFF.md` is the guide for the next developer.

## License

MIT. See [LICENSE](LICENSE).
