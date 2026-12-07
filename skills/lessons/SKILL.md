---
name: lessons
description: Turn what went wrong in a chopchop run into small, checked lessons for the next one. Runs the retro on a feature (one retro agent groups the lesson candidates, drops duplicates, checks each against the code and writes proposals), shows the open proposals one line each, takes or drops them, puts learned rules that match nothing up for removal, and computes the feature's numbers and the trend. Use when a feature's PRs are merged, when the factory says lessons wait, or when the user asks about lessons, learned rules, the retro, or the numbers.
argument-hint: "[feature] [--retro F] [--take ID] [--drop ID --why ...] [--stale] [--numbers F] [--trend]"
user-invocable: false
---

# Lessons

What goes wrong in one run becomes a small, checked lesson for the next. Runs write lesson
candidates to `_chopchop/lessons/inbox/` as they go. This skill turns them into proposals, and a
yes writes each one where it lands. You never read code and never write the lesson yourself:
the script keeps the state, the retro agent reads and writes.

The script is `${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py`. Run it with `python3` from the
user's project folder. It needs the `tasks` skill folder next to it. Every command prints the
one next move. Follow it.

`learning.lessons` in `chopchop.yaml` decides: `ask` (a proposal waits for a yes), `auto` (taken
at once, you only say what was written), `off` (nothing is collected, nothing to do).

## 1. Look

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py [feature]
```

It shows the mode, the open proposals one line each, and the candidates not checked yet.

## 2. Retro (when there are candidates)

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --retro <feature>
```

It writes a pack. Start one fresh `chopchop:retro` agent with the model and effort the script
prints (leave them out when it prints none). Its prompt is only: "Read the pack at <pack path>
and write the file it names." Wait for it, then:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --retro <feature> --write <proposals path>
```

The script checks every proposal. When it refuses, send the agent the error lines once and run
`--write` again. A second refusal: tell the user what is wrong and stop.

## 3. Decide

In `auto` mode the script already took them. Say in one line each what was written and where.

In `ask` mode show each proposal on one line (id, the rule or note, where it lands) and ask the
user yes or no, a few at a time. Then:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --take ID [ID ...] --by "<name>" [--why "..."]
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --drop ID [ID ...] --why "<their reason>" --by "<name>"
```

A no always needs the user's reason. The end of an id is enough (`001-2`).

Where a yes lands:

| lands_in | What happens |
| --- | --- |
| `rules/learned.yaml` | A review rule, used by the builder and reviewer from the next task on. |
| `notes/learned.md`, `notes/<repo>.md` | A note the agents read. |
| `config`, `team_docs` | Nothing is written. Show the suggestion to the user: chopchop never edits the config or the team's documents. |

Every yes and no goes to `lessons/log.md` with the why, newest first (`--log` shows it).

## 4. Forgetting

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --stale
```

A learned rule that matched no file in the last 10 features, or whose findings were declined,
is put up for removal. A yes removes it. A no keeps it. Run it after a retro.

## 5. Numbers

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --numbers <feature>
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_lessons.py --trend
```

`--numbers` writes the feature's numbers (hours to ready, review comments per PR and how many
were real, fix rounds per task, CI failures after local checks passed, questions asked, changes
asked at gates). Run it once the PRs are ready or merged. A missing source shows as `none`.
`--trend` shows them over all features. Show the user only the lines the script printed.

## Rules

- Never guess a person's pronoun from a name. In a why, a proposal or a log line, use the
  person's name or "the user", and their own words where you can.
- One retro agent per feature. Never write proposals or lessons yourself.
- Never edit `chopchop.yaml` or the team's own documents because of a lesson.
- Never take a lesson in `ask` mode without the user's yes.
