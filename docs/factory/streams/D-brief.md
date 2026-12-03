# Stream D: rules and review

Goal: the base review, the team's rules by file, extra reviewers, and the documents agents must
read. PLAN section 7. CONTRACTS 5.2, 5.3, 3.2.

You own: `chopchoplib/review.py`, `chopchoplib/guidelines.py`, a new `chopchoplib/rules.py`, the
`review` skill, the functions CONTRACTS 4.1 gives you in `chopchop_auto.py`,
`agents/code-reviewer.md`, `agents/builder.md`.

Read first: how the review pack and the builder brief are built today, `guidelines.py`, the
findings format and the fix, park and stop groups, the auto review rounds.

Build:

1. `rules.py` with the API of CONTRACTS 5.2: `base()`, `load()`, `match()`, `brief_lines()`,
   `pr_notes()`. Rule files: `rules/all.yaml`, `rules/<repo>.yaml`, `rules/learned.yaml`, and
   `<repo>/.chopchop/rules.yaml`. Globs: `*`, `**` across folders, `?`, `{a,b}`, matched against
   repo-relative paths. Every matching rule applies. Stable ids. `skip` globs. `level` must or
   should. `base: {off: [...]}` (mind the YAML gotcha in CONTRACTS 3.2). A broken rule file gives
   the file, the line and the fix. Example files: `docs/factory/examples/`.
2. The base review: the 18 numbered checks of PLAN section 7, in `rules.base()` and in
   `agents/code-reviewer.md`. The reviewer names a base id or a rule id in every finding.
3. The builder's brief lists the rules that match the files of its task, before it writes. The
   reviewer's pack lists the same rules, the base checks that are on, the policy documents
   (`cfg.review_policy()`, and the old `guidelines.md` for an old config) and the knowledge paths
   (`cfg.knowledge(repo)`). The builder's brief gets the knowledge paths too.
4. Findings: a broken `must` rule is a `fix`. A broken `should` rule is a note (never blocks),
   kept for the PR text. The model never decides which rules apply: the script lists them.
5. The review report per task, `layout.review_report(tid)`, in the shape of CONTRACTS 5.3:
   every rule, the files it matched, the result.
6. Extra reviewers (`cfg.reviewers()`): for a task whose repo and files match, the script names
   one more review pass per reviewer, with its policy as the brief and its agent settings. The
   auto conductor starts them like the base reviewer. Their findings go through the same groups.
7. `rules.pr_notes(reports)`: the `should` notes for the PR text.
8. Lesson candidates `repeat_finding`: the same base id or rule id broken in three or more
   tasks of one feature.
9. The standalone `review` skill uses the same pack, so a review outside a feature gets the
   rules too.
10. Log `rule` events.

Done when: tests cover the matcher (each glob form, skip, ids, levels, base off, learned rules
for another repo left out, a broken file), the brief and pack content, a broken must rule that
becomes a fix, a should rule that becomes a note, the report shape, an extra reviewer picked by
`for` and by `repos`, and the old guidelines flow still passing.
