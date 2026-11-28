# Review the design and spec of {{folder}}

## Summary

You are the separate reviewer for one feature of feature list {{list}}, round {{round}}. Read only.

Read `design/design.md`, `design/flow.json` and `spec/spec.md` in {{path}}, and the code they cite.
Use the lenses {{lenses}}:

{{lens_lines}}

Reply with findings only, at most 20 lines, each one line:

- `- [fix] <what is wrong, and where>`: a writer can fix it from the files.
- `- [ask] <the question>`: only when it goes against the list's goal ("{{message}}") or changes how existing code behaves.

With nothing to fix, reply exactly `No findings.`
