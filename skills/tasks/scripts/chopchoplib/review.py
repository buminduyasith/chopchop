"""Review a code change: build the pack a reviewer reads, and sort what it finds.

The sort is the guard. The spec is the agreement, so a finding may make the code better but
may not change the plan. Anything that would is parked, whatever the reviewer called it.
Standard library only.
"""

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

from . import plain
from . import rules as ruleslib
from . import tasks as tasklib

GROUPS = ["fix", "park", "stop"]
NOTE = "note"  # a broken `should` rule: a note for the PR text, never a fix
SEVERITIES = ["high", "medium", "low"]
FIX_KINDS = ["bug", "test", "lint", "style", "naming", "placement", "language", "security", "done-when", "scope", "team-rule"]
DIRECTION_KINDS = ["approach", "contract", "rule", "library", "other-task"]
KINDS = FIX_KINDS + DIRECTION_KINDS
GUIDES = ["CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md", ".editorconfig"]
PACK = "pack.md"
PACK_JSON = "pack.json"
DIFF = "diff.patch"
FINDINGS = "findings.json"
SORTED = "sorted.json"


class ReviewError(Exception):
    pass


def now():
    return datetime.now().isoformat(timespec="seconds")


def _git(repo, *args):
    """Like gitops.git, but keeps the output as it is (porcelain lines start with a space)."""
    try:
        out = subprocess.run(["git"] + list(args), cwd=str(repo), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        raise ReviewError("git %s failed: %s" % (" ".join(args), e))
    return out.returncode, out.stdout or "", (out.stderr or "").strip()


def toplevel(path):
    code, out, err = _git(path, "rev-parse", "--show-toplevel")
    if code:
        raise ReviewError("%s is not inside a git repo." % path)
    return Path(out.strip())


def git_dir(repo):
    code, out, _ = _git(repo, "rev-parse", "--absolute-git-dir")
    return Path(out.strip()) if code == 0 else Path(repo) / ".git"


# --------------------------------------------------------------------------- what changed


# Folders and files that test and build tools leave behind (tox-uv leaves a .venv file, for one). When git
# does not track them and the repo does not ignore them, they are still never a task's work.
TOOL_LEFTOVERS = {".venv", "venv", ".tox", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                  "node_modules", ".coverage", ".DS_Store", ".nox", ".eggs", ".hypothesis", ".gradle", ".idea"}


def tool_leftover(path):
    """True when an untracked path is a tool's leftover (a part of it is in TOOL_LEFTOVERS, or a .pyc)."""
    parts = str(path).replace("\\", "/").strip("/").split("/")
    return any(x in TOOL_LEFTOVERS for x in parts) or parts[-1].endswith((".pyc", ".egg-info")) or \
        any(x.endswith(".egg-info") for x in parts)


def pending(repo):
    """Uncommitted changes, new files included: [{"path", "change", "untracked"}]. Ignored files are left out,
    and so are untracked tool leftovers (TOOL_LEFTOVERS)."""
    code, out, err = _git(repo, "status", "--porcelain", "--untracked-files=all", "-z")
    if code:
        raise ReviewError("git status failed in %s: %s" % (repo, err))
    parts, items, i = out.split("\0"), [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        if "R" in xy or "C" in xy:
            i += 1  # the old name follows a rename
        change = "new" if xy == "??" or "A" in xy else "delete" if "D" in xy else "change"
        if xy == "??" and tool_leftover(path):
            continue
        items.append({"path": path, "change": change, "untracked": xy == "??"})
    return items


def pending_diff(repo, items):
    out = []
    tracked = [x["path"] for x in items if not x["untracked"]]
    if tracked:
        code, text, err = _git(repo, "diff", "HEAD", "--no-color", "--", *tracked)
        if code:
            code, text, err = _git(repo, "diff", "--cached", "--no-color", "--", *tracked)  # a repo with no commit yet
        out.append(text)
    for x in items:
        if x["untracked"]:
            out.append(_git(repo, "diff", "--no-index", "--no-color", "--", "/dev/null", x["path"])[1])
    return "".join(out)


def branch_changes(repo, base):
    """Files and diff of this branch against base, from where they split."""
    code, out, err = _git(repo, "diff", "--name-status", "-z", "%s...HEAD" % base)
    if code:
        raise ReviewError("Cannot compare with %s in %s: %s" % (base, repo, err))
    parts, items, i = out.split("\0"), [], 0
    while i < len(parts):
        status = parts[i]
        i += 1
        if not status:
            continue
        if status[0] in "RC":
            path, i = parts[i + 1], i + 2
        else:
            path, i = parts[i], i + 1
        change = {"A": "new", "D": "delete"}.get(status[0], "change")
        items.append({"path": path, "change": change, "untracked": False})
    diff = _git(repo, "diff", "--no-color", "%s...HEAD" % base)[1]
    return items, diff


def default_base(repo):
    code, out, _ = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and out.strip():
        return out.strip()
    for name in ("origin/main", "origin/master", "main", "master"):
        if _git(repo, "rev-parse", "--verify", "--quiet", name)[0] == 0:
            return name
    raise ReviewError("Cannot tell the base branch. Pass it: --branch <base>.")


def added_lines(diff):
    return [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def added_places(diff):
    """[(file, line number, text)] for every line the diff adds. The line number is in the new file."""
    out, path, old_left, new_left, line = [], None, 0, 0, 0
    for l in diff.splitlines():
        if old_left <= 0 and new_left <= 0:  # between hunks: file headers and hunk headers
            if l.startswith("+++ "):
                name = l[4:].split("\t")[0].strip()
                path = None if name == "/dev/null" else re.sub(r"^b/", "", name)
                continue
            m = HUNK.match(l)
            if m:
                old_left = int(m.group(1)) if m.group(1) is not None else 1
                line = int(m.group(2))
                new_left = int(m.group(3)) if m.group(3) is not None else 1
            continue
        if l.startswith("+"):
            out.append((path or "", line, l[1:]))
            line += 1
            new_left -= 1
        elif l.startswith("-"):
            old_left -= 1
        elif not l.startswith("\\"):  # a context line ("\ No newline at end of file" is neither)
            line += 1
            old_left -= 1
            new_left -= 1
    return out


# --------------------------------------------------------------------------- the task's limits


def _is_path(token):
    return "/" in token or "*" in token or bool(re.search(r"\.[A-Za-z]{1,5}$", token))


def task_rules(task):
    """What the guard needs from a task file: its files, what it must not change, and its goal."""
    def section(name):
        found = tasklib.find_section(task.body, name)
        return found[1].strip() if found else ""

    do_not = section("Do not change")
    tokens = sorted(set(re.findall(r"`([^`\n]+)`", do_not)))
    return {"id": task.id, "title": task.get("title"), "repo": task.get("repo"),
            "touches": tasklib.as_list(task.get("touches")), "goal": section("Goal"),
            "done_when": section("Done when"), "do_not": do_not,
            "banned_paths": [t for t in tokens if _is_path(t)],
            "banned_names": tasklib.as_list(task.get("forbid"))}


def outside(paths, rules, allowed=()):
    """Changed files the task does not list in touches."""
    return [p for p in paths if p not in allowed and not any(tasklib.paths_overlap(p, t) for t in rules["touches"])]


def banned_uses(diff, rules):
    """Names from the task's forbid list that the change adds (comments and object keys do not count)."""
    from .specdata import uses
    return uses("\n".join(added_lines(diff)), rules["banned_names"])


def banned_places(diff, rules):
    """Where the change adds a forbidden name: [{"name", "file", "line", "text"}], for the fix list.

    banned_uses() decides. This says where, so the builder changes those lines and no others:
    a name is still fine as an object key (`{ refundStatus: 1 }`) and in a comment."""
    from .specdata import use_lines
    names = rules["banned_names"]
    if not names:
        return []
    places = added_places(diff)
    hits = use_lines("\n".join(text for _, _, text in places), names)
    return [{"name": name, "file": places[n - 1][0], "line": places[n - 1][1], "text": places[n - 1][2].strip()}
            for name, n in hits if 0 < n <= len(places)]


# --------------------------------------------------------------------------- the pack


def write_pack(folder, info, diff):
    """info: repo, repo_path, mode (pending or branch), base, files, round, task (rules) or None,
    task_file, style, guidelines (team rules for every repo, or None), guides, profile, parked, fixed_last,
    test_fix (why this round checks a fix for failed tests, or None), risks, assumptions, decided.
    Writes pack.md, pack.json and diff.patch."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / DIFF).write_text(diff, encoding="utf-8")
    info = dict(info, diff=str(folder / DIFF), findings=str(folder / FINDINGS), made=now(),
                diff_lines=len(diff.splitlines()))
    (folder / PACK_JSON).write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / PACK).write_text(render_pack(info), encoding="utf-8")
    return folder / PACK


def render_pack(info):
    t = info.get("task")
    what = "pending changes (not committed)" if info["mode"] == "pending" else "this branch against %s" % info["base"]
    who = info.get("reviewer")
    head = "# Review pack · %s · round %d%s" % ("%s %s" % (t["id"], t["title"]) if t else info["repo"], info.get("round") or 1,
                                              " · %s reviewer" % who["name"] if who else "")
    lines = [head, "",
             plain.summary_block([
                 ("What", "one code change to review: %d file%s in %s, %s." % (
                     len(info["files"]), "" if len(info["files"]) == 1 else "s", info["repo"], what)),
                 ("Task", "%s %s" % (t["id"], t["title"]) if t else None),
                 ("Round", info.get("round") or 1),
                 ("Findings go to", "`%s`" % info["findings"])]),
             "- Repo: %s at `%s`, %s." % (info["repo"], info["repo_path"], what),
             "- Diff: `%s` (%d lines). Read all of it." % (info["diff"], info["diff_lines"]),
             "- Write your findings to `%s`." % info["findings"], ""]
    if who:
        lines += ["## You are the %s reviewer" % who["name"], "",
                  "One more review pass, next to the base reviewer. Review this change against your policy only. "
                  "Do not repeat the base review.", "",
                  "- Your policy: `%s`. Read all of it. A finding names the base id or rule id it breaks, or no rule "
                  "when it comes from the policy alone." % who["policy"] if who.get("policy") else
                  "- Your policy is not set in chopchop.yaml. Use the base review and the rules below.",
                  "- Files it asked for: %s" % (", ".join("`%s`" % f for f in who.get("files") or []) or "all of them"), ""]
    if t:
        lines += ["## The task", "",
                  "- Task file: `%s`. Read Goal, Contract, Code, Done when and Do not change." % info.get("task_file"),
                  "- Files it may touch: %s" % (", ".join("`%s`" % p for p in t["touches"]) or "not listed"), ""]
        if t["do_not"]:
            lines += ["Do not change:", "", t["do_not"], ""]
    lines += ["## How this repo codes", ""]
    lines += ["- Style file (wins over everything else): `%s`" % s for s in info.get("style") or []]
    if info.get("guidelines"):
        lines.append("- Team guidelines for every repo (follow them; the style file wins if they disagree): `%s`" % info["guidelines"])
    lines += ["- Guide: `%s`" % g for g in info.get("guides") or []]
    if info.get("profile"):
        lines.append("- Profile (commands and rules): `%s`" % info["profile"])
    if not (info.get("style") or info.get("guidelines") or info.get("guides") or info.get("profile")):
        lines.append("- No style file or guide. Judge against the code next to each change.")
    lines += [""] + rules_section(info)
    lines += ["", "## Files changed", ""]
    lines += ["- %-6s `%s`" % (f["change"], f["path"]) for f in info["files"]]
    if info.get("risks"):
        lines += ["", "## Risks the design already lists, do not raise", "",
                  "The lead read these in the design. They are known, so they are not findings.", ""]
        lines += ["- %s" % a for a in info["risks"]]
    if info.get("assumptions"):
        lines += ["", "## Spec assumptions, do not raise as new", "",
                  "Guesses the spec made, for a person to confirm. Nobody has accepted them yet. "
                  "They are already written down, so they are not findings.", ""]
        lines += ["- %s" % a for a in info["assumptions"]]
    if info.get("decided"):
        lines += ["", "## Decided by a person, do not raise again", ""]
        lines += ["- %s" % a for a in info["decided"]]
    if info.get("parked"):
        lines += ["", "## Already parked, do not raise again", ""]
        lines += ["- %s" % p for p in info["parked"]]
    if info.get("test_fix"):
        lines += ["", "## A fix for failed tests", "", info["test_fix"],
                  "Review the whole change, but look hardest at what changed to make the tests pass: a test "
                  "made weaker or removed to pass is a finding."]
    if info.get("fixed_last"):
        lines += ["", "## Fixed in the last round, check each one is really fixed", ""]
        lines += ["- %s" % p for p in info["fixed_last"]]
    return "\n".join(lines) + "\n"


def rules_section(info):
    """The review rules part of a pack: the base checks, the team's rules for these files, the policy
    documents and the knowledge paths. The script picked the rules; the reviewer does not."""
    m = info.get("rules")
    lines = ["## Review rules", "",
             "The script picked these from the changed files. Check each one. Every finding names the id it "
             "breaks in `rule`: a base id like `B2`, or a team rule id like `all:R1`.", "",
             "Base review (always on):", ""]
    lines += ruleslib.base_lines(m)
    lines += ["", "Team rules for these files:", ""]
    lines += ruleslib.brief_lines(m) if m else ["- No team rule file for this change."]
    for p in info.get("rule_problems") or []:
        lines.append("- Problem: %s. Its team rules are left out until it is fixed." % " ".join(p.split()).rstrip("."))
    if info.get("policy"):
        lines += ["", "## Policy documents", "", "Every reviewer follows these. Read them.", ""]
        lines += ["- `%s`" % p for p in info["policy"]]
    if info.get("knowledge"):
        lines += ["", "## Knowledge", "", "The team's documents. Read what you need to judge the change.", ""]
        lines += ["- `%s`" % p for p in info["knowledge"]]
    return lines


def write_round(folder, info, diff, reviewers=()):
    """Write the base pack in folder, and one more pack per extra reviewer next to it
    (`<folder>-<name>`). Returns [{"reviewer", "pack", "findings", "model", "effort"}], base first."""
    folder = Path(folder)
    extras = []
    for r in reviewers or []:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(r["name"])).strip("-") or "extra"
        extras.append((r, folder.parent / ("%s-%s" % (folder.name, name))))
    base_info = dict(info, reviewer=None,
                     extra_packs=[{"reviewer": r["name"], "folder": str(f)} for r, f in extras])
    out = [{"reviewer": "base", "pack": str(write_pack(folder, base_info, diff)),
            "findings": str(folder / FINDINGS), "model": info.get("model"), "effort": info.get("effort")}]
    for r, f in extras:
        who = {"name": r["name"], "policy": r.get("policy"), "files": r.get("files") or []}
        agent = r.get("agent") or {}
        pack = write_pack(f, dict(info, reviewer=who, extra_packs=[]), diff)
        out.append({"reviewer": r["name"], "pack": str(pack), "findings": str(f / FINDINGS),
                    "model": agent.get("model"), "effort": agent.get("effort")})
    return out


def load_round(folder):
    """The findings of one round: the base reviewer's and each extra reviewer's, each tagged with
    `reviewer`. An extra reviewer's ids get its name in front, so they stay unique.
    Returns (pack info, findings)."""
    folder = Path(folder)
    info_file = folder / PACK_JSON
    info = json.loads(info_file.read_text(encoding="utf-8")) if info_file.is_file() else {}
    items = [dict(f, reviewer="base") if isinstance(f, dict) else f for f in load_findings(folder / FINDINGS)]
    for x in info.get("extra_packs") or []:
        for n, f in enumerate(load_findings(Path(x["folder"]) / FINDINGS), 1):
            if isinstance(f, dict):
                f = dict(f, reviewer=x["reviewer"], id="%s-%s" % (x["reviewer"], f.get("id") or "F%d" % n))
            items.append(f)
    return info, items


def next_round(folder_of):
    """folder_of(n) gives the pack folder of round n. Returns the first n with no pack yet."""
    n = 1
    while (Path(folder_of(n)) / PACK_JSON).exists():
        n += 1
    return n


# --------------------------------------------------------------------------- the sort


def load_findings(path):
    path = Path(path)
    if not path.is_file():
        raise ReviewError("No findings at %s. The reviewer writes them there." % path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ReviewError("%s is not valid JSON: %s" % (path, e))
    items = data.get("findings") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ReviewError("%s must hold {\"findings\": [...]}." % path)
    return items


def rule_of(f, match=None):
    """The rule a finding names. Returns (id, team rule or None, problem or None).
    id is a base id (B2), a team rule id (all:R1), or None."""
    raw = str(f.get("rule") or "").strip()
    if not raw:
        return None, None, None
    if ruleslib.is_base_id(raw):
        bid = raw.upper()
        if match and bid not in ruleslib.base_on(match):
            return bid, None, "is switched off in rules/all.yaml"
        return bid, None, None
    if match is None:
        return raw, None, None
    r = ruleslib.rule_by_id(match, raw)
    if r is None:
        return None, None, "names the rule %s, which is not a rule for this change, so the rule was dropped" % raw
    return raw, r, None


def sort(findings, rules=None, changed=(), match=None):
    """Put each finding in fix, park or stop, or in note for a broken `should` rule.
    Returns {"fix", "park", "stop", "note", "problems"}. match is the rules match of the pack:
    a broken `must` rule is a fix, a broken `should` rule is a note that never blocks."""
    out = {"fix": [], "park": [], "stop": [], NOTE: [], "problems": []}
    for n, f in enumerate(findings, 1):
        if not isinstance(f, dict) or not str(f.get("what") or "").strip():
            out["problems"].append("finding %d has no 'what', so it was left out" % n)
            continue
        item = {k: f.get(k) for k in ("file", "line", "kind", "severity", "what", "fix")}
        item["id"] = str(f.get("id") or "F%d" % n)
        item["reviewer"] = str(f.get("reviewer") or "base")
        item["file"] = re.sub(r"^\./", "", str(item.get("file") or "").strip())
        kind = str(item.get("kind") or "bug").strip().lower()
        sev = str(item.get("severity") or "medium").strip().lower()
        item["kind"], item["severity"] = kind, sev if sev in SEVERITIES else "medium"
        rid, rule, problem = rule_of(f, match)
        if problem and rid:  # a base check that is switched off
            out["problems"].append("%s names %s, which %s, so it was left out" % (item["id"], rid, problem))
            continue
        if problem:
            out["problems"].append("%s %s" % (item["id"], problem))
        item["rule"] = rid
        group = str(f.get("group") or "").strip().lower()
        reason = None
        if rule is not None and rule["level"] == "should":
            item["group"], item["reason"] = NOTE, "%s is a should rule: a note for the PR, it never blocks" % rid
            out[NOTE].append(item)
            continue
        if rule is not None and not (group == "stop" and item["severity"] == "high"):
            group = "fix"  # a broken must rule is a fix. The guard below still keeps it inside the task.
            if kind in DIRECTION_KINDS:
                item["kind"] = kind = "team-rule"
        if kind in DIRECTION_KINDS:
            if group == "stop" and item["severity"] == "high":
                reason = "a different direction, and serious: a person decides"
            else:
                group, reason = "park", "a different direction from the spec"
        elif group == "stop" and item["severity"] != "high":
            group, reason = "fix", "only a high severity finding stops a task"
        elif group not in GROUPS:
            group = "fix"
        if group == "fix" and rules:
            why = guard(item, rules, changed)
            if why:
                group, reason = "park", why
        if group == "park" and not reason:
            reason = "the reviewer parked it"
        item["group"], item["reason"] = group, reason
        out[group].append(item)
    return out


def guard(item, rules, changed=()):
    """Why a fix may not be applied by the builder, or None."""
    f = item.get("file") or ""
    if not f:
        return None
    if any(tasklib.paths_overlap(f, b) for b in rules["banned_paths"]):
        return "the task says do not change %s" % f
    if f not in changed and not any(tasklib.paths_overlap(f, t) for t in rules["touches"]):
        return "%s is outside the task's files" % f
    return None


def where(item):
    return "%s%s" % (item.get("file") or "(no file)", ":%s" % item["line"] if item.get("line") else "")


def one_line(item):
    tag = ", ".join(str(x) for x in (item["kind"], item["severity"], item.get("rule")) if x)
    text = "[%s] %s. %s." % (tag, where(item), item["what"].strip().rstrip("."))
    if item.get("fix"):
        text += " Fix: %s" % str(item["fix"]).strip()
    return text


def sort_lines(result):
    lines = []
    groups = [("fix", "Fix"), ("park", "Park"), ("stop", "Stop")]
    if result.get(NOTE):
        groups.append((NOTE, "Note"))
    for g, title in groups:
        items = result[g]
        kinds = {}
        for i in items:
            kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
        lines.append("%-9s %d%s" % (title + ":", len(items),
                                    "  (%s)" % ", ".join("%s %d" % kv for kv in sorted(kinds.items())) if items else ""))
    for g in ("stop", "fix", "park", NOTE):
        for i in result.get(g) or []:
            lines.append("  %-4s %-4s %s%s" % (i["id"], g, one_line(i), "  <- %s" % i["reason"] if i.get("reason") else ""))
    lines += ["Problem:  %s" % p for p in result["problems"]]
    return lines


# --------------------------------------------------------------------------- the review report


def _key(item):
    return (item.get("reviewer") or "base", item.get("rule"), item.get("file") or "",
            " ".join(str(item["what"]).split()).lower())


def build_report(task_id, repo, rounds, match=None, verdict=None, reviewers=None):
    """The review report of one task (CONTRACTS 5.3) from the sorted result of each round, oldest first.

    A fix item that a later round did not find again is `fixed`. A fix or stop item of the last
    round is `open`. A parked one is `parked`, a broken should rule is a `note`.
    verdict: clean (no fix and no stop in any round), fixed, or stopped. None works it out.
    reviewers: {name: rounds}; None counts the rounds each reviewer had findings in."""
    last, order = {}, []
    for n, result in enumerate(rounds, 1):
        for g in ("stop", "fix", "park", NOTE):
            for item in result.get(g) or []:
                k = _key(item)
                if k not in last:
                    order.append(k)
                last[k] = (n, g, item)
    findings, by_rule = [], {}
    total = len(rounds)
    for i, k in enumerate(order, 1):
        n, g, item = last[k]
        state = {"park": "parked", NOTE: "note"}.get(g) or ("fixed" if n < total else "open")
        f = {"id": "F%d" % i, "rule": item.get("rule"), "reviewer": item.get("reviewer") or "base", "group": g,
             "severity": item.get("severity"), "file": item.get("file") or None, "line": item.get("line"),
             "text": str(item["what"]).strip(), "state": state, "commit": None}
        findings.append(f)
        if f["rule"]:
            by_rule.setdefault(f["rule"], []).append(f)
    if verdict is None:
        if any(f["group"] == "stop" and f["state"] == "open" for f in findings):
            verdict = "stopped"
        else:
            verdict = "fixed" if any(f["group"] in ("fix", "stop") for f in findings) else "clean"
    rules_out = []
    for r in ruleslib.matched(match):
        found = by_rule.get(r["id"], [])
        if not found:
            result = "pass"
        elif all(f["group"] == NOTE for f in found):
            result = "note"
        else:
            result = "broken"
        rules_out.append({"id": r["id"], "level": r["level"], "files": list(r["files"]), "result": result,
                          "findings": [f["id"] for f in found]})
    on = set(ruleslib.base_on(match))
    base_out = []
    for bid in ruleslib.BASE_IDS:
        found = by_rule.get(bid, []) if bid in on else []
        base_out.append({"id": bid, "result": "off" if bid not in on else ("broken" if found else "pass"),
                         "findings": [f["id"] for f in found]})
    if reviewers is None:
        reviewers = {"base": total}
        for result in rounds:
            names = {i.get("reviewer") for g in ("stop", "fix", "park", NOTE) for i in result.get(g) or []}
            for name in sorted(x for x in names if x and x != "base"):
                reviewers[name] = reviewers.get(name, 0) + 1
    notes = []
    for f in findings:
        if f["group"] == NOTE:
            line = "%s (should): %s. Left as a note." % (f["rule"], f["text"].rstrip("."))
            if line not in notes:
                notes.append(line)
    return {"version": 1, "task": str(task_id).upper(), "repo": repo, "rounds": total, "updated": now(),
            "verdict": verdict, "rules": rules_out, "base": base_out,
            "reviewers": [{"name": k, "rounds": v} for k, v in reviewers.items()],
            "findings": findings, "notes": notes}


def write_report(path, report):
    """Write a review report in one step (a temp file, then a rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path
