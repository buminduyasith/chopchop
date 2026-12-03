# Stream F: proof

Goal: before the PR opens, show what was proved. PLAN section 8. CONTRACTS 5.6, 6.3 (the proof hook).

You own: the `check` skill, a new `chopchoplib/proof.py`, a new `agents/spec-checker.md`.

Read first: the check skill and `check.md` today, `spec.json` (rules, files, tests, journeys,
contracts, work packages), the task and verify files under `work/`, the review reports of
CONTRACTS 5.3.

Build:

1. Spec match (`check --proof <feature>`): the script writes a pack (the spec items, the diff of
   each repo's feature branch against its base, the task list). One fresh `spec-checker` agent
   says for every item `built`, `partly` or `missing`, with where. The script checks the shape.
2. Missing or partly built items go back to the build ONE time: the script writes a fix brief, a
   builder agent builds it in the worktree, the repo's checks run, one commit, then the spec
   match runs again. After that round the leftovers are listed under "not proved".
3. `layout.proof_data` in the shape of CONTRACTS 5.6 and `proof.md` (`layout.proof`) for people:
   tests (new and in total, passed and failed, per repo), rules (checked, broken, notes, from the
   review reports), spec match, and what was not proved. Plain English.
4. `proof.pr_section(feature)`: the short "Proof" part for the PR text.
5. `cfg.proof()["spec_match"]` false: skip the spec match, still write the tests and rules numbers.
6. Keep what the check skill does today for v1 features (`check.md`).
7. Log `proof` events.

Done when: tests cover a clean match, a missing item that is built in the one extra round, a
leftover that lands in "not proved", the numbers from fake review reports, `pr_section`, the
skip switch, and the v1 check flow still passing.
