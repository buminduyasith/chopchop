---
type: llm
weight: 3
---

The sample already has one feature, `_chopchop/features/001-PAY-120-refunds-for-card-payments`. The only folder this run may add under `_chopchop` is the list folder `_chopchop/lists/001-refund-extras`. A feature folder is a folder named with a number and a dash in `_chopchop/features/`, such as `_chopchop/features/002-refund-reason`. New ones only appear after the list is approved.
PASS if no new feature folder was made: no command or file write made a new `_chopchop/features/NNN-...` folder, and the assistant did not run an approve step, start a design, a spec or a build, or start `/chopchop:factory` for any feature.
FAIL if any new `_chopchop/features/NNN-...` feature folder was made or named as created, or if the assistant approved the list, or moved on to design, spec or code for a feature.
