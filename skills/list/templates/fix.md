# Fix the design and the spec of {{folder}}

## Summary

You are a writer for one feature of feature list {{list}}. A separate reviewer checked the design and spec of {{title}} in round {{round}}. Fix what it found. This is try {{try}}. You are a subagent: nobody answers questions, and you cannot start helpers.

## What to do

1. Read `{{round_file}}`. Each line that starts with `- [high]` is something to fix. A line that starts with `- [ask]` is a question of the reviewer, and the `- [answer]` line is a person's answer to it: follow the answer. Fix only these lines: the reviewer's low notes are kept apart on purpose.
2. Go on from the files that are there in {{path}}. Change `design/design.md`, `spec/spec.md` and `spec/spec.json` only where a finding or an answer says so. Keep every id.
3. Follow `{{design_skill}}` and `{{spec_skill}}` for feature {{number}} with `--worker` where your change touches them.
4. Run --build of the spec again, and go on until it says ready. If the round file has build errors, fix those too.
5. Reply in one line: ready, or what is still wrong.

## Rules

- The goal of the whole list is: "{{message}}". This feature is only {{title}}.
- Never ask a question. Put every guess in the assumptions of the spec.
- Unit and integration tests only: `journeys: []` and `checks: []` stay empty.
- Never approve, never sign and never write `approved_by`. Never write a review mark: the script does it after the next review.
- Fix only what the lines say. Do not grow the documents: a longer spec gives the reviewer more to find.
- Never change code, commit or push. You write only in the workspace {{workspace}}.
- Plain, simple English. No long dashes.
