"""The proof run of the check skill: chopchop_check.py <feature> --proof.

Steps, each one command. The script keeps the state in work/proof/state.json and prints the
one next move.

  --proof                 start (or say where it stands). Writes the spec match pack.
  --proof --match FILE    read the spec-checker's results. Missing or partly built items go
                          back to the build one time: a fix brief per repo.
  --proof --built         the builder is back: run the repo's checks, make one commit per repo,
                          then write the second spec match pack.
  (last --match)          leftovers go to "not proved". Tests run, rules are counted, and
                          proof-data.json and proof.md are written.

proof.spec_match false in chopchop.yaml: no spec match, only the tests and rules numbers.
"""

import json
from pathlib import Path

from chopchoplib import config as configlib
from chopchoplib import events, gitops, layout, plain, proof, review
from chopchoplib import tasks as tasklib


class ProofError(Exception):
    pass


AGENT = "chopchop:spec-checker"
BUILDER = "chopchop:builder"
CHECK_ORDER = ("build", "lint", "test")


# --------------------------------------------------------------------------- reading


def _json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data


def read_spec(fl):
    spec = _json(fl.spec_json)
    return spec if isinstance(spec, dict) else None


def task_list(fl):
    out = []
    for t in tasklib.load_tasks(fl.tasks_dir):
        out.append({"id": t.id, "title": t.get("title"), "repo": t.get("repo"), "status": t.get("status"),
                    "file": str(t.path)})
    return out


def repo_commands(ws, cfg, name):
    """{step: command} for a repo: repos.<name>.checks, else the repo notes' front matter (the profile)."""
    repo = cfg.repos().get(name)
    cmds = dict(repo.checks) if repo else {}
    if not cmds:
        notes = layout.workspace(ws).repo_notes(name)
        if notes.is_file():
            from chopchoplib.features import parse_front_matter
            meta, _ = parse_front_matter(notes.read_text(encoding="utf-8"))
            cmds = {k: meta.get(k) for k in CHECK_ORDER if meta.get(k)}
    order = [k for k in CHECK_ORDER if cmds.get(k)] + [k for k in cmds if k not in CHECK_ORDER and cmds.get(k)]
    return [(k, str(cmds[k])) for k in order]


def targets(ws, cfg, feature, spec):
    """{repo: {"path", "branch", "base", "here"}}: where each repo of the feature is built.

    The repo's worktree (.worktrees/<feature>/<repo>) when there is one. Else the repo itself,
    on the build or feature branch the auto run used. here: that branch is checked out, so a
    builder can work there."""
    fl = feature.layout
    auto = _json(fl.auto) or {}
    auto_repos = auto.get("repos") if isinstance(auto.get("repos"), dict) else {}
    wanted = set(auto_repos)
    for p in (spec or {}).get("packages") or []:
        if isinstance(p, dict) and p.get("repo"):
            wanted.add(p["repo"])
    for t in task_list(fl):
        if t["repo"]:
            wanted.add(t["repo"])
    repos = cfg.repos()
    w = layout.workspace(ws)
    base = cfg.base_branch() or auto.get("base_branch")
    out = {}
    for name, repo in repos.items():
        if wanted and name not in wanted:
            continue
        tree = w.worktree(feature, name)
        a = auto_repos.get(name) or {}
        if tree.is_dir():
            path = tree
            branch = proof.current_branch(tree)
        else:
            path = Path(a.get("path") or repo.path)
            branch = a.get("build_branch") or a.get("feature_branch") or proof.current_branch(path)
        here = bool(branch) and proof.current_branch(path) == branch
        out[name] = {"path": str(path), "branch": branch, "base": base, "here": here}
    return out


# --------------------------------------------------------------------------- the pack


def write_pack(ws, cfg, feature, st, spec, items, tg):
    """work/proof/match-<n>/: pack.md, items.json and one diff per repo."""
    fl = feature.layout
    folder = proof.run_dir(feature) / ("match-%d" % st["round"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "items.json").write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    results = folder / "results.json"
    lines = ["# Spec match · %s · round %d" % (feature.name, st["round"]), "",
             plain.summary_block([
                 ("What", "say for every spec item if the change built it: built, partly or missing."),
                 ("Items", "%d, in `%s`" % (len(items), folder / "items.json")),
                 ("When done", "write `%s`." % results)]),
             "## Read", "",
             "- The spec: `%s` (words) and `%s` (facts)." % (fl.spec, fl.spec_json),
             "- The tasks: `%s`." % fl.tasks_dir, ""]
    tasks = task_list(fl)
    if tasks:
        lines += ["| Task | Repo | Status | Title |", "| --- | --- | --- | --- |"]
        lines += ["| %s | %s | %s | %s |" % (t["id"], t["repo"] or "-", t["status"] or "-", t["title"] or "")
                  for t in tasks]
        lines.append("")
    lines += ["## The change, per repo", ""]
    for name, t in tg.items():
        lines.append("### %s" % name)
        lines.append("")
        lines.append("- Code: `%s`, branch `%s`, compared with `%s`." % (t["path"], t["branch"], t["base"]))
        try:
            stat, diff = proof.branch_diff(t["path"], t["base"] or "", t["branch"] or "HEAD")
        except ValueError as e:
            lines.append("- No diff: %s. Read the code at the path instead." % e)
        else:
            patch = folder / ("diff-%s.patch" % name)
            patch.write_text(diff, encoding="utf-8")
            lines.append("- Diff: `%s`" % patch)
            if stat.strip():
                lines += ["", "```", stat.rstrip(), "```"]
        lines.append("")
    lines += ["## How to judge", "",
              "- `built`: the item is in the change and does what the spec says. Give `where`.",
              "- `partly`: some of it is there. Give `where` and a `note` on what is not.",
              "- `missing`: it is not there. Give a `note`.",
              "- `where` is `repo/path` or `repo/path:line`, in the code as it is now.",
              "- A test is built when a test with that name (or the same idea) exists and checks what it `proves`.",
              "- A rule is built when the code does it and a test shows it.", "",
              "## Write", "", "```json",
              json.dumps({"items": [{"id": items[0]["id"] if items else "R-1", "result": "built",
                                     "where": "repo/path/File.java:42", "note": None}]}, indent=2),
              "```", ""]
    pack = folder / "pack.md"
    pack.write_text("\n".join(lines), encoding="utf-8")
    st.update(phase="match", pack=str(pack), results=str(results), items=str(folder / "items.json"))
    return pack


def write_fix(feature, st, items, results, tg):
    """One fix brief per repo for the items that are missing or partly built. Returns the left items:
    [(item, result, why)] that cannot go back to the build."""
    by_id = {i["id"]: i for i in items}
    per_repo, left = {}, []
    for r in results:
        if r["result"] == "built":
            continue
        item = by_id[r["id"]]
        repo = proof.fix_repo(item, r, tg)
        if repo is None:
            left.append((item, r, "chopchop cannot tell which repo it belongs to"))
        elif not tg[repo]["here"]:
            left.append((item, r, "the branch %s is not checked out in %s, so it was not built" % (
                tg[repo]["branch"], tg[repo]["path"])))
        else:
            per_repo.setdefault(repo, []).append((item, r))
    folder = proof.run_dir(feature) / "fix-1"
    fix = {}
    for repo, todo in per_repo.items():
        d = folder / repo
        d.mkdir(parents=True, exist_ok=True)
        report = d / "report.json"
        t = tg[repo]
        lines = ["# Build what the spec match found missing · %s" % repo, "",
                 plain.summary_block([
                     ("What", "build %s the spec match found missing or partly built, and nothing else."
                      % proof._plural(len(todo), "item")),
                     ("Where", "%s at `%s`, on branch `%s`" % (repo, t["path"], t["branch"])),
                     ("When done", "write the report at `%s`." % report)]),
                 "This is the one extra build round before the PR opens. Build the items below, tests first.", "",
                 "- Repo: %s at `%s`, on branch `%s`. It is checked out. Stay on it." % (repo, t["path"], t["branch"]),
                 "- The spec: `%s` and `%s`. Read the parts the items name." % (feature.layout.spec, feature.layout.spec_json),
                 "- The tasks: `%s`. The task of each package says the files and the code to copy." % feature.layout.tasks_dir]
        lines += ["- Check: %s" % "; ".join("`%s`" % c for _, c in repo_commands(st["ws"], st["cfg"], repo))
                  or "- Check: the repo's own test command."]
        lines += ["", "## Items", ""]
        for item, r in todo:
            lines.append("- **%s** (%s, %s): %s" % (item["id"], item["kind"], r["result"], item["text"]))
            if item.get("file"):
                lines.append("  - File: `%s`" % item["file"])
            if item.get("packages"):
                lines.append("  - Package: %s" % ", ".join(str(p) for p in item["packages"] if p))
            if r.get("where"):
                lines.append("  - Found so far: `%s`" % r["where"])
            if r.get("note"):
                lines.append("  - What is not there: %s" % r["note"])
        example = {"task": "proof", "ok": True, "blocked": None, "files": ["path/of/each/file/you/changed"],
                   "tests": ["the_test_names_you_wrote"], "notes": "1 to 3 lines: what you added and where.",
                   "commit": "<subject in this repo's commit style>"}
        lines += ["", "## Rules", "",
                  "- Stay inside the spec. When an item cannot be built as the spec says, set `blocked` to one line on why.",
                  "- Never commit, push or switch branches. The script runs the checks and commits.", "",
                  "## When you finish", "", "Write `%s`:" % report, "", "```json", json.dumps(example, indent=2), "```", ""]
        brief = d / "brief.md"
        brief.write_text("\n".join(lines), encoding="utf-8")
        fix[repo] = {"brief": str(brief), "report": str(report), "items": [i["id"] for i, _ in todo]}
    return fix, left


# --------------------------------------------------------------------------- state


def new_state():
    return {"round": 0, "phase": None, "fix_round": 0, "fix": {}, "early_left": [], "fixes": [], "rounds": {}}


def state_for_save(st):
    return {k: v for k, v in st.items() if k not in ("ws", "cfg")}


def running(feature, state, match=None):
    data = proof.load(feature) or {}
    data.update(state=state, spec_match=match if match is not None else data.get("spec_match"))
    data.setdefault("not_proved", [])
    proof.save(feature, data)


# --------------------------------------------------------------------------- steps


def start(ws, cfg, feature, args):
    """Start the proof, or show where it stands."""
    st = proof.load_state(feature)
    if st and st.get("phase") in ("match", "fix") and not args.again:
        return where(feature, st)
    st = new_state()
    spec = read_spec(feature.layout)
    if not cfg.proof()["spec_match"]:
        st["phase"] = "finish"
        return finish(ws, cfg, feature, st, args, None)
    if spec is None:
        st["early_left"].append("There is no spec.json, so nothing was matched against the spec.")
        return finish(ws, cfg, feature, st, args, {"items": []})
    items = proof.spec_items(spec)
    if not items:
        st["early_left"].append("spec.json lists no rules, files, tests, journeys or contracts to match.")
        return finish(ws, cfg, feature, st, args, {"items": []})
    st.update(ws=ws, cfg=cfg, round=1)
    tg = targets(ws, cfg, feature, spec)
    pack = write_pack(ws, cfg, feature, st, spec, items, tg)
    proof.save_state(feature, state_for_save(st))
    running(feature, "running", {"built": 0, "partly": 0, "missing": 0, "rounds": 0, "items": []})
    events.log(feature, "proof", "Proof started: %d spec items to match." % len(items))
    return {"step": "match", "pack": str(pack), "results": st["results"], "items": len(items),
            "lines": ["Proof:    spec match round 1, %d items" % len(items),
                      "Pack:     %s" % pack,
                      "Next:     start %s with the pack. It writes %s. Then: --proof %s --match %s"
                      % (AGENT, st["results"], feature.number, st["results"])]}


def where(feature, st):
    if st["phase"] == "match":
        lines = ["Proof:    waiting for the spec match, round %d" % st["round"], "Pack:     %s" % st["pack"],
                 "Next:     start %s with the pack. Then: --proof %s --match %s" % (AGENT, feature.number, st["results"])]
        return {"step": "match", "pack": st["pack"], "results": st["results"], "lines": lines}
    lines = ["Proof:    %d repo(s) went back to the build" % len(st["fix"])]
    for repo, f in st["fix"].items():
        lines.append("Brief:    %s (%s)" % (f["brief"], ", ".join(f["items"])))
    lines.append("Next:     start %s once per brief. When they are back: --proof %s --built" % (BUILDER, feature.number))
    return {"step": "fix", "fix": st["fix"], "lines": lines}


def match(ws, cfg, feature, args):
    st = proof.load_state(feature)
    if not st or st.get("phase") != "match":
        raise ProofError("No spec match is waiting. Start with --proof %s." % feature.number)
    st.update(ws=ws, cfg=cfg)
    items = _json(st["items"]) or []
    data = _json(args.match)
    if data is None:
        raise ProofError("Cannot read %s as JSON." % args.match)
    tg = targets(ws, cfg, feature, read_spec(feature.layout))
    results, problems = proof.check_match(items, data, list(tg))
    if problems:
        raise ProofError("The spec match results have problems. Fix them and run --match again:\n  "
                         + "\n  ".join(problems))
    st["rounds"][str(st["round"])] = results
    c = proof.match_counts(results)
    events.log(feature, "proof", "Spec match round %d: %d built, %d partly, %d missing." % (
        st["round"], c["built"], c["partly"], c["missing"]))
    open_items = c["partly"] + c["missing"]
    if open_items and st["fix_round"] == 0:
        st["fix_round"] = 1
        fix, left = write_fix(feature, st, items, results, tg)
        st["early_left"] += [proof.leftover_line(i, r).rstrip(".") + " (%s)." % why for i, r, why in left]
        if fix:
            st.update(phase="fix", fix=fix)
            proof.save_state(feature, state_for_save(st))
            running(feature, "back", dict(c, rounds=st["round"], items=results))
            events.log(feature, "proof", "%d item(s) went back to the build in %s." % (
                sum(len(f["items"]) for f in fix.values()), ", ".join(fix)))
            out = where(feature, st)
            out["lines"].insert(0, "Match:    %d built, %d partly, %d missing" % (c["built"], c["partly"], c["missing"]))
            return out
    return finish(ws, cfg, feature, st, args, {"items": items, "results": results})


def built(ws, cfg, feature, args):
    """The builder is back: checks, one commit per repo, then the second spec match."""
    st = proof.load_state(feature)
    if not st or st.get("phase") != "fix":
        raise ProofError("Nothing went back to the build. Start with --proof %s." % feature.number)
    st.update(ws=ws, cfg=cfg)
    spec = read_spec(feature.layout)
    tg = targets(ws, cfg, feature, spec)
    lines = []
    for repo, f in st["fix"].items():
        rec = {"repo": repo, "items": f["items"], "commit": None, "ok": False, "note": None}
        report = _json(f["report"]) or {}
        path = Path(tg[repo]["path"]) if repo in tg else None
        pending = own_pending(path, ws) if path else []
        if report.get("blocked"):
            rec["note"] = "the builder could not build it: %s" % report["blocked"]
        elif not pending:
            rec["note"] = "the builder changed nothing"
        else:
            failed = None
            for step, cmd in repo_commands(ws, cfg, repo):
                ok, output = proof.run_command(cmd, path)
                if not ok:
                    failed = (step, cmd, output)
                    break
            if failed:
                rec["note"] = "the %s check fails (`%s`), so nothing was committed. The change is left in %s" % (
                    failed[0], failed[1], path)
                tail = proof.run_dir(feature) / "fix-1" / repo / "failed.txt"
                tail.write_text(failed[2][-8000:], encoding="utf-8")
            else:
                subject = str(report.get("commit") or "").strip().splitlines()[0] if report.get("commit") else ""
                if not subject:
                    subject = ("fix: build what the spec match found missing" if proof.commit_style(path)
                               else "Build what the spec match found missing")
                else:  # the builder's words, in this repo's form (conventional or not), as the build loop does
                    kind = "test" if all("test" in x["path"].lower() for x in pending) else "fix"
                    subject = gitops.fit_subject(subject, gitops.commit_style(path), kind)
                proof.git(path, "add", "-A", "--", *[x["path"] for x in pending])
                code, out, err = proof.git(path, "commit", "-q", "-m", subject)
                if code != 0:
                    rec["note"] = "the commit failed: %s" % (err or out).strip()[-300:]
                else:
                    rec.update(ok=True, commit=proof.git(path, "rev-parse", "--short", "HEAD")[1].strip())
        if rec["ok"]:
            lines.append("Commit:   %s %s · %s" % (repo, rec["commit"], ", ".join(f["items"])))
            events.log(feature, "proof", "Spec match fix committed %s in %s." % (rec["commit"], repo), repo=repo)
        else:
            lines.append("Not built: %s: %s" % (repo, rec["note"]))
            events.log(feature, "proof", "Spec match fix in %s not committed: %s." % (repo, rec["note"]), repo=repo)
        st["fixes"].append(rec)
    st["round"] += 1
    items = _json(st["items"]) or []
    pack = write_pack(ws, cfg, feature, st, spec, items, tg)
    st["fix"] = {}
    proof.save_state(feature, state_for_save(st))
    running(feature, "running")
    lines += ["Pack:     %s" % pack,
              "Next:     start %s with the pack. Then: --proof %s --match %s" % (AGENT, feature.number, st["results"])]
    return {"step": "match", "pack": str(pack), "results": st["results"], "fixes": st["fixes"], "lines": lines}


def own_pending(path, ws):
    """Pending changes in a repo, leaving out the chopchop workspace when it lives inside it."""
    try:
        items = review.pending(path)
    except Exception:  # noqa: BLE001  not a git repo: nothing pending
        return []
    try:
        inside = Path(ws).resolve().relative_to(Path(path).resolve())
    except ValueError:
        return items
    prefix = str(inside).replace("\\", "/").rstrip("/") + "/"
    return [x for x in items if not (x["path"] + "/").startswith(prefix)]


def finish(ws, cfg, feature, st, args, matched):
    """Tests, rules and the last spec match: write proof-data.json and proof.md."""
    fl = feature.layout
    spec = read_spec(fl)
    tg = targets(ws, cfg, feature, spec)
    not_proved = list(st.get("early_left") or [])
    per_repo = {}
    for name, t in tg.items():
        rec = {"new": 0}
        try:
            _, diff = proof.branch_diff(t["path"], t["base"] or "", t["branch"] or "HEAD")
            rec["new"] = proof.new_tests(diff)
        except ValueError as e:
            not_proved.append("The diff of %s could not be read (%s), so its new tests were not counted." % (name, e))
        test_cmd = dict(repo_commands(ws, cfg, name)).get("test")
        if args.no_run:
            rec.update(total=None, passed=None, failed=None, ran=False)
        elif not test_cmd:
            rec.update(total=None, passed=None, failed=None, ran=False)
            not_proved.append("%s has no test command, so its tests were not run." % name)
        elif not Path(t["path"]).is_dir():
            rec.update(total=None, passed=None, failed=None, ran=False)
            not_proved.append("%s is not at %s, so its tests were not run." % (name, t["path"]))
        else:
            run = proof.run_tests(test_cmd, t["path"])
            rec.update({k: run[k] for k in ("total", "passed", "failed")}, ran=True, ok=run["ok"])
            if not run["ok"]:
                not_proved.append("The tests of %s fail (`%s`)." % (name, test_cmd))
        per_repo[name] = rec
    if args.no_run:
        not_proved.append("The test suites were not run for this proof.")
    reports = proof.review_reports(feature)
    rules = proof.rules_numbers(reports)
    for line in rules.get("broken_lines") or []:
        not_proved.append("Still broken after review: %s." % line.rstrip("."))
    if rules["broken"] and not rules.get("broken_lines"):
        not_proved.append("%s still broken after review." % proof._plural(rules["broken"], "rule check"))
    match_part = None
    if matched is not None:
        results = matched.get("results") or []
        by_id = {i["id"]: i for i in matched.get("items") or []}
        for r in results:
            if r["result"] != "built" and not any(x.startswith(r["id"] + " (") for x in not_proved):
                not_proved.append(proof.leftover_line(by_id.get(r["id"], {"id": r["id"], "kind": r["kind"]}), r))
        match_part = dict(proof.match_counts(results), rounds=st.get("round") or 0, items=results)
    for rec in st.get("fixes") or []:
        if not rec["ok"]:
            not_proved.append("The extra build round in %s did not land: %s." % (rec["repo"], rec["note"]))
    data = proof.load(feature) or {}
    data.update(state="done", tests=proof.tests_numbers(per_repo), tests_ran=not args.no_run,
                rules={k: rules[k] for k in ("checked", "broken", "fixed", "notes")},
                spec_match=match_part, not_proved=not_proved, fixes=st.get("fixes") or [])
    data["rules"]["note_lines"] = rules["note_lines"]
    data["rules"]["broken_lines"] = rules["broken_lines"]
    data = proof.save(feature, data)
    data["pr_section"] = proof.section(data)
    proof.save(feature, data)
    target = proof.human_path(feature)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(proof.render(feature.name, data, (matched or {}).get("items")), encoding="utf-8")
    st["phase"] = "done"
    proof.save_state(feature, state_for_save(st))
    t = data["tests"]
    events.log(feature, "proof", "Proof written: %s new tests, %s rule checks, %s not proved." % (
        t["new"], rules["checked"], len(not_proved)))
    lines = ["Proof:    %s" % target,
             "Tests:    %s" % proof._tests_line(t, not args.no_run),
             "Rules:    %s" % proof._rules_line(data["rules"]),
             "Match:    %s" % proof._match_line(match_part)]
    lines += ["Not proved: %s" % x for x in not_proved]
    lines.append("Next:     the proof is done. Open the PR: its text takes the Proof part from proof.pr_section().")
    return {"step": "done", "proof": str(target), "data": str(fl.proof_data), "not_proved": not_proved,
            "lines": lines}


def run(ws, feature, args):
    """One proof step. Returns {"step", "lines", ...}."""
    cfg = configlib.load(ws)
    if args.match:
        return match(ws, cfg, feature, args)
    if args.built:
        return built(ws, cfg, feature, args)
    return start(ws, cfg, feature, args)
