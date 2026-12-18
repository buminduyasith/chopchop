#!/usr/bin/env python3
"""Spec: the full plan to build, test and finish a feature, from its design and the code.

Usage
  chopchop_spec.py --prepare [REF] [--json]          everything the run needs, and what is missing
  chopchop_spec.py --plan SIZE --repos a,b           how many helpers this job gets
  chopchop_spec.py --scaffold [REF]                  start spec.md and spec.json
  chopchop_spec.py --build [REF] [--json]            check, fill the generated sections, lint
  chopchop_spec.py --approve NAME [--note TEXT] [REF]   a person approves the spec, when the build is ready
  chopchop_spec.py --status [REF] [--json]           what is planned, built and proved, and who approved it
  chopchop_spec.py --sign M1 --by NAME [REF]         a person signs a manual check or a manual journey
  chopchop_spec.py --done --by NAME [REF]            a person sets the feature to done, when everything is proved
  chopchop_spec.py --open [REF]                      start the live dashboard and open it

REF is a feature (number, epic key or part of the name). With one feature it can be left out.

Files, in the feature folder (v2 place, then the older v1 place; layout.py knows both):
  spec.md (spec/spec.md)          for people: 21 sections in 4 parts (chopchop writes the words, the script fills 13 blocks)
  work/spec.json (spec/spec.json) the facts: rules, files, code, contracts, tests, journeys, packages
  work/proof.json   manual checks and journeys a person signed
  work/verify/      test results the code skill saves for each task

--build exits 0 when the spec is ready to cut tasks, 1 when something blocks it (it says what),
and 2 when an input file is broken. A build after an approval says so when spec.json or the
words of spec.md changed since: the spec then needs a new yes.

Needs the tasks skill next to it. Standard library only. Python 3.8+.
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE.parents[1] / "tasks"
if not (TASKS / "scripts" / "chopchoplib" / "specdata.py").is_file():
    sys.exit("Error: spec needs the tasks skill next to it (%s not found)." % TASKS)
sys.path.insert(0, str(TASKS / "scripts"))

from chopchoplib import board, cite, designdoc, events, features, guidelines, helpers, layout, plain, specdata, stage  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import rules as ruleslib  # noqa: E402
from chopchoplib import tasks as tasklib  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace  # noqa: E402
from chopchoplib.features import FeatureError, parse_front_matter, render_front_matter  # noqa: E402
from chopchoplib.requirements import feature_items, requirement_items, story_ids  # noqa: E402,F401

SPEC_TEMPLATE = HERE.parent / "templates" / "spec.md"
SKELETON = {"version": 1, "title": "", "rules": [], "out_of_scope": [], "repos": {}, "contracts": [],
            "packages": [], "journeys": [], "checks": [], "questions": [], "assumptions": []}


class UsageError(Exception):
    pass


class Inputs(Exception):
    """An input file is broken: exit 2."""


# --------------------------------------------------------------------------- places


class Paths:
    """The spec's files, from the feature's layout (v1 or v2). The names stay, so the JSON keys stay."""

    def __init__(self, feature):
        self.feature = feature
        fl = layout.feature(getattr(feature, "layout", None) or feature.path)
        self.layout = fl
        self.dir = fl.spec_dir
        self.md = fl.spec
        self.json = fl.spec_json
        self.work = fl.work
        self.proof = fl.signoffs
        self.verify = fl.verify_dir
        self.report = fl.work / "spec-build.json"
        self.design = fl.design
        self.flow = fl.flow
        self.arch = fl.architecture
        self.options = fl.options_json
        self.tasks = fl.tasks_dir

    def rel(self, path):
        """A path inside the feature folder, as the folder sees it: spec.md or spec/spec.md."""
        return Path(path).relative_to(self.layout.folder).as_posix()

    def as_dict(self):
        return {k: str(v) for k, v in vars(self).items() if isinstance(v, Path)}


def repo_dirs(cfg):
    """{name: absolute path} of the repos listed in chopchop.yaml. None listed: empty."""
    if not cfg.repos_listed():
        return {}
    return {name: r.path for name, r in cfg.repos().items()}


def load_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Inputs("%s (%s) is not valid JSON: %s" % (what, path, e))


def requirements(feature):
    if not feature.file.is_file():
        return [], []
    items = feature_items(feature)
    return items, story_ids(items)


def read_md(path):
    if not path.is_file():
        return None, None
    return parse_front_matter(path.read_text(encoding="utf-8"))


def write_md(path, meta, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_front_matter(meta) + body.lstrip("\n"), encoding="utf-8")


def load_verify(paths):
    out = {}
    if paths.verify.is_dir():
        for f in sorted(paths.verify.glob("T*.json")):
            if "." in f.stem:  # T02.code.json is the code check before the review, not a test run
                continue
            try:
                out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
    return out


def load_tasks(paths):
    return tasklib.load_tasks(paths.tasks) if paths.tasks.is_dir() else []


def profiles(ws, names):
    w = layout.workspace(ws)
    out = {}
    for name in names:
        p = w.repo_notes(name)
        out[name] = {"file": str(p), "exists": p.is_file()}
    return out


# --------------------------------------------------------------------------- prepare and scaffold


def prepare(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    items, stories = requirements(feature)
    dmeta, _ = read_md(paths.design)
    smeta, _ = read_md(paths.md)
    repos = repo_dirs(cfg)
    s = helpers.settings(cfg)
    # The old style files are in each repo's knowledge list now. "styles" keeps the old key.
    knowledge = {name: list(r.knowledge) for name, r in cfg.repos().items()} if cfg.repos_listed() else {}
    tasks_found = load_tasks(paths)
    size = stage.triage_size(feature) or (dmeta or {}).get("size")
    return {
        "feature": feature.as_dict(),
        "size": size, "short_form": stage.SHORT_FORM["spec"] if size == "small" else None,
        "workspace": str(ws),
        "requirements": {"file": str(feature.file) if feature.file.is_file() else None, "stories": stories,
                         "items": [{"id": r["id"], "kind": r["kind"], "text": r["text"][:300]} for r in items]},
        "design": {"exists": dmeta is not None, "status": (dmeta or {}).get("status"), "size": (dmeta or {}).get("size"),
                   "version": (dmeta or {}).get("version"), "approved": str((dmeta or {}).get("status") or "").startswith("approved"),
                   "files": {"design": paths.design.is_file(), "architecture": paths.arch.is_file(),
                             "flow": paths.flow.is_file(), "options": paths.options.is_file()}},
        "spec": {"exists": paths.json.is_file(), "status": (smeta or {}).get("status")},
        "tasks": {"count": len(tasks_found)},
        "repos": {k: str(v) for k, v in repos.items()},
        "profiles": profiles(ws, list(repos)),
        "styles": {k: (v or None) for k, v in knowledge.items()},
        "knowledge": knowledge,
        "guidelines": guidelines.info(ws, cfg),
        "team_rules": dict(zip(("file", "count"), ruleslib.writer_brief(ws, cfg, paths.work / "rules-for-writers.md"))),
        "reports": sorted(str(p) for p in (paths.work / "reports").glob("*")) if (paths.work / "reports").is_dir() else [],
        "helpers": dict(s, ask=not s["set"], calls={r: helpers.for_role(s, r) for r in helpers.ROLES}),
        "files": paths.as_dict(),
        "templates": {"spec": str(SPEC_TEMPLATE)},
    }


def print_prepare(d):
    print("Feature:  %s" % d["feature"]["folder"])
    des = d["design"]
    if not des["exists"]:
        print("Design:   none yet. Run the design skill first: the spec is built from an approved design.")
    else:
        print("Design:   %s%s" % (des["status"], "" if des["approved"] else ". Not approved yet: say so, and go on."))
        gone = [k for k, v in des["files"].items() if not v]
        if gone:
            print("Missing:  design %s" % ", ".join(gone))
    print("Stories:  %s" % (", ".join(d["requirements"]["stories"]) or "none"))
    if d["short_form"]:
        print("Size:     small. Write %s" % d["short_form"])
    print("Spec:     %s" % ("%s (%s)" % (d["files"]["json"], d["spec"]["status"]) if d["spec"]["exists"] else "not started"))
    no_profile = [k for k, v in d["profiles"].items() if not v["exists"]]
    if no_profile:
        print("Profiles: missing for %s. Make them with the code skill --profile <repo>, so tests have run commands."
              % ", ".join(no_profile))
    print("Rules:    %s" % guidelines.describe(d["guidelines"]))
    tr = d["team_rules"]
    print("Team:     %s (%d team rule(s) and the policy documents). Give it to every writer and reviewer: the spec "
          "never breaks a must rule." % (tr["file"], tr["count"]))
    h = d["helpers"]
    print("Helpers:  %s" % ("not set yet: ask the 3 helper questions once" if h["ask"] else
                            "max %d, model %s, effort %s" % (h["max"], h["model"], h["effort"])))
    if d["tasks"]["count"]:
        print("Tasks:    %d already cut. A changed spec does not rewrite them." % d["tasks"]["count"])


def scaffold(ws, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    paths.dir.mkdir(parents=True, exist_ok=True)
    paths.md.parent.mkdir(parents=True, exist_ok=True)
    paths.json.parent.mkdir(parents=True, exist_ok=True)
    dmeta, _ = read_md(paths.design)
    title = (dmeta or {}).get("title") or feature.meta.get("title") or feature.name
    made = []
    if not paths.md.is_file():
        body = SPEC_TEMPLATE.read_text(encoding="utf-8").replace("{{title}}", title)
        meta = {"title": title, "status": "draft", "design_version": (dmeta or {}).get("version"),
                "design_status": (dmeta or {}).get("status"), "created": date.today().isoformat()}
        write_md(paths.md, meta, body)
        made.append(str(paths.md))
    if not paths.json.is_file():
        paths.json.write_text(json.dumps(dict(SKELETON, title=title), indent=2) + "\n", encoding="utf-8")
        made.append(str(paths.json))
    return {"spec": str(paths.md), "data": str(paths.json), "created": made}


# --------------------------------------------------------------------------- build


def context(ws, cfg, feature):
    paths = Paths(feature)
    items, stories = requirements(feature)
    spec = load_json(paths.json, paths.rel(paths.json))
    if spec is None:
        raise UsageError("No %s yet. Run --scaffold, then write it." % paths.rel(paths.json))
    return {"paths": paths, "items": items, "stories": stories, "known": {r["id"] for r in items},
            "spec": spec, "flow": load_json(paths.flow, paths.rel(paths.flow)),
            "opts": load_json(paths.options, "work/options.json"), "repos": repo_dirs(cfg),
            "tasks": load_tasks(paths), "verify": load_verify(paths), "proof": load_json(paths.proof, "work/proof.json") or {}}


def fill_blocks(body, spec, ctx, results, st, meta):
    task_of = st["task_of"]
    blocks = {
        "rules": specdata.render_rules(spec),
        "files": specdata.render_files(spec),
        "fit": specdata.render_fit(spec, results),
        "contracts": specdata.render_contracts(spec),
        "failures": specdata.render_failures(spec, ctx["flow"]),
        "packages": specdata.render_packages(spec, results, task_of),
        "unit": specdata.render_tests(spec, "unit"),
        "integration": specdata.render_tests(spec, "integration"),
        "journeys": specdata.render_journeys(spec, task_of),
        "checks": specdata.render_checks(spec),
        "done": specdata.render_done(st, meta),
        "decisions": specdata.render_decisions(spec, ctx["opts"]),
        "trace": specdata.render_trace(spec, st),
    }
    for name, content in blocks.items():
        body, _ = designdoc.fill(body, name, content)
    return body


def content_hash(spec, body):
    """One hash for what a person approves: the facts in spec.json and the words of spec.md.

    The generated blocks are left out (they repeat spec.json, and two of them move with the task
    statuses), and so is white space, so only a real change gives a new hash."""
    facts = json.dumps(spec, sort_keys=True, ensure_ascii=False)
    words = re.sub(r"\s+", " ", specdata.without_blocks(body or "")).strip()
    return hashlib.sha256((facts + "\n" + words).encode("utf-8")).hexdigest()[:16]


def approval(meta):
    """{"by", "on", "note", "changed"} for an approved spec, or None."""
    if not meta or not meta.get("approved_by"):
        return None
    return {"by": meta.get("approved_by"), "on": meta.get("approved_on"), "note": meta.get("approved_note"),
            "changed": bool(meta.get("changed_since_approval"))}


def build(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    ctx = context(ws, cfg, feature)
    paths, spec = ctx["paths"], ctx["spec"]
    meta, body = read_md(paths.md)
    if meta is None:
        raise UsageError("No %s yet. Run --scaffold first." % paths.rel(paths.md))
    before = content_hash(spec, body)
    errors, warnings = specdata.validate(spec, ctx["stories"], ctx["known"], set(ctx["repos"]) or None, ctx["flow"])
    dmeta, _ = read_md(paths.design)
    if dmeta is None:
        warnings.append("there is no design.md. The spec should come from an approved design.")
    elif not str(dmeta.get("status") or "").startswith("approved"):
        warnings.append("the design is %s, not approved yet. Tell the lead the spec may change." % (dmeta.get("status") or "a draft"))
    elif meta.get("design_version") and dmeta.get("version") and str(meta["design_version"]) != str(dmeta["version"]):
        warnings.append("the design changed (version %s, the spec was written from %s). Check what it changes."
                        % (dmeta["version"], meta["design_version"]))

    # citations: in spec.json (code to copy, reuse) and in spec.md
    found = specdata.cites(spec)
    raws = {c["raw"] for c in found}
    found += [c for c in cite.find(re.sub(r"(?s)<!--.*?-->", "", body)) if c["raw"] not in raws]
    results = cite.check_all(found, ctx["repos"])
    moved = 0
    if results:
        raw_json = paths.json.read_text(encoding="utf-8")
        new_json, n1 = cite.fix_text(raw_json, results)
        body, n2 = cite.fix_text(body, results)
        moved = n1 + n2
        if n1:
            paths.json.write_text(new_json, encoding="utf-8")
            spec = json.loads(new_json)
            for r in results:
                fixed = cite.fixed_raw(r)
                if fixed:
                    r["raw"] = fixed
    for r in results:
        if r["status"] == "gone":
            errors.append("citation %s: %s. Read the code again and fix it." % (r["raw"], r["note"]))
        elif r["status"] == "changed":
            warnings.append("citation %s: %s. Re-read it and fix the code to copy or the sketch." % (r["raw"], r["note"]))
        elif r["status"] == "unknown" and r["note"]:
            warnings.append("citation %s: %s" % (r["raw"], r["note"]))
    errors += specdata.reuse_problems(spec, results)
    e2, w2 = specdata.file_problems(spec, ctx["repos"])
    errors += e2
    warnings += w2
    warnings += plain.made_up_release_names(body, ctx["repos"])
    for pkg in spec.get("packages") or []:
        files = [f.get("path") for f in pkg.get("files") or [] if isinstance(f, dict) and f.get("path")]
        repo = pkg.get("repo")
        if not files or not repo or repo not in ctx["repos"]:
            continue
        sketches = "\n".join(str(s.get("code") or "") for s in pkg.get("sketch") or [] if isinstance(s, dict))
        for where, text in (("spec.md", body), ("the sketch of %s" % pkg.get("id"), sketches)):
            for rid, name, n in ruleslib.never_problems(ws, repo, files, text, ctx["repos"][repo]):
                errors.append("%s line %d uses `%s`, which team rule %s says never to use in %s. Follow the rule, "
                              "or ask the team to change it." % (where, n, name, rid, ", ".join(files[:3])))
    too_long, still_long = stage.size_hold(feature, "spec", body)
    errors += [too_long] if too_long else []
    warnings += [still_long] if still_long else []

    st = specdata.status(spec, ctx["tasks"], ctx["verify"], ctx["proof"])
    body = fill_blocks(body, spec, ctx, results, st, meta)
    le, lw = specdata.lint(body)
    errors += le
    warnings += lw

    if meta.get("status") != "done":
        meta["status"] = "building" if ctx["tasks"] and not errors else ("ready" if not errors else "draft")
    meta["updated"] = date.today().isoformat()
    meta["design_version"] = meta.get("design_version") or (dmeta or {}).get("version")
    if meta.get("approved_by"):
        if before != meta.get("approved_hash"):
            meta["changed_since_approval"] = True
            warnings.append("the spec changed after %s approved it on %s. A person approves it again: --approve \"Name\"."
                            % (meta["approved_by"], meta.get("approved_on")))
        else:
            meta["changed_since_approval"] = False
            if moved:  # the script moved a citation to its new lines: the same spec, so the same yes
                meta["approved_hash"] = content_hash(spec, body)
    write_md(paths.md, meta, body)
    report = {"feature": feature.name, "ready": not errors, "status": meta["status"], "errors": errors,
              "warnings": warnings, "counts": specdata.counts(spec), "cites": cite.summary(results),
              "moved_fixed": moved, "proof": {"proved": st["proved"], "total": st["total"]},
              "spec": str(paths.md), "data": str(paths.json), "approval": approval(meta)}
    paths.work.mkdir(parents=True, exist_ok=True)
    paths.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def print_report(r):
    c = r["counts"]
    print("Spec:     %s" % r["spec"])
    print("Size:     %d rules, %d packages in %d repos, %d files, %d tests, %d journeys, %d manual checks"
          % (c["rules"], c["packages"], c["repos"], c["files"], c["tests"], c["journeys"], c["checks"]))
    cs = r["cites"]
    print("Cites:    %d checked: %s" % (sum(cs.values()), ", ".join("%d %s" % (v, k) for k, v in cs.items() if v) or "none"))
    if r["moved_fixed"]:
        print("Fixed:    %d citations that moved" % r["moved_fixed"])
    print("Proof:    %d of %d proved" % (r["proof"]["proved"], r["proof"]["total"]))
    print("Approved: %s" % approval_text(r.get("approval")))
    for e in r["errors"]:
        print("Error:    %s" % e)
    for w in r["warnings"]:
        print("Warning:  %s" % w)
    ok = r.get("approval") and not r["approval"]["changed"]
    print("Result:   %s" % ("ready (the structure checks pass). Next: the cold read (step 7), then %sthe tasks skill"
                            % ("" if ok else "a person approves it (--approve \"Name\"), then ")
                            if r["ready"] else
                            "%d thing(s) block it. Fix them and build again." % len(r["errors"])))


def approval_text(a):
    if not a:
        return "not yet. A person says yes with --approve \"Name\"."
    text = "by %s on %s" % (a["by"], a["on"])
    if a.get("note"):
        text += " (%s)" % a["note"]
    return text + (". It changed since: approve it again." if a["changed"] else "")


# --------------------------------------------------------------------------- status, sign, done


def status(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    ctx = context(ws, cfg, feature)
    meta, body = read_md(ctx["paths"].md)
    st = specdata.status(ctx["spec"], ctx["tasks"], ctx["verify"], ctx["proof"])
    if meta is not None:
        body, _ = designdoc.fill(body, "done", specdata.render_done(st, meta))
        body, _ = designdoc.fill(body, "trace", specdata.render_trace(ctx["spec"], st))
        write_md(ctx["paths"].md, meta, body)
    st.pop("task_of", None)
    return dict(st, feature=feature.name, status=(meta or {}).get("status"), approval=approval(meta))


def print_status(st):
    print("Feature:  %s · spec %s" % (st["feature"], st["status"] or "not started"))
    print("Approved: %s" % approval_text(st.get("approval")))
    print("Tasks:    %d of %d done" % (st["tasks"]["done"], st["tasks"]["total"]))
    print("Proof:    %d of %d proved" % (st["proved"], st["total"]))
    for i in st["items"]:
        if i["state"] != "proved":
            print("  %-8s %-34s %-8s %s" % (i["kind"], str(i["id"])[:34], specdata.STATE_TEXT[i["state"]], i["how"]))
    if st["open_questions"]:
        print("Open:     %d question(s)" % st["open_questions"])
    print("Done:     %s" % ("set" if st["status"] == "done" else
                            "ready for a person to set (--done --by NAME)" if st["ready_for_done"] else "not yet"))


def sign(ws, cfg, ref, item, by):
    if not by:
        raise UsageError("Say who signs: --by NAME.")
    feature = features.resolve(ws, ref)
    ctx = context(ws, cfg, feature)
    spec = ctx["spec"]
    manual = {m["id"] for m in specdata._items(spec, "checks")} | \
             {j["id"] for j in specdata._items(spec, "journeys") if isinstance(j.get("manual"), dict)}
    if item not in manual:
        raise UsageError("%s is not a manual check or a manual journey. Signable: %s" % (item, ", ".join(sorted(manual)) or "none"))
    proof = ctx["proof"] if isinstance(ctx["proof"], dict) else {}
    proof.setdefault("signed", {})[item] = {"by": by, "on": date.today().isoformat()}
    ctx["paths"].work.mkdir(parents=True, exist_ok=True)
    ctx["paths"].proof.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    events.log(feature, "spec", "%s signed by %s." % (item, by), by=by)
    return status(ws, cfg, ref)


def approve(ws, cfg, ref, name, notes):
    """A person's yes for the spec. Only when a fresh build is ready, so the yes is for what was checked."""
    name = (name or "").strip()
    if not name:
        raise UsageError("--approve needs the name of the person who said yes.")
    report = build(ws, cfg, ref)
    if not report["ready"]:
        raise UsageError("The spec is not ready, so it cannot be approved yet:\n  - " + "\n  - ".join(report["errors"]))
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    meta, body = read_md(paths.md)
    spec = load_json(paths.json, paths.rel(paths.json))
    note = " ".join(n.strip() for n in notes or [] if n and n.strip()) or None
    meta.update(approved_by=name, approved_on=date.today().isoformat(), approved_note=note,
                approved_hash=content_hash(spec, body), changed_since_approval=False)
    write_md(paths.md, meta, body)
    events.log(feature, "approve", "Spec approved by %s.%s" % (name, " Note: %s" % note if note else ""), by=name)
    return {"feature": feature.name, "spec": str(paths.md), "status": meta.get("status"), "approval": approval(meta)}


def done(ws, cfg, ref, by):
    if not by:
        raise UsageError("Say who sets it: --by NAME. Only a person sets a feature to done.")
    feature = features.resolve(ws, ref)
    ctx = context(ws, cfg, feature)
    st = specdata.status(ctx["spec"], ctx["tasks"], ctx["verify"], ctx["proof"])
    if not st["ready_for_done"]:
        left = ["%s %s (%s)" % (i["kind"], i["id"], specdata.STATE_TEXT[i["state"]]) for i in st["items"] if i["state"] != "proved"]
        raise UsageError("Not everything is proved yet:\n  - " + "\n  - ".join(left or ["an open question blocks it"]))
    meta, body = read_md(ctx["paths"].md)
    meta.update(status="done", done_by=by, done_on=date.today().isoformat())
    write_md(ctx["paths"].md, meta, body)
    events.log(feature, "done", "Feature set to done by %s." % by, by=by)
    return status(ws, cfg, ref)


# --------------------------------------------------------------------------- main


def main(argv=None):
    p = argparse.ArgumentParser(prog="chopchop_spec.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("ref", nargs="?", default=None, help="the feature: number, epic key or part of the name")
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--plan", metavar="SIZE", help="small, medium or large")
    p.add_argument("--repos", nargs="+", help="repos the feature changes, with --plan: a,b or a b")
    p.add_argument("--scaffold", action="store_true")
    p.add_argument("--build", action="store_true")
    p.add_argument("--approve", metavar="NAME", help="the person who approves the spec")
    p.add_argument("--note", action="append", help="with --approve: a short note from that person")
    p.add_argument("--status", action="store_true")
    p.add_argument("--sign", metavar="ID", help="a manual check (M1) or manual journey (J2)")
    p.add_argument("--done", action="store_true")
    p.add_argument("--by", help="who signs, or who sets done")
    p.add_argument("--open", action="store_true")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        ws = find_workspace(args.workspace)
        cfg = configlib.load(ws)
        if args.prepare:
            out = prepare(ws, cfg, args.ref)
            if not args.json:
                print_prepare(out)
                return 0
        elif args.plan:
            try:
                names = helpers.known_repos(args.repos, repo_dirs(cfg))
                out = helpers.plan(args.plan, names, helpers.settings(cfg), choices=False)
            except ValueError as e:
                raise UsageError(str(e))
            out["calls"] = {r: helpers.for_role(helpers.settings(cfg), r) for r in helpers.ROLES}
            if not args.json:
                print(out["line"])
                return 0
        elif args.scaffold:
            out = scaffold(ws, args.ref)
            if not args.json:
                print("Spec:     %s" % out["spec"])
                print("Data:     %s" % out["data"])
                if not out["created"]:
                    print("Note:     both were already there, left as they are")
                return 0
        elif args.build:
            out = build(ws, cfg, args.ref)
            events.log(features.resolve(ws, args.ref), "spec", "Spec built: ready." if out["ready"] else
                       "Spec built: %d thing(s) block it." % len(out["errors"]))
            if args.json:
                print(json.dumps(out, indent=2))
            else:
                print_report(out)
            return 0 if out["ready"] else 1
        elif args.approve is not None:
            out = approve(ws, cfg, args.ref, args.approve, args.note)
            if not args.json:
                print("Spec:     %s" % out["spec"])
                print("Approved: %s" % approval_text(out["approval"]))
                print("Next:     the tasks skill cuts the spec into tasks")
                return 0
        elif args.status or args.sign or args.done:
            if args.sign:
                out = sign(ws, cfg, args.ref, args.sign, args.by)
            elif args.done:
                out = done(ws, cfg, args.ref, args.by)
            else:
                out = status(ws, cfg, args.ref)
            if not args.json:
                print_status(out)
                return 0
        elif args.open:
            paths = Paths(features.resolve(ws, args.ref))
            if not paths.md.is_file():
                raise UsageError("No %s yet. Run --scaffold, write it, then --build." % paths.rel(paths.md))
            print(board.open_dashboard(ws) or "Read:     %s (no dashboard skill next to this one)" % paths.md)
            return 0
        else:
            raise UsageError("Use --prepare, --scaffold, --build, --approve, --status, --sign, --done or --open. See --help.")
        print(json.dumps(out, indent=2, default=str))
        return 0
    except Inputs as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except (UsageError, ConfigError, FeatureError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
