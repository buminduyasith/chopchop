# Stream C: triage

Goal: today's groom step becomes triage, the gap check. PLAN section 5. CONTRACTS 5.1.

You own: the whole `groom` skill (SKILL.md, scripts, templates, tests) and `agents/groomer.md`.

Read first: the groom skill end to end, how it writes `grooming.md` and `brief.md` today, how
approval and feedback work, the BA question list, `--auto`.

Build, for v2 features (v1 features keep today's behaviour and files):

1. Verdicts. Each story gets `fits`, `gap`, `extra`, `clash` or `unclear`, with proof from the
   code. A `gap` is a new story the checkers add (`GAP-1`...). An `extra` has its reason. The
   groomer agent writes them; the script checks the shape.
2. Questions come from `clash` and `unclear` stories. A few at a time, each with answers to pick
   and an "ask the BA" choice. BA questions become a list to paste. An answer changes the story's
   verdict. With `cfg.questions("factory") == "decide"` nobody is asked: the agent picks the
   safest answer and it is written down as assumed.
3. The ready rule: triage is done when no `clash` and no `unclear` is open. The script enforces it.
4. Size (`small`, `medium`, `large`) and `has_states` (true or false, with one line of why).
5. `layout.triage_json` in the shape of CONTRACTS 5.1, `layout.triage_notes` for the details, and
   `scope.md` (`layout.scope`): plain English, for a person to approve. What you get, what you
   see, how to use it, what is in and what is out, the rules with examples, what was assumed, and
   the verdict of each story with one line of why. Front matter as CONTRACTS 5.1 says, with `size`.
6. The gate is `scope`. Approval and feedback work as for the brief today (the factory script
   calls your `--approve`). Notes on the scope write it again.
7. "The story changed": read the tracker again (through the stories skill, as today), show what
   is different, run triage again for the stories it touches, and mark the scope
   `changed_since_approval` so the gate opens again.
8. Lesson candidates (`answered_question`) for answers the user gave, as CONTRACTS 5.5 says.
9. Log `intake` and `scope` events.

Done when: tests cover each verdict, the ready rule, an answer that moves a story, the BA list,
`decide` mode, size and has_states, the scope front matter, approval, feedback, a changed story,
and the v1 flow still passing. The scope a test writes has no long dash and no technical words
in its first part.
