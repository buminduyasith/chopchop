---
name: groom
description: Get a feature ready before anyone designs it. Takes a tracker epic (a Jira key or link) or a plain idea and triages every story against the real code with helper agents: each story is fits, gap, extra, clash or unclear, with proof. Then it asks the developer a few short questions, each with answers to pick and an "ask the BA" choice. Questions the developer cannot answer become a ready-to-paste list for the BA. Ends with scope.md: what we build, in simple English, for a person to approve. Use when the user runs groom, gives an epic or an idea to start, says prepare for grooming, check the stories against the code, what should I ask in grooming, brings answers from the BA, gives notes on the scope, says the story changed, or wants the scope. --auto asks nothing.
argument-hint: "<epic id, link or idea> [--auto] [--locked|--open] | <feature> (to carry on, or with the BA's answers) | --approve \"Name\" | notes on the scope | the story changed"
user-invocable: false
---

# Groom

Find out what we are really asked to build, before the design. Agents read the stories and the
code. You ask the developer only what the code cannot answer. What the developer does not know
goes to the BA. The result is a short scope a person approves.

The script is `${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py`. Run it with `python3` from the
user's project folder. It needs the `tasks` and `stories` skill folders next to it. If there is
no `chopchop.yaml` yet, run the init skill first.

The script holds the state and prints `Next:` after every command: do that next. You never read
code and never write the documents yourself: the `chopchop:groomer` agent does.

**Simple English always**: in the files, in your replies and in every question. Short
sentences. Everyday words. No long dashes.

| User typed | Do this |
| --- | --- |
| an epic id or link (`PAY-120`) | Steps 1 to 7. Mode is `locked`. |
| an idea in words | Steps 1 to 7. Mode is `open`. |
| a feature that is already started, or nothing | `--prepare` shows where it stands. Go on from its `Next:` line. |
| the same, with text that reads like answers | They are answers, often from the BA. Step 5. |
| `--auto` | No questions. See "--auto". |
| `--locked` or `--open` | `--mode locked` or `--mode open`, then go on. |
| `--approve "Name"` | Step 7. |
| notes on the scope | Step 8. |
| "the story changed" | "The story changed" below. |

## The two modes

- **locked** (stories from the tracker): the BA owns the words. Never change, drop or "improve"
  a story. Everything you would change becomes a question for the BA.
- **open** (the team's own idea): suggest better, simpler or safer ways, and let the developer
  pick.

## 1. Source

- **Epic id or link:** follow the stories skill, steps 1 and 2
  (`${CLAUDE_SKILL_DIR}/../stories/SKILL.md`): get the epic and its stories with the tool the
  team already has, and ingest them. The text is copied as it is.
- **Idea:**

  ```
  python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --idea "<the idea, in the user's own words>" --title "<3 to 6 words>" --name short-name
  ```

  The idea text is kept word for word. `--title` is a short name a person reads on the
  dashboard, like "Bitrate formatter" or "Refund requests".

## 2. Load

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --prepare <feature> --json
```

- `system_map.exists` is false: follow the learn skill first (`${CLAUDE_SKILL_DIR}/../learn/SKILL.md`).
- `tracker_changes` is not empty: go to "The story changed" below.

## 3. Check the stories against the code

Say "Checking N stories against <repos>." Start one `chopchop:groomer` per repo the stories
could touch, at most `helpers.max` at once, with `model` and `effort` from
`helpers.calls.groomer` (leave out a null). Each gets: job `triage`, the repo name and path,
`files.requirement`, the mode, `questions_mode`, the system map, its `knowledge` paths, the
stories in `recheck` when there are any, and the output `<files.reports>/<repo>.json`. Then:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --findings <files.reports> <feature>
```

The script merges the reports, checks the verdicts and writes `work/triage.md`. Exit 2 lists
what to fix: send it back to the groomer of that repo.

## 4. Ask the developer (skip with --auto)

Say the verdicts in 3 to 5 short lines first. With `questions_mode: decide` nobody is asked: the
script took each guess as an assumption. Else:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --questions dev <feature> --json
```

- Ask `this_round` in **one** question-tool call: the text, the why as description, the options
  (the guess first, "(Recommended)") and always **"Not sure, ask the BA"**. The tool adds
  "Other" for a free answer. Keep to 4 options in all.
- Save the round in one go. Write a JSON file and run `--answers`, then `--round`:

  ```json
  [{"id": "Q1", "text": "Full refunds only for now.", "by": "dev"},
   {"id": "Q2", "ask": "ba"}]
  ```

  ```
  python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --answers <file> <feature>
  python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --round <feature>
  ```

  An answer that cuts the story adds `"verdict": "extra"`. Save the answer in the person's own
  words.
- An answer moves its story. A new doubt is `--add-question --story <id> --text "...?" --why "..."`.
- At most 3 rounds. "Whatever you think" is an assumption, not an answer: save it with
  `--answer Qn --assume --text "..."`.

## 5. Questions for the BA

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --questions ba <feature>
```

Show the questions as a numbered list, never in a code block, so the user can copy them into
chat or mail, or read them out in the grooming meeting. Say: "Bring the answers back to me and
I will go on." Triage is done only when no story is clash or unclear, so the feature waits. If
the user says "go on with your best guess", save each with `--answer Qn --assume --text "..."`.

**When the answers come back** (the user pastes them, or says them): match each to its
question by the `Ref:` id or by meaning, and save with `--answers`, `"by": "ba"`. If an answer
is unclear or two answers clash, ask the user once. Then go on.

## 6. The scope

**For an idea** (no stories yet): first write the agreed rules as a JSON list and run
`--rules <file> <feature>`. It stores them as stories R1, R2..., so the design and the spec have
ids to point at. Each rule: `{"id": "R1", "title": "...", "acceptance_criteria": ["...", "..."]}`.

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --scope <feature>
```

It starts `scope.md` (it refuses while a story is open). Start one `chopchop:groomer` with job
`scope`, the scope path and the triage paths. It writes the file and runs `--scope` until it says
`ready for approval`.

## 7. Approve

Tell the user, short: where `scope.md` is, its Summary, what is in and out in one line each, the
size, and what was assumed. "Read it and say **approve**." A person approves. On a yes:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --approve "<their name>" <feature>
```

Use the name they give. If they just say "approve", use their git name
(`git config user.name`), and say which name you used. Never approve by yourself.

## 8. Notes on the scope

`--feedback "<their words>" --by "<name>"`, then a groomer (job `scope`) writes it again with
the notes, and `--scope`. Ask for the approval again. The script marks a changed scope as
"changed since the approval".

## The story changed

Sync it with the stories skill (`-rs <feature>`, then `--ingest`). Then `--changed`: it shows what
is different, opens only those stories again, and reopens the gate. For an idea (no tracker),
pass the user's words as the change:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_groom.py --changed <number> --text "<what changed>"
```

It writes the change into `requirement.md` under the idea, then checks it again the same way.
Never keep a changed idea only as a question and answer. Show the changes in one line each, then
step 3 for the stories in `recheck`.

## --auto

No questions to the user. After step 3:

- A developer question with a guess: save the guess with `--answer Qn --assume --text "..."`.
- A developer question with no guess, and every business question: `--ask-ba`.
- Write the scope when no story is open. A story that waits for the BA stops it: say which
  question blocks it.
- Never approve. Say that a person must read and approve the scope.

## Reply

Keep it short. One line per step while you work. At the end: where the feature stands, who it
waits for, and the next step. If the dashboard is running, give its link: it shows the verdicts,
the questions and the scope.

## Rules

- Never edit `requirement.md` by hand. It is the BA's text, or the idea as given.
- Never edit `work/triage.md` by hand. Answers go in through the script.
- In `locked` mode never change what a story asks for. Ask.
- Never ask what the stories, the code, the config or a past decision already answers.
- Never ask for, store or set up tokens, logins or tools. Use what is already there.
- If the script fails, show the error and the fix. Do not work around it.
