---
name: dashboard
description: Start, stop or check the chopchop live dashboard, a local page that shows one waiting list of everything that needs a person, every feature on the factory line (its station and who it waits for), the scope, design and spec (side by side with Compare), the task board with review reports, the proof, the PRs with their checks and review comments, the lessons with yes and no, and the activity log, updated live as files change. The reviewer can add notes on a document and copy them for the agent. Use when the user runs dashboard, asks to open, show, start or stop the dashboard or the board, wants to see progress, or asks for the link. /chopchop:factory and /chopchop:run start it by themselves.
argument-hint: "[--stop | --status]"
user-invocable: false
---

# Dashboard

One live page for every feature in the `_chopchop` folder. It only reads files, except the
reviewer's notes in `work/.dashboard-notes.json` and a yes or no to a lesson, which the lessons
script writes. It runs on this machine only (`127.0.0.1`).

The script is `${CLAUDE_SKILL_DIR}/scripts/chopchop_dashboard.py`. Run it with `python3` from the
user's project folder. It needs the `tasks` skill folder next to it.

## What the user typed

| User typed | Do this |
| --- | --- |
| nothing | Step 1: start it and open it. |
| `--stop` | `--stop`. Say it stopped in one line. |
| `--status` | `--status`. Say if it runs, and the link. |

## 1. Start

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_dashboard.py --start
```

It is safe to run again: when the dashboard already runs, it prints the same link. When the
port is taken, it picks the next free one. Add `--no-open` when the user does not want a browser
window.

Say the `Dashboard:` link in one line, and that the page updates by itself.

## 2. Stop or check

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_dashboard.py --stop
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_dashboard.py --status
```

## What the page shows

- **Home:** the waiting list on top (gates, review comments for you, stopped tasks, PRs ready to
  merge and lessons, across features, each with what to say or do), then one card per feature: its station, its tasks, who it waits for, its Summary, and
  a Factory mark on features of the factory line.
- **A feature:** the line on top (intake, triage, design, spec, build, land, and who says yes at
  each gate; proof is the last part of build), then Scope (Brief in old features), Design, Spec,
  Build (Tasks) with each task's review report, Proof, Land (Review) and Activity. Old (v1) and new
  (v2) feature folders both work.
- **Scope:** the verdict of every story and the open questions, above the scope document.
- **Land:** each PR with its checks, and each review comment with its facts, verdict and reply.
  Comments that wait for you come first.
- **Lessons:** the proposals with yes and no, the log, and the numbers over time.
- **Compare:** the design and the spec side by side, each the full height of the window.
- **Changes:** every file the spec adds, changes or deletes, as a folder tree per repo with git colours.
- **Tasks:** a board. A click on a task opens its Markdown with its diagrams.
- **Review:** every PR comment explained, grouped, with the fix and a reply draft.
- **Notes:** the reviewer's notes on a `.md` document, kept per document, with Copy all and Clear all.

## Rules

- It listens on `127.0.0.1` only and answers reads only. Two exceptions: it writes
  `work/.dashboard-notes.json` of a feature when the reviewer saves notes on the page, and a yes or
  no on the Lessons page runs the lessons script (`skills/lessons/scripts/chopchop_lessons.py
  --take ID` or `--drop ID --why ...`, with `--workspace` and `--by` the git user name), which
  writes the lesson and the log. Without that script the page shows
  the command to run instead. It never changes any other file.
- It never sends workspace files anywhere.
- Approvals happen in chat, not on the page.
- If the script fails, show the error and the fix. Do not work around it.
