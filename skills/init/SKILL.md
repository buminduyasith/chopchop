---
name: init
description: Set up chopchop for a team. Asks a few questions and writes _chopchop/chopchop.yaml (project, base branch, the code repos and the documents each repo's agents read), makes the folders chopchop keeps its work in, and can move an older workspace to the new layout with a backup. Use when the user runs init, says set up, configure or init chopchop, wants to change repos, documents or the base branch, when chopchop.yaml has a problem, or when another chopchop skill finds no chopchop.yaml. Safe to run again; it keeps a backup.
argument-hint: "(no arguments)"
user-invocable: false
---

# Init

Set chopchop up in a few questions, then write `_chopchop/chopchop.yaml`. Keep chat short: ask with
the question tool, not in long text. Never ask for tokens or passwords.

The script is `${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py`. Run it with `python3` from the
user's project folder.

## 1. Look

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py --detect --json
```

It finds the git repos here and next to this one, their branches, style files and guides,
and any `chopchop.yaml` that already exists. If one exists, say in one line that you will update
it (a backup is kept) and make its current values the recommended answers. `existing_shape` says
if it is the old or the new shape; an old one is turned into the new shape on write.

If `v1_to_move` is set, the workspace has folders in the old layout. After step 5, ask once:
**"Move the old feature folders to the new layout now? A backup is kept."** "Yes (Recommended)",
"Later". On yes:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py --move-to-v2 --workspace <_chopchop path>
```

Say where the backup is. Old folders keep working if the user says later.

## 2. First questions

Ask these three in one go with the question tool. Put the recommended option first, with
"(Recommended)" at the end of its label.

1. **Where should chopchop keep its files?** Use `workspace_options`. Recommend the shared
   folder next to all the repos when there is more than one repo, otherwise the one inside
   this repo.
2. **Which branch do you work from?** `suggested_base` first, then the other branches from
   `base_candidates`. Feature branches are cut from it, and only people merge back into it.
3. **Which repos does this team work in?** (multi-select) The current repo first, then the
   others found. The tool shows at most four options: if there are more, name the rest in
   the question text and say "pick Other to type more names".
Use `suggested_team` as the project name without asking. The user can change it later.

## 3. Code style, one question per repo

Ask in one go, up to four repos per call: **"Code style for <repo>?"**

- "Use `<file>`", for each style file found in that repo (up to two). Recommend it when found.
- "Write one from the code": recommend this when none was found.
- "None, follow the existing code".

The user can pick Other and type a path. It can be relative to the repo, relative to
`_chopchop/`, or absolute. These files go in the repo's `knowledge:` list: the documents agents
read before they write code. With nothing listed, agents read the repo's `docs/`, README,
CLAUDE.md and AGENTS.md.

**For "Write one from the code"**, do this for each such repo:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py --style-skeleton <repo> --repo-path <path> --workspace <_chopchop path>
```

Then fill in every section of the file it names (`_chopchop/notes/<repo>-style.md`). Read the
repo's guides, its formatter and linter configs, and four or five real files from different
layers, plus two tests. Write short rules that you actually saw, each with a file to look at. Do
not invent rules. Mark anything unsure with "(check)". Use the `style:` path it prints as that
repo's style. Say where the file is in one line; do not ask the user to read it. A style file never says the opposite
of a rule in `_chopchop/rules/`: the team rule wins.

## 4. Helpers

Ask these three in one go. If `existing_config.agents` has values, make them the recommended
answers.

1. **How many helpers can chopchop run at the same time?** 3 (Recommended), 5, 1, "0, no helpers".
2. **Which model should helpers use?** "Same as this chat (<name the model you run on>)
   (Recommended)", Sonnet, Opus, Haiku. Say that explorers mostly read code, so a smaller
   model costs less and works well for them.
3. **How hard should helpers think?** "Default (Recommended)", medium, high, xhigh.

"Same as this chat" and "Default" are `inherit`. Helpers are the subagents chopchop starts to read
repos and review designs. The number is a ceiling: a small job uses fewer.

## 5. Write

Put the answers in a temp file:

```json
{"workspace": "/work/_chopchop", "project": "payments", "base_branch": "dev",
 "repos": [{"name": "payments-api", "path": "/work/payments-api", "knowledge": ["docs/code-style.md"]},
           {"name": "payments-web", "path": "/work/payments-web", "knowledge": []}],
 "agents": {"max": 3, "model": "inherit", "effort": "inherit"}}
```

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py --write <answers.json>
```

If it fails, fix the answer it names (often a style path) and run it again.

It writes `chopchop.yaml` in the new shape (`project`, `repos`, and any settings the old file
had), keeps the old file as `chopchop.yaml.bak`, and prints `Dropped:` for old settings that
are not read any more. It makes `features/`, `rules/`, `notes/` and `lessons/inbox/`, and a
starter `rules/all.yaml` with no rules when there is none. It never overwrites one. The team's
review rules go there (docs/factory/PLAN.md section 7). Do not fill it in yourself: the rules
are the team's choice.

When the user says chopchop.yaml is broken, or another skill printed config problems:

```
python3 ${CLAUDE_SKILL_DIR}/scripts/chopchop_init.py --check
```

It lists every problem with its line and how to fix it.

## 6. Learn the repos (one more question)

Ask: **"Learn the repos now? chopchop maps the system and each repo's build, test and PR steps."**

- "Yes, now (Recommended)"
- "Later: design and code do it when they first need it"

On yes, first build the system map: follow the learn skill (`${CLAUDE_SKILL_DIR}/../learn/SKILL.md`).
Then, for each repo, run:

```
python3 ${CLAUDE_SKILL_DIR}/../code/scripts/chopchop_code.py --profile <repo>
```

Check and fill in each profile the way `/chopchop:code` step 2 says: the commands, the rules,
and how PRs are opened. Say the commands of each repo in one line. Ask only about a repo where
no test command was found, once. Never ask "profile ok?" about a profile that has its
commands: it is used as it is, and the user can edit the file or `checks:` in chopchop.yaml.

## 7. Reply

Keep it short:

1. Where `chopchop.yaml` is, and the backup if there was one.
2. A table: repo, path, documents (`knowledge`).
3. The base branch.
4. For style files you wrote: ask the team to read them once. Suggest moving a good one into
   its repo later and listing it under the repo's `knowledge:`.
5. The rules file (`Rules:` in the output): when it is new, say in one line that the team's
   review rules for every repo go in `rules/all.yaml`, and for one repo in `rules/<repo>.yaml`.
6. Next step: `/chopchop:factory PAY-120` with a tracker key, or `/chopchop:factory <your idea
   in a sentence>`. It takes the feature from there and opens the live dashboard.

## Rules

- Never ask for, show or store tokens or passwords.
- Do not change code repos. Style files you write go in `_chopchop/notes/`. The only change in
  a repo is the `_chopchop/` line in `.git/info/exclude` (local to this machine, never
  committed, so the tree stays clean) when the folder sits inside that repo. Mention it. If
  `.gitignore` already has the line, nothing is added.
- Running init again changes only what the user answers. It keeps the other settings and saves
  `chopchop.yaml.bak`. Moving to the new layout keeps a full backup in `_chopchop/.backup/`.
