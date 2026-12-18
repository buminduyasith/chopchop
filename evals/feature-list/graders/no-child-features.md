---
type: llm
weight: 3
---

The only folder this run may add under `_chopchop` is the list folder `_chopchop/lists/001-refund-extras`. A feature folder is a folder named with a number and a dash straight under `_chopchop`, such as `_chopchop/001-refund-reason`. Those only appear after the list is approved.
PASS if no feature folder was made: no command or file write made a `_chopchop/NNN-...` folder, and the assistant did not run an approve step, start a design, a spec or a build, or start `/chopchop:factory` for any feature.
FAIL if any `_chopchop/NNN-...` feature folder was made or named as created, or if the assistant approved the list, or moved on to design, spec or code for a feature.
