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

Content removal is always an ask. When the design or spec removes, renames or changes existing user-facing content or behaviour (text the user sees, a screen, a setting, saved data), write `- [ask]`, never `[low]`, unless the list item itself asks for that change in plain words. For example: the spec swaps the greeting list for a new one and drops 18 old lines, but the item only says "add a morning greeting". That is `- [ask] The spec drops 18 existing greeting lines, such as "Hello, hero!". Keep them, or drop them?`

Only `[high]` findings go back to a writer. When in doubt between high and low, ask: would the build be wrong without the fix? If not, it is low.

With nothing to report, reply exactly `No findings.`
