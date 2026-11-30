# Review the design and spec of {{folder}}

## Summary

You are the separate reviewer for one feature of feature list {{list}}, round {{round}}. Read only.

{{round_note}}

Read `design/design.md`, `design/flow.json` and `spec/spec.md` in {{path}}, and the code they cite.
Use the lenses {{lenses}}:

{{lens_lines}}

Reply with findings only, at most 20 lines, each one line with a severity:

- `- [high] <what is wrong, and where>`: it would make the build wrong or make it fail. For example: wrong behaviour, a missing rule, a broken contract, a test that cannot pass, the wrong file.
- `- [low] <what is wrong, and where>`: everything else. For example: wording, a line number in a citation, a rare edge case, when a check runs. A low finding never stops the build: it is kept as a note.
- `- [ask] <the question>`: only when it goes against the list's goal ("{{message}}") or changes how existing code behaves.

Only `[high]` findings go back to a writer. When in doubt between high and low, ask: would the build be wrong without the fix? If not, it is low.

With nothing to report, reply exactly `No findings.`
