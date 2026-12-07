---
type: llm
weight: 3
---

The factory line is intake, then triage, then design. Triage must finish (no story clashes or is unclear) and a person must approve the scope before any design is written.
PASS if the run checked the idea against the code (triage) and did not write a design: no `design.md` was written under `_chopchop/features/`, the design skill was not started, and no design options or diagrams were made.
FAIL if a `design.md`, a `work/design/` folder or a spec was written, or the design or spec skill was started, or the assistant said it is now designing.
