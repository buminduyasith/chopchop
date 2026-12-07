#!/usr/bin/env python3
"""Design: options.md and design.md for one feature, ready for a lead to approve.

Usage
  chopchop_design.py --prepare [REF] [--json]        everything the run needs, and what is missing
  chopchop_design.py --plan SIZE --repos a,b [--no-choices]   how many helpers this job gets
  chopchop_design.py --helpers --max 3 --model inherit --effort inherit   save helper settings
  chopchop_design.py --scaffold [REF] [--size medium] [--title "..."]     start design.md
  chopchop_design.py --options [REF]                 check work/options.json and write options.md
  chopchop_design.py --failures [REF] [--json]       the failure questions each arrow must answer
  chopchop_design.py --build [REF] [--json]          check, draw, lint, and print the review message
  chopchop_design.py --pick 2=B [REF] [--by you|lead|chopchop]   change one choice, then build
  chopchop_design.py --approve NAME --result approved|conditions|changes [--note TEXT ...] [REF]
  chopchop_design.py --status [REF]                  where the design stands
  chopchop_design.py --open [REF]                    start the live dashboard and open it

REF is a feature (number, epic key or part of the name). With one feature it can be left out.

Files, in the feature folder (v2 place first, then the older v1 place; layout.py knows both):
  design.md (design/design.md)       for leads: 12 fixed sections (chopchop writes it, the script fills 4 blocks)
  work/design/options.md (design/)   the choices (the script writes it from work/options.json)
  work/design/architecture.json      the high-level design (written with the diagram skill)
  work/design/flow.json              the main flow, with failure answers (written with the diagram skill)
  work/options.json                  the choices as data (the architect helper writes it)
  work/answers.json                  the questions asked and the answers
  scope.md (requirements/brief.md)   what to build, approved by a person (from triage, when there is one)
  work/triage.md (requirements/grooming.md)   the questions already asked, and their answers

Everything is Markdown. The dashboard skill shows it: --open starts it.

--build exits 0 when the design is ready for review, 1 when something blocks the approval
request (it says what), and 2 when an input file is broken.

Needs the tasks skill next to it. Standard library only. Python 3.8+.
"""

import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE.parents[1] / "tasks"
if not (TASKS / "scripts" / "chopchoplib" / "designdoc.py").is_file():
    sys.exit("Error: design needs the tasks skill next to it (%s not found)." % TASKS)
sys.path.insert(0, str(TASKS / "scripts"))

from chopchoplib import board, cite, designdoc, diagrams, events, features, helpers, layout, options, plain, stage, systemmap  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import rules as ruleslib  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace  # noqa: E402
from chopchoplib.features import FeatureError, parse_front_matter, render_front_matter  # noqa: E402
from chopchoplib.requirements import feature_items, requirement_items, story_ids  # noqa: E402,F401

DESIGN_TEMPLATE = HERE.parent / "templates" / "design.md"
TEAM_DECISIONS = "team-decisions.md"
RESULTS = {"approved": "approved", "conditions": "approved-with-conditions", "changes": "changes-needed"}


class UsageError(Exception):
    pass


class Inputs(Exception):
    """An input file is broken: exit 2."""


# --------------------------------------------------------------------------- places


class Paths:
    """The design's files, from the feature's layout (v1 or v2). The names stay, so the JSON keys stay."""

    def __init__(self, feature):
        self.feature = feature
        fl = layout.feature(getattr(feature, "layout", None) or feature.path)
        self.layout = fl
        self.design_dir = fl.design_dir
        self.work = fl.work
        self.design = fl.design
        self.options_md = fl.options
        self.arch = fl.architecture
        self.flow = fl.flow
        self.options = fl.options_json
        self.answers = fl.work / "answers.json"
        self.reports = fl.work / "reports"
        self.build = fl.work / "build.json"
        self.approved = fl.work / "approved"
        self.brief = fl.scope
        self.grooming = fl.triage_notes

    def rel(self, path):
        """A path inside the feature folder, as the folder sees it: design.md or design/design.md."""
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


def read_design(paths):
    if not paths.design.is_file():
        return None, None
    text = paths.design.read_text(encoding="utf-8")
    meta, body = parse_front_matter(text)
    return meta, body


def write_design(paths, meta, body):
    paths.design.parent.mkdir(parents=True, exist_ok=True)
    paths.design.write_text(render_front_matter(meta) + body.lstrip("\n"), encoding="utf-8")


# --------------------------------------------------------------------------- prepare


def prepare(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    items, stories = requirements(feature)
    s = helpers.settings(cfg)
    smap = systemmap.load(ws)
    repos = repo_dirs(cfg)
    stale = []
    for name, path in repos.items():
        fact = systemmap.repo_facts(name, path, (smap or {}).get("repos", {}).get(name))
        if fact["mode"] != "fresh":
            stale.append({"repo": name, "mode": fact["mode"], "changed": fact.get("changed_count", 0)})
    meta, _ = read_design(paths)
    opts = load_json(paths.options, "work/options.json")
    team = layout.workspace(ws).team_decisions
    bmeta = features.read_front_matter(paths.brief)
    size = stage.triage_size(feature)
    return {
        "feature": feature.as_dict(),
        "triage_size": size, "short_form": stage.SHORT_FORM["design"] if size == "small" else None,
        "workspace": str(ws),
        "requirements": {"file": str(feature.file) if feature.file.is_file() else None, "stories": stories,
                         "items": [{"id": r["id"], "kind": r["kind"], "text": r["text"][:300]} for r in items]},
        "brief": {"file": str(paths.brief), "exists": paths.brief.is_file(), "status": bmeta.get("status"),
                  "approved_by": bmeta.get("approved_by"),
                  "changed_since_approval": bool(bmeta.get("changed_since_approval"))},
        "grooming": {"file": str(paths.grooming), "exists": paths.grooming.is_file()},
        "repos": {k: str(v) for k, v in repos.items()},
        "helpers": dict(s, ask=not s["set"],
                        calls={r: helpers.for_role(s, r) for r in helpers.ROLES}),
        "system_map": {"exists": smap is not None, "updated": (smap or {}).get("updated"),
                       "stale": stale, "file": str(systemmap.path_of(ws)),
                       "md": str(systemmap.path_of(ws).with_name(systemmap.MD_FILE))},
        "team_decisions": {"file": str(team), "exists": team.is_file(),
                           "text": team.read_text(encoding="utf-8")[:6000] if team.is_file() else ""},
        "design": {"exists": meta is not None, "status": (meta or {}).get("status"), "size": (meta or {}).get("size"),
                   "version": (meta or {}).get("version"), "changed_since_approval": (meta or {}).get("changed_since_approval")},
        "options": {"exists": opts is not None, "unpicked": options.unpicked(opts) if opts else []},
        "diagrams": {"architecture": paths.arch.is_file(), "flow": paths.flow.is_file()},
        "answers": {"exists": paths.answers.is_file()},
        "files": paths.as_dict(),
        "templates": {"design": str(DESIGN_TEMPLATE)},
        "team_rules": dict(zip(("file", "count"), ruleslib.writer_brief(ws, cfg, feature.layout.work / "rules-for-writers.md"))),
    }


def print_prepare(d):
    f = d["feature"]
    print("Feature:  %s" % f["folder"])
    tr = d.get("team_rules") or {}
    if tr.get("file"):
        print("Team:     %s (%d team rule(s) and the policy documents). Give it to every helper: no decision "
              "breaks a must rule." % (tr["file"], tr.get("count") or 0))
    req = d["requirements"]
    b = d["brief"]
    if req["stories"]:
        print("Stories:  %s" % ", ".join(req["stories"]))
    elif b["exists"]:  # an idea that went through triage: the scope says what to build
        print("Stories:  none: an idea. The scope is the requirement. Do not write or ingest stories, and do "
              "not edit requirement.md.")
    else:
        print("Stories:  none. Write the rules you understood as stories (R1, R2) and ingest them first.")
    if b["exists"]:
        state = "approved by %s" % b["approved_by"] if b["approved_by"] else (b["status"] or "draft") + ", not approved yet"
        if b["approved_by"] and b["changed_since_approval"]:
            state += ", changed since"
        print("Brief:    %s (%s). Read it first: it wins on what to build." % (b["file"], state))
    if d["grooming"]["exists"]:
        print("Grooming: %s. Its answers are decisions already made: do not ask them again." % d["grooming"]["file"])
    h = d["helpers"]
    print("Helpers:  %s" % ("not set yet: ask the 3 helper questions once" if h["ask"] else
                            "max %d, model %s, effort %s" % (h["max"], h["model"], h["effort"])))
    for p in h["problems"]:
        print("Warning:  %s" % p)
    sm = d["system_map"]
    if not sm["exists"]:
        print("Map:      no system map yet: build it first (learn)")
    elif sm["stale"]:
        print("Map:      refresh %s" % ", ".join("%s (%s)" % (s["repo"], s["mode"]) for s in sm["stale"]))
    else:
        print("Map:      fresh")
    des = d["design"]
    print("Design:   %s" % ("%s, size %s, version %s" % (des["status"], des["size"], des["version"]) if des["exists"]
                            else "not started"))
    if d["options"]["exists"] and d["options"]["unpicked"]:
        print("Choices:  not picked yet: %s" % ", ".join(str(n) for n in d["options"]["unpicked"]))
    if d["short_form"]:
        print("Size:     small (from triage). Write %s Scaffold with --size small." % d["short_form"])
    elif d["triage_size"]:
        print("Size:     %s (from triage). Scaffold with --size %s." % (d["triage_size"], d["triage_size"]))
    print("Team:     %s" % (d["team_decisions"]["file"] if d["team_decisions"]["exists"] else "no team-decisions.md yet"))


# --------------------------------------------------------------------------- scaffold


def scaffold(ws, ref, size, title):
    size = size or stage.triage_size(features.resolve(ws, ref)) or "medium"
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    if size not in helpers.SIZES:
        raise UsageError("--size must be one of %s" % ", ".join(helpers.SIZES))
    paths.design_dir.mkdir(parents=True, exist_ok=True)
    paths.reports.mkdir(parents=True, exist_ok=True)
    if paths.design.exists():
        return {"design": str(paths.design), "created": False}
    meta, body = parse_front_matter(DESIGN_TEMPLATE.read_text(encoding="utf-8"))
    title = title or feature.meta.get("title") or feature.slug.replace("-", " ")
    meta = {"title": title, "status": "draft", "size": size, "version": 1,
            "created": date.today().isoformat(), "approved_by": None, "approved_on": None, "conditions": []}
    write_design(paths, meta, body.replace("{{title}}", title))
    return {"design": str(paths.design), "created": True}


# --------------------------------------------------------------------------- build


def write_options(ws, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    opts = load_json(paths.options, "work/options.json")
    if opts is None:
        raise UsageError("No work/options.json yet.")
    e, w = options.validate(opts)
    if e:
        raise Inputs("work/options.json has problems:\n  - " + "\n  - ".join(e))
    paths.options_md.parent.mkdir(parents=True, exist_ok=True)
    paths.options_md.write_text(options.render(opts, feature.name), encoding="utf-8")
    return {"options": str(paths.options_md), "warnings": w, "unpicked": options.unpicked(opts)}


def approvers(arch, smap, lead, repos=None):
    """Who must say yes: the owners of each repo the feature changes, and the owners named for the lead.

    Owners come from the system map, or straight from the repo's CODEOWNERS when the map has none."""
    out = []
    for repo in diagrams.repos_touched(arch or {}):
        owners = systemmap.owners_of(smap, repo)
        if not owners and repos and repo in repos:
            owners = systemmap.owners(repos[repo])["repo"]
        out.append({"who": ", ".join(owners) if owners else "%s owners (no CODEOWNERS found)" % repo,
                    "why": "%s changes" % repo})
    for item in lead or []:
        owner = item.get("owner")
        if owner and not any(a["who"] == owner for a in out):
            out.append({"who": owner, "why": "a question for the lead"})
    return out


def review_message(feature, meta, body, opts, who, lead, assumed, paths=None):
    """The short message the developer sends the lead with the design: a few plain lines."""
    sec1 = designdoc.section_text(body, 1)
    lines = ["Design for review: %s%s" % (meta.get("title") or "", " (%s)" % feature.epic if feature.epic else "")]
    if designdoc.ask_line(sec1):
        lines.append("The ask: %s" % designdoc.ask_line(sec1))
    if designdoc.size_line(sec1):
        lines.append("Size: %s" % designdoc.size_line(sec1))
    picks = []
    for c in options.ordered(opts or {}):
        o = options.option(c, c.get("picked") or c.get("recommended")) or {}
        picks.append(o.get("title") or str(c.get("picked") or c.get("recommended")))
    if picks:
        lines.append("Key choices: %s." % "; ".join(picks))
    for item in lead or []:
        lines.append("For %s: %s" % (item.get("owner") or "the lead", item["text"]))
    if assumed:
        lines.append("Picked by chopchop, please confirm: %d choice%s." % (len(assumed), "" if len(assumed) == 1 else "s"))
    if who:
        lines.append("Who must approve: %s" % "; ".join(a["who"] for a in who))
    paths = paths or Paths(feature)
    lines += ["Read: %s in %s (about 10 minutes). The choices are in %s." % (
                  paths.rel(paths.design), feature.name, paths.rel(paths.options_md)),
              "Please reply: approved, approved with conditions, or changes needed."]
    return "\n".join(lines)


def lead_and_assumptions(opts, answers):
    lead = options.lead_items(opts) if opts else []
    assumed = options.assumptions(opts) if opts else []
    for rnd in (answers or {}).get("rounds") or []:
        for q in rnd.get("questions") or []:
            if q.get("assumed"):
                assumed.append("%s %s" % (q.get("q", "").strip(), q.get("a", "").strip()))
    return lead, assumed


def approval_block(meta, who, lead, assumed):
    st = meta.get("status") or "draft"
    lines = ["**Status:** %s" % designdoc.STATUS_TEXT.get(st, st)]
    if meta.get("changed_since_approval"):
        lines[0] += " Changed since the last approval: approve it again."
    lines += ["", "**Who must approve:**", ""]
    lines += ["- %s (%s)" % (a["who"], a["why"]) for a in who] or ["- Not known yet: the high-level design has no new or changed repo."]
    lines += ["", "**For the lead:**", ""]
    lines += ["- %s%s" % (i["text"], " Owner: %s." % i["owner"] if i.get("owner") else "") for i in lead] or ["- None."]
    lines += ["", "**Assumptions to confirm:**", ""]
    lines += ["- %s" % a for a in assumed] or ["- None. Every choice was picked by a person."]
    if st.startswith("approved"):
        lines += ["", "**Approved:** by %s on %s." % (meta.get("approved_by"), meta.get("approved_on"))]
        for c in meta.get("conditions") or []:
            lines.append("- Condition: %s" % c)
    elif st == "changes-needed":
        lines += ["", "**Changes needed:**", ""] + ["- %s" % c for c in meta.get("conditions") or []]
    return "\n".join(lines)


ARCH_LEGEND = ("Green is new. Amber is changed. White is the same, shown for context. Dashed is outside the system. "
               "Each box with a name on top is one repo.")


def arch_block(arch):
    return "```mermaid\n%s\n```\n\n_%s_" % (diagrams.architecture_mermaid(arch), ARCH_LEGEND)


def flow_block(flow, arch):
    return "```mermaid\n%s\n```\n\n%s\n\nFailure answers for every message:\n\n%s" % (
        diagrams.flow_mermaid(flow, arch), "\n".join(diagrams.caption(flow)), diagrams.failure_table(flow))


def collect_cites(*texts):
    seen, out = set(), []
    for t in texts:
        t = re.sub(r"(?s)<!--.*?-->", "", t or "")  # instructions and examples in comments are not claims
        for c in cite.find(t):
            if c["raw"] not in seen:
                seen.add(c["raw"])
                out.append(c)
    return out


def build(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    meta, body = read_design(paths)
    if meta is None:
        raise UsageError("No design.md yet. Run --scaffold first.")
    items, stories = requirements(feature)
    known = {r["id"] for r in items}
    repos = repo_dirs(cfg)
    errors, warnings = [], []

    opts = load_json(paths.options, "work/options.json")
    if opts is not None:
        e, w = options.validate(opts)
        if e:
            raise Inputs("work/options.json has problems:\n  - " + "\n  - ".join(e))
        warnings += ["options: %s" % x for x in w]
        unpicked = options.unpicked(opts)
        if unpicked:
            errors.append("choice %s not picked yet. Ask, or pick with --pick." % ", ".join(str(n) for n in unpicked))
    arch_name, flow_name = paths.rel(paths.arch), paths.rel(paths.flow)
    arch = load_json(paths.arch, arch_name)
    flow = load_json(paths.flow, flow_name)
    if arch is not None:
        e, w = diagrams.validate_architecture(arch, set(repos))
        if e:
            raise Inputs("%s has problems:\n  - " % arch_name + "\n  - ".join(e))
        warnings += ["high-level design: %s" % x for x in w + diagrams.layout_problems(arch)[1]]
    else:
        errors.append("no %s yet: draw it with the diagram skill" % arch_name)
    if flow is not None:
        e, w = diagrams.validate_flow(flow, arch, stories, known)
        if e:
            raise Inputs("%s has problems:\n  - " % flow_name + "\n  - ".join(e))
        warnings += ["flow: %s" % x for x in w]
    else:
        errors.append("no %s yet: draw it with the diagram skill" % flow_name)
    answers = load_json(paths.answers, "work/answers.json")
    smap = systemmap.load(ws)

    # citations: fix what moved, then check again
    opt_text = json.dumps(opts) if opts else ""
    results = cite.check_all(collect_cites(body, opt_text), repos)
    body, fixed_design = cite.fix_text(body, results)
    fixed_opts = 0
    if opts is not None:
        new_text, fixed_opts = cite.fix_text(json.dumps(opts, ensure_ascii=False), results)
        if fixed_opts:
            opts = json.loads(new_text)
            paths.options.write_text(json.dumps(options.strip(opts), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    first = cite.summary(results)
    if fixed_design or fixed_opts:
        results = cite.check_all(collect_cites(body, json.dumps(opts) if opts else ""), repos)
    for r in results:
        if r["status"] == "gone":
            errors.append("citation %s is gone: %s" % (r["raw"], r["note"]))
        elif r["status"] == "changed":
            warnings.append("citation %s: %s. Re-read it and fix the sentence." % (r["raw"], r["note"]))
        elif r["status"] == "unknown":
            warnings.append("citation %s cannot be checked: %s" % (r["raw"], r["note"]))
        else:
            continue

    lead, assumed = lead_and_assumptions(opts, answers)
    who = approvers(arch, smap, lead, repos)
    if opts is not None:
        paths.options_md.parent.mkdir(parents=True, exist_ok=True)
        paths.options_md.write_text(options.render(opts, feature.name), encoding="utf-8")
    missing_blocks = []
    blocks = {"decisions": options.decisions_table(opts) if opts else "None. No choices file yet.",
              "approval": approval_block(meta, who, lead, assumed)}
    if arch is not None:
        blocks["architecture"] = arch_block(arch)
    if flow is not None:
        blocks["flow"] = flow_block(flow, arch)
    for name, content in blocks.items():
        body, found = designdoc.fill(body, name, content)
        if not found:
            missing_blocks.append(name)
    gaps = diagrams.missing(flow) if flow else []
    for g in gaps:
        errors.append("message %s (%s) has no answer for: %s" % (g["n"], g["say"], g["ask"]))
    lint_e, lint_w = designdoc.lint(body, meta.get("size"), stories)
    errors += lint_e
    warnings += lint_w
    warnings += plain.made_up_release_names(body, repos)
    too_long, still_long = stage.size_hold(feature, "design", body)
    errors += [too_long] if too_long else []
    warnings += [still_long] if still_long else []
    write_design(paths, meta, body)

    report = {"ready": not errors, "errors": errors, "warnings": warnings,
              "citations": {"found": len(results), "first_check": first, "fixed": fixed_design + fixed_opts,
                            "now": cite.summary(results)},
              "failures": {"answered": len(diagrams.failures(flow)) - len(gaps) if flow else 0, "missing": len(gaps)},
              "words": designdoc.words(body.split("\n## " + designdoc.APPENDIX)[0]),
              "budget": designdoc.BUDGETS.get(meta.get("size") or "medium"),
              "status": meta.get("status"), "feature": feature.name, "design": str(paths.design),
              "options": str(paths.options_md) if opts is not None else None,
              "message": review_message(feature, meta, body, opts, who, lead, assumed, paths)}
    paths.work.mkdir(parents=True, exist_ok=True)
    paths.build.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def print_report(r):
    print("Design:   %s (%d words, budget %d)" % (r["design"], r["words"], r["budget"]))
    if r["options"]:
        print("Choices:  %s" % r["options"])
    c = r["citations"]
    print("Cites:    %d checked: %s%s" % (c["found"], ", ".join("%d %s" % (n, s) for s, n in c["now"].items() if n) or "none",
                                         ", %d fixed" % c["fixed"] if c["fixed"] else ""))
    print("Failures: %d answered, %d missing" % (r["failures"]["answered"], r["failures"]["missing"]))
    for e in r["errors"]:
        print("Blocks:   %s" % e)
    for w in r["warnings"]:
        print("Warning:  %s" % w)
    print("Result:   %s" % ("ready for review" if r["ready"] else "%d thing(s) block the approval request" % len(r["errors"])))
    if r["ready"]:
        print("Message:  send this to the lead with the design")
        for line in r["message"].split("\n"):
            print("  %s" % line)
        print("Next:     the lead reads it (--open shows it), then --approve \"Name\" --result approved|conditions|changes")


def log_build(ws, ref, report):
    feature = features.resolve(ws, ref)
    events.log(feature, "design", "Design built: ready for review." if report["ready"] else
               "Design built: %d thing(s) block the approval request." % len(report["errors"]))


# --------------------------------------------------------------------------- pick and approve


def do_pick(ws, cfg, ref, spec, by):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    opts = load_json(paths.options, "work/options.json")
    if opts is None:
        raise UsageError("No work/options.json yet, so there is nothing to pick.")
    try:
        c = options.pick(opts, spec, by)
    except ValueError as e:
        raise UsageError(str(e))
    paths.options.write_text(json.dumps(options.strip(opts), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    meta, body = read_design(paths)
    if meta and str(meta.get("status") or "").startswith("approved"):
        meta["changed_since_approval"] = True
        write_design(paths, meta, body)
    return c


def approve(ws, cfg, ref, name, result, notes):
    if result not in RESULTS:
        raise UsageError("--result must be approved, conditions or changes")
    if not name or not name.strip():
        raise UsageError("--approve needs the name of the person who decided")
    if result == "conditions" and not notes:
        raise UsageError("approved with conditions needs at least one --note with a condition")
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    if result != "changes":
        report = build(ws, cfg, ref)
        if not report["ready"]:
            raise UsageError("The design is not ready for approval:\n  - " + "\n  - ".join(report["errors"]))
    meta, body = read_design(paths)
    if meta is None:
        raise UsageError("No design.md yet.")
    was = meta.get("status")
    meta.update(status=RESULTS[result], approved_by=name.strip(), approved_on=date.today().isoformat(),
                conditions=list(notes or []), changed_since_approval=False)
    if result == "changes":
        meta.update(approved_by=None, approved_on=None)
    elif was and str(was).startswith("approved") or meta.get("approved_once"):
        meta["version"] = int(meta.get("version") or 1) + 1
    if result != "changes":
        meta["approved_once"] = True
    write_design(paths, meta, body)
    if result != "changes":
        paths.approved.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(paths.design), str(paths.approved / ("design-v%s.md" % meta["version"])))
    report = build(ws, cfg, ref)
    if result == "changes":
        events.log(feature, "design", "%s asked for changes to the design%s" % (
            name.strip(), ": %s" % "; ".join(notes) if notes else "."), by=name.strip())
    else:
        events.log(feature, "approve", "Design %s by %s (version %s)." % (
            "approved with conditions" if result == "conditions" else "approved", name.strip(), meta["version"]),
            by=name.strip())
    return {"status": meta["status"], "by": name.strip(), "on": meta["approved_on"], "version": meta["version"],
            "conditions": meta["conditions"], "design": report["design"]}


def status(ws, cfg, ref):
    feature = features.resolve(ws, ref)
    paths = Paths(feature)
    meta, _ = read_design(paths)
    last = load_json(paths.build, "work/build.json") or {}
    opts = load_json(paths.options, "work/options.json")
    return {"feature": feature.name, "design": meta, "ready": last.get("ready"), "blocks": last.get("errors") or [],
            "unpicked": options.unpicked(opts) if opts else [],
            "file": str(paths.design) if paths.design.is_file() else None}


# --------------------------------------------------------------------------- main


def main(argv=None):
    p = argparse.ArgumentParser(prog="chopchop_design.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("ref", nargs="?", default=None, help="the feature: number, epic key or part of the name")
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--plan", metavar="SIZE", help="small, medium or large")
    p.add_argument("--repos", nargs="+", help="repos the feature changes, with --plan: a,b or a b")
    p.add_argument("--no-choices", action="store_true", help="no real choices, so no architect (with --plan)")
    p.add_argument("--helpers", action="store_true", help="save helper settings in chopchop.yaml")
    p.add_argument("--max", type=int)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--scaffold", action="store_true")
    p.add_argument("--size", help="small, medium or large (default: the size triage gave, else medium)")
    p.add_argument("--title")
    p.add_argument("--options", action="store_true", help="check work/options.json and write options.md")
    p.add_argument("--failures", action="store_true")
    p.add_argument("--build", action="store_true")
    p.add_argument("--pick", metavar="N=X")
    p.add_argument("--by", default="you", help="who picked: you, lead or chopchop")
    p.add_argument("--approve", metavar="NAME")
    p.add_argument("--result", help="approved, conditions or changes")
    p.add_argument("--note", action="append", help="a condition, or a change needed; can repeat")
    p.add_argument("--status", action="store_true")
    p.add_argument("--open", action="store_true")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    ws = find_workspace(args.workspace)
    try:
        cfg = configlib.load(ws)
        out = None
        if args.prepare:
            out = prepare(ws, cfg, args.ref)
            if not args.json:
                print_prepare(out)
                return 0
        elif args.plan:
            try:
                names = helpers.known_repos(args.repos, repo_dirs(cfg))
                out = helpers.plan(args.plan, names, helpers.settings(cfg), choices=not args.no_choices)
            except ValueError as e:
                raise UsageError(str(e))
            out["calls"] = {r: helpers.for_role(helpers.settings(cfg), r) for r in helpers.ROLES}
            if not args.json:
                print(out["line"])
                return 0
        elif args.helpers:
            s = helpers.settings(cfg)
            try:
                path = helpers.write_block(str(cfg.path), args.max if args.max is not None else s["max"],
                                           args.model or s["model"], args.effort or s["effort"], s["roles"],
                                           shape=cfg.shape)
            except ValueError as e:
                raise UsageError(str(e))
            backup = path + ".bak" if cfg.shape == "old" else None
            out = {"config": path, "backup": backup}
            if not args.json:
                print("Saved:    helper settings in %s%s" % (path, " (old file kept as %s)" % backup if backup else ""))
                return 0
        elif args.scaffold:
            out = scaffold(ws, args.ref, args.size, args.title)
            if not args.json:
                print("Design:   %s%s" % (out["design"], "" if out["created"] else " (already there, left as it is)"))
                return 0
        elif args.options:
            out = write_options(ws, args.ref)
            if not args.json:
                print("Choices:  %s" % out["options"])
                for w in out["warnings"]:
                    print("Warning:  %s" % w)
                if out["unpicked"]:
                    print("Pick:     choice %s not picked yet" % ", ".join(str(n) for n in out["unpicked"]))
                return 0
        elif args.failures:
            feature = features.resolve(ws, args.ref)
            fpaths = Paths(feature)
            flow = load_json(fpaths.flow, fpaths.rel(fpaths.flow))
            if flow is None:
                raise UsageError("No %s yet." % fpaths.rel(fpaths.flow))
            out = diagrams.failures(flow)
            if not args.json:
                for r in out:
                    mark = {"missing": "MISSING", "suggested": "suggested", "risk": "risk", "answered": "ok"}[r["state"]]
                    print("%-3s %-28s %-8s %-9s %s" % (r["n"], diagrams.mlabel(r["say"])[:28], r["question"], mark,
                                                       r["answer"] or r["ask"]))
                return 0
        elif args.build:
            out = build(ws, cfg, args.ref)
            log_build(ws, args.ref, out)
            if not args.json:
                print_report(out)
            else:
                print(json.dumps(out, indent=2))
            return 0 if out["ready"] else 1
        elif args.pick:
            c = do_pick(ws, cfg, args.ref, args.pick, args.by)
            if not args.json:
                print("Picked:   choice %s = %s (%s)" % (args.pick.split("=")[0].strip(), c["picked"], args.by))
            events.log(features.resolve(ws, args.ref), "design", "Choice %s is now %s, picked by %s." % (
                args.pick.split("=")[0].strip(), c["picked"], args.by), by=args.by)
            out = build(ws, cfg, args.ref)
            log_build(ws, args.ref, out)
            if not args.json:
                print_report(out)
            else:
                print(json.dumps(out, indent=2))
            return 0 if out["ready"] else 1
        elif args.approve:
            out = approve(ws, cfg, args.ref, args.approve, args.result, args.note)
            if not args.json:
                print("Design:   %s by %s on %s (version %s)" % (out["status"], out["by"], out["on"], out["version"]))
                for c in out["conditions"]:
                    print("Note:     %s" % c)
                print("File:     %s" % out["design"])
                print("Next:     %s" % ("change the design from the notes, then --build" if out["status"] == "changes-needed"
                                        else "The spec skill writes the full plan to build it"))
                return 0
        elif args.status:
            out = status(ws, cfg, args.ref)
            if not args.json:
                meta = out["design"] or {}
                print("Feature:  %s" % out["feature"])
                print("Design:   %s" % (meta.get("status") or "not started"))
                print("Ready:    %s" % {True: "yes", False: "no", None: "not built yet"}[out["ready"]])
                for b in out["blocks"]:
                    print("Blocks:   %s" % b)
                if out["file"]:
                    print("File:     %s" % out["file"])
                return 0
        elif args.open:
            paths = Paths(features.resolve(ws, args.ref))
            if not paths.design.is_file():
                raise UsageError("No design.md yet. Run --scaffold, write it, then --build.")
            print(board.open_dashboard(ws) or "Read:     %s (no dashboard skill next to this one)" % paths.design)
            return 0
        else:
            raise UsageError("Use --prepare, --scaffold, --build, --pick, --approve, --status or --open. See --help.")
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
