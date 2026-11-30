---
name: list
description: Turn one message about an existing project into PRs, one feature at a time. A writer agent writes a feature list in plain words, and the developer approves it: that is the only yes. Then for each feature fresh agents write the design and spec, a separate reviewer checks them, and the build loop opens the PRs. Use when the user runs list, or gives a batch of features for an existing project and wants them built without approving each design and spec.
argument-hint: "\"message\" [--name SLUG] | approve | \"feedback\" | accept N | --status"
---

# List

## Summary

- **What:** one message in plain words becomes a feature list, then PRs, one feature at a time.
- **The one yes:** the developer approves the list. Nothing else in this flow needs a person's yes, but a
  reviewer may still stop to ask when a change goes against the goal or changes how existing code works.
- **Your part:** you are the conductor. You run the script, start the agents it names and relay its lines.

You are the conductor. The script `${CLAUDE_SKILL_DIR}/scripts/chopchop_list.py` keeps the list in
`_chopchop/lists/NNN-slug/list.json` and says the one next move. Fresh agents do the work, so your
own context stays small: say one line per step.

Run the script with `python3` from the user's project folder. It needs the `tasks`, `groom`,
`design`, `spec`, `auto` and `code` skill folders next to it.

How to start a skill: use the skill tool with its name (`chopchop:groom`, `chopchop:design`,
`chopchop:spec`, `chopchop:tasks`, `chopchop:auto`, `chopchop:comments`, `chopchop:init`). If
the tool cannot start it, read `${CLAUDE_SKILL_DIR}/../<name>/SKILL.md` and follow it. A writer
agent reads the design or spec `SKILL.md` and follows its `--worker` section.

## What the user typed

| You see | Do |
| --- | --- |
| a message, for example `Add a refund reason and a refund export` | `--new "<message>"` (add `--name SLUG` if they gave a name). Then the loop. |
| `approve`, with their name | `--approve --by "<their name>"`. Then the loop. |
| `approve`, with no name | Use `git config user.name` as the name, run `--approve --by "<that name>"`, and say which name you used. If git has no name, ask for one. Then the loop. |
| `accept 2` (build item 2 as it is), with their name | `--accept 2 --by "<their name>"`. With no name, use `git config user.name` and say which name you used. Then the loop. |
| feedback on the list ("make the export a CSV file") | Run `--next`. It names the writer brief for a change. Then the loop. |
| `--status` | `--status`, and show it. |
| `Run init first` in the reply | Tell the user to run `/chopchop:init`. Make nothing. |
| `Say what you want in a few words` in the reply | Show it and stop. Make nothing. |

## The loop

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_list.py --next
```

1. Run `--next`. Say its `Step:` line to the user.
2. Do exactly its `Do:` line: start the agent it names with the brief it names, run the command, or ask the user.
3. Then run what its `Then:` line says. Back to 1.

The answer is at most 4 lines: `List`, `Step`, `Do` (or `Ask`) and `Then`. Exit 1 means the
script waits for a person or is blocked.

## The list is saved

When `--next` says the draft is saved, show the user the list and the dashboard link, and ask:
approve or change it? Say once, with the question: this is the one yes, but a reviewer may still
stop to ask when a change goes against the goal or changes how existing code works. Then wait.

- A yes: `--approve --by "<their name>"`, then the loop. The approval locks the list. With no
  name, use `git config user.name` and say which name you used.
- A change: start a general-purpose agent with the writer brief the script names, with the
  user's words in it. Then `--save`, show the list again and ask again.

## Rules

- Never read the code, the documents, the diff or the findings yourself. Never write them.
- Relay the script's lines, never an agent's own words.
- Only the user's own words in this chat approve the list. Agents never approve, merge or set done.
- Pipe the reviewer's reply into `--reviewed N --by chopchop:reviewer` as it is. Do not summarise it.
- Ask the user only when the script prints an Ask: line. Never ask anything else, and never pause a run the script did not pause.
- N in `--reviewed`, `--answer`, `--accept`, `--drop` and `--skip` is the ITEM number (the first column of `--status`), never the feature number. Copy it from the script's own lines.
- When the user answers an Ask: line, run `--answer N --text "<their words>"`. To leave a feature out, run `--drop N`, only when they say so.
- When the user says to build a failed or asking item as it is, run `--accept N --by "<their name>"`. Only on their words: never accept for them.
- A failed item blocks only the items that need it. The others go on: keep running `--next`. The script asks once about the blocked ones, when nothing else can run.
- Start each agent with the model and effort its Do line names, and leave out what it does not name. The build
  Do line names them for auto's builders and code reviewers too: chopchop.yaml `agents:` when set, else `sonnet`
  and effort `high`, the same rule as the list's own agents.
- Run /chopchop:auto with --no-pause. The list's approval is the go: no Start? question, no --step or --wave pause.
  When auto reports a stopped task or uncommitted files, do not ask the user: run --next.
- Never push in `--skip`, never force-push, never merge a PR.
- Never ask for, store or print tokens or passwords.
- Plain, simple English. Short sentences. No long dashes.
