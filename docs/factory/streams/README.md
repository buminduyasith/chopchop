# Streams: rules for every build session

You are one of several sessions building `/chopchop:factory` in parallel. Each session has its
own git worktree and its own brief in this folder (`B-brief.md`, `C-brief.md`, ...).

Read, in this order: `docs/factory/PLAN.md` (what), `docs/factory/CONTRACTS.md` (how the parts
fit, who owns which file, the data shapes), then your brief.

Rules:

1. The owner is away. Never ask a question. Decide, and write the decision down in your notes file.
2. Edit only the files your stream owns (CONTRACTS section 4). In a shared file, touch only your
   functions. In a shared `SKILL.md`, touch only the steps about your part.
3. Move your own scripts to `chopchoplib.layout` and `chopchoplib.config.load()`. No hand-built
   paths, no raw config keys. v1 feature folders and the old config shape must keep working.
4. Another stream's code may not exist yet. Code against the shapes in CONTRACTS section 5.
   Import another stream's module inside `try/except ImportError` and do the safe thing without it.
5. Lesson candidates: when `cfg.lessons()` is not `off`, write the JSON file of CONTRACTS 5.5
   yourself with a small private helper. Do not wait for stream G.
6. New helper skills are hidden from the slash menu: `user-invocable: false` in the frontmatter.
   Every SKILL.md starts with `---\nname: <folder>\n`.
7. Python standard library only. Tests are `unittest`, no network, no real `gh`: fake it the way
   the existing tests of your skill do. Add tests for every new behaviour, on a v2 feature, and
   keep the v1 tests green.
8. Simple English in code comments, output, skills and agent files. Short sentences. No long dash.
9. Scripts keep the state and print the one next move. A SKILL.md is a short conductor. Agents
   read and write. The main chat never reads code and never writes documents.
10. Never push. Never touch `main`. Never merge. Commit on your own branch, in small commits.
11. You may start subagents for mechanical or parallel parts (model opus, effort medium).
12. Before your last commit run every skill's tests:
    `for s in skills/*/; do (cd $s && python3 -m unittest discover -s tests 2>&1 | tail -1); done`
    All must say OK.
13. At the end write `docs/factory/streams/<letter>.md`: what you built, the public functions and
    CLI commands other streams can call, the decisions you made, and what is not done. Then end
    your turn with a report under 200 words: done, test totals, open problems.
