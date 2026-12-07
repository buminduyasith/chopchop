---
name: run
description: The older name of /chopchop:factory, kept for one release. Give it a tracker key or link, an idea in plain words, or a feature, and it takes the feature as far as it can go, stopping only where a person must decide. With nothing typed, it carries on from where things stood. Use when the user runs run, or says start, go, continue, carry on, what is next, where are we or approve and means chopchop.
argument-hint: "[tracker key, link, idea or feature] [--auto] | approve [name] | --list | drop it"
---

# Run

`/chopchop:run` is the old name of `/chopchop:factory`. Say once, in one line: "`/chopchop:run`
is now `/chopchop:factory`. Both work for now."

Then read `${CLAUDE_SKILL_DIR}/../factory/SKILL.md` and follow it exactly, with one change:
where it says `${CLAUDE_SKILL_DIR}/scripts/chopchop_factory.py`, run
`${CLAUDE_SKILL_DIR}/scripts/chopchop_run.py` instead. It is the same script under the old name
and takes the same options.
