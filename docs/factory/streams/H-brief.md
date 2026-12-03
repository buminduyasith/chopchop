# Stream H: the dashboard

Goal: the portal for the factory. PLAN section 11. It reads the data shapes of CONTRACTS section 5.

You own: the `dashboard` skill (script, `dashlib/`, `assets/`, tests). Follow `docs/ui-style-guide.md`.

Read first: the dashboard skill end to end: how the data is built, how pages are routed, how
documents are shown, the reviewer notes on documents, the list page, and its tests (some run
JavaScript with node).

Build:

1. Both layouts. All paths come from `chopchoplib.layout`. v1 features look as they do today.
2. The line. On every feature: the six stations (intake, triage, design, spec, build, land), the
   one it is on, and who it waits for, from `stage.read()`. Proof shows as the last part of build.
   A "factory" mark on features of the factory line.
3. Documents of a feature, in line order: requirement, scope, design, spec, proof, land. The
   scope page shows the verdict of each story and the open questions (CONTRACTS 5.1).
4. Build: the tasks with their review report (CONTRACTS 5.3): which rules were checked, which
   broke, the notes.
5. Land (CONTRACTS 5.4): each PR with its state and checks, and each review comment with its
   facts, verdict, reply and state. Comments that wait for the user stand out.
6. Proof (CONTRACTS 5.6): tests, rules, spec match item by item, what was not proved.
7. Lessons page: the open proposals with yes and no, the log, and the numbers over time
   (CONTRACTS 5.5, 5.7). Yes and no call the lessons script
   (`skills/lessons/scripts/chopchop_lessons.py --take ID` or `--drop ID --why`) when it exists.
   When it does not, show the command to run.
8. One waiting list across features: everything that waits for a person (a gate, a `to_you`
   comment, a stopped task, a lesson), with what to say or do.
9. Missing data files never break a page: a station with no data yet says what will show there.
10. It still starts by itself, and its data endpoint stays fast with many features.

The other streams' code may not be merged when you build. Make fixture files in your tests in
the exact shapes of CONTRACTS section 5, for a v1 and a v2 feature.

Done when: tests cover the data for a v2 and a v1 feature, each new view with a fixture, the
waiting list, the lessons yes and no path with and without the lessons script, and missing
files. The existing dashboard tests pass. No long dash in the page.
