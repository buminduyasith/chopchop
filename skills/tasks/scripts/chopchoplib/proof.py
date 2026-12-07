"""Proof: what was proved before the PR opens (stream F, CONTRACTS.md 5.6).

Three parts, all read from files:

- Spec match: every item of spec.json (rules, files, tests, journeys, contracts) gets a result
  from a fresh spec-checker agent: built, partly or missing, with where.
- Tests: new tests (counted in the diff) and the whole suite (run, then counted from its output),
  per repo.
- Rules: checked, broken and notes, from the review reports of every task (CONTRACTS.md 5.3).

The numbers go to work/proof-data.json (layout.proof_data). The words go to proof.md
(layout.proof in v2). A v1 feature keeps check.md for the design check, so its proof goes to
work/proof.md. pr_section(feature) gives the short "Proof" part of the PR text.

Standard library only.
"""

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

from . import layout, plain

VERSION = 1
STATES = ("running", "back", "done")
KINDS = ("rule", "file", "test", "journey", "contract")
RESULTS = ("built", "partly", "missing")
RUN_DIR = "proof"            # work/proof/: packs, fix briefs and the run state
STATE_FILE = "state.json"
TEST_TIMEOUT = 30 * 60

# A test file, by name or by folder.
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$"
                       r"|Tests?\.(java|kt|cs)$|_spec\.rb$|Test\.php$")
# One new test, on an added line of a test file.
TEST_LINE = re.compile(r"^\s*(async\s+)?def\s+test\w*\s*\(|^\s*@Test\b|^\s*(it|test)\s*\(\s*['\"`]"
                       r"|^\s*func\s+Test\w+\s*\(|^\s*#\[test\]|^\s*\[(Fact|Theory|Test|TestMethod)\b"
                       r"|^\s*it\s+['\"]")


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _fl(feature):
    return layout.feature(getattr(feature, "layout", None) or feature)


def _plural(n, word, many=None):
    return "%d %s" % (n, word if n == 1 else (many or word + "s"))


# --------------------------------------------------------------------------- files


def human_path(feature):
    """Where proof.md goes: layout.proof in v2. In v1 that is check.md (the design check), so work/proof.md."""
    fl = _fl(feature)
    return fl.proof if fl.is_v2 else fl.work / "proof.md"


def run_dir(feature):
    return _fl(feature).work / RUN_DIR


def load(feature):
    """The proof data, or None when there is none (or it cannot be read)."""
    try:
        data = json.loads(_fl(feature).proof_data.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def save(feature, data):
    data["version"] = VERSION
    data["updated"] = now()
    _write_json(_fl(feature).proof_data, data)
    return data


def load_state(feature):
    try:
        return json.loads((run_dir(feature) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_state(feature, state):
    _write_json(run_dir(feature) / STATE_FILE, state)


# --------------------------------------------------------------------------- spec items


def _items(spec, key):
    return [x for x in (spec or {}).get(key) or [] if isinstance(x, dict)]


def spec_items(spec):
    """Every item the spec match checks, in spec order:
    [{"id", "kind", "repos", "text", "packages", "file"}].

    Ids: rules, contracts and journeys keep their own ids (R-1, C-1, J1). A file is
    "file:<repo>/<path>". A test is "test:<repo>/<name>"."""
    packages = _items(spec, "packages")
    rule_repos, rule_packs = {}, {}
    for p in packages:
        for rid in p.get("rules") or []:
            rule_repos.setdefault(rid, [])
            if p.get("repo") and p["repo"] not in rule_repos[rid]:
                rule_repos[rid].append(p["repo"])
            rule_packs.setdefault(rid, []).append(p.get("id"))
    out, seen = [], set()

    def add(item):
        if item["id"] in seen:
            return
        seen.add(item["id"])
        out.append(item)

    for r in _items(spec, "rules"):
        add({"id": str(r.get("id")), "kind": "rule", "repos": rule_repos.get(r.get("id"), []),
             "text": str(r.get("text") or ""), "packages": rule_packs.get(r.get("id"), []), "file": None})
    for c in _items(spec, "contracts"):
        add({"id": str(c.get("id")), "kind": "contract", "repos": [c["repo"]] if c.get("repo") else [],
             "text": "%s (%s)" % (c.get("name") or "", c.get("kind") or "contract"), "packages": [], "file": None})
    for p in packages:
        repo = p.get("repo")
        for f in _items(p, "files"):
            add({"id": "file:%s/%s" % (repo, f.get("path")), "kind": "file", "repos": [repo] if repo else [],
                 "text": "%s: %s" % (f.get("change") or "change", f.get("what") or f.get("path")),
                 "packages": [p.get("id")], "file": f.get("path")})
        for t in _items(p, "tests"):
            add({"id": "test:%s/%s" % (repo, t.get("name")), "kind": "test", "repos": [repo] if repo else [],
                 "text": str(t.get("proves") or t.get("name")), "packages": [p.get("id")], "file": t.get("file")})
    for j in _items(spec, "journeys"):
        add({"id": str(j.get("id")), "kind": "journey", "repos": [j["repo"]] if j.get("repo") else [],
             "text": str(j.get("title") or ""), "packages": [], "file": j.get("file")})
    return out


def check_match(items, data, repos=()):
    """Check the spec-checker's results against the pack's items. Returns (results, problems).

    data: {"items": [{"id", "result", "where", "note"}]}. Every item once, a known result,
    a `where` for built and partly (repo/path or repo/path:line), a note for partly and missing."""
    problems = []
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return [], ["The results must be a JSON object with an \"items\" list."]
    known = {i["id"]: i for i in items}
    got = {}
    for n, r in enumerate(data["items"], 1):
        if not isinstance(r, dict):
            problems.append("item %d is not an object" % n)
            continue
        rid = str(r.get("id") or "")
        if rid not in known:
            problems.append("item %d: '%s' is not an item of the pack" % (n, rid))
            continue
        if rid in got:
            problems.append("%s is there twice" % rid)
            continue
        result = r.get("result")
        if result not in RESULTS:
            problems.append("%s: result must be one of %s" % (rid, ", ".join(RESULTS)))
            continue
        where = str(r.get("where") or "").strip() or None
        note = str(r.get("note") or "").strip() or None
        if result in ("built", "partly") and not where:
            problems.append("%s: a %s item needs 'where' (repo/path or repo/path:line)" % (rid, result))
        if where and repos and where.split("/")[0] not in repos:
            problems.append("%s: 'where' must start with a repo name (%s), not '%s'" % (rid, ", ".join(repos), where))
        if result in ("partly", "missing") and not note:
            problems.append("%s: a %s item needs a 'note' that says what is not there" % (rid, result))
        if note and plain.DASHES.search(note):
            problems.append("%s: the note has a long dash. Use a comma, a full stop or a colon." % rid)
        got[rid] = {"id": rid, "kind": known[rid]["kind"], "result": result, "where": where, "note": note}
    for rid in known:
        if rid not in got and not any(rid in p for p in problems):
            problems.append("%s has no result" % rid)
    return [got[i["id"]] for i in items if i["id"] in got], problems


def match_counts(results):
    return {r: sum(1 for x in results if x["result"] == r) for r in RESULTS}


def leftover_line(item, result):
    word = {"partly": "is only partly built", "missing": "is not built"}[result["result"]]
    text = "%s (%s) %s" % (item["id"], item["kind"], word)
    if result.get("note"):
        text += ": %s" % result["note"].rstrip(".")
    return text + "."


def fix_repo(item, result, repos):
    """The repo a missing item is built in: where the checker pointed, else the item's own repo,
    else the only repo. None when it cannot be told."""
    where = (result or {}).get("where") or ""
    if where.split("/")[0] in repos:
        return where.split("/")[0]
    for r in item.get("repos") or []:
        if r in repos:
            return r
    return list(repos)[0] if len(repos) == 1 else None


# --------------------------------------------------------------------------- rules (review reports)


def review_reports(feature):
    """Every task's review report (CONTRACTS.md 5.3), by task id."""
    folder = _fl(feature).reviews_dir
    out = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and (data.get("rules") is not None or data.get("base") is not None):
            out.append(data)
    return out


def rules_numbers(reports):
    """{"checked", "broken", "fixed", "notes", "note_lines"} from review reports.

    checked: rule and base checks that ran (result not off), one per task.
    broken: a broken check with a finding still not fixed. fixed: broken, then fixed.
    notes: broken `should` rules (result note). note_lines: their words, for people."""
    checked = broken = fixed = notes = 0
    note_lines, broken_lines = [], []
    for rep in reports:
        found_by_id = {f.get("id"): f for f in rep.get("findings") or [] if isinstance(f, dict)}
        state = {k: f.get("state") for k, f in found_by_id.items()}
        for entry in list(rep.get("rules") or []) + list(rep.get("base") or []):
            if not isinstance(entry, dict) or entry.get("result") == "off":
                continue
            checked += 1
            if entry.get("result") == "broken":
                found = entry.get("findings") or []
                left = [f for f in found if state.get(f) not in ("fixed", "parked")]
                if found and not left:
                    if any(state.get(f) == "fixed" for f in found):
                        fixed += 1  # only parked ideas left: an idea for later is not a broken rule
                else:
                    broken += 1
                    words = "; ".join(str(found_by_id[f].get("text") or found_by_id[f].get("what") or "")
                                      for f in left if f in found_by_id and (found_by_id[f].get("text") or
                                                                              found_by_id[f].get("what")))
                    broken_lines.append("%s%s%s" % ("%s " % rep.get("task") if rep.get("task") else "", entry.get("id"),
                                                    ": %s" % words if words else ""))
            elif entry.get("result") == "note":
                notes += 1
        for line in rep.get("notes") or []:
            line = "%s: %s" % (rep.get("task"), line) if rep.get("task") else str(line)
            if line not in note_lines:
                note_lines.append(line)
    return {"checked": checked, "broken": broken, "fixed": fixed, "notes": max(notes, len(note_lines)),
            "note_lines": note_lines, "broken_lines": broken_lines}


# --------------------------------------------------------------------------- tests


def new_tests(diff):
    """How many tests a diff adds: added lines in test files that start a test."""
    count, current = 0, None
    for line in (diff or "").splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            current = name[2:] if name.startswith("b/") else name
            continue
        if line.startswith("+") and current and TEST_FILE.search(current) and TEST_LINE.search(line[1:]):
            count += 1
    return count


def parse_tests(output):
    """{"total", "passed", "failed"} from a test run's output, or None when no known summary is there.
    Knows unittest, pytest, jest and vitest, maven and gradle (JUnit), dotnet and cargo."""
    text = output or ""
    m = re.findall(r"Ran (\d+) tests?", text)
    if m:
        total = int(m[-1])
        bad = re.search(r"FAILED \(([^)]*)\)", text)
        failed = sum(int(x) for x in re.findall(r"(?:failures|errors)=(\d+)", bad.group(1))) if bad else 0
        return {"total": total, "passed": total - failed, "failed": failed}
    m = re.search(r"Tests:\s+(.*?)(\d+) total", text)  # jest
    if m:
        failed = int((re.search(r"(\d+) failed", m.group(1)) or [0, 0])[1])
        passed = int((re.search(r"(\d+) passed", m.group(1)) or [0, 0])[1])
        return {"total": int(m.group(2)), "passed": passed, "failed": failed}
    m = re.search(r"Tests\s+(.*?)\((\d+)\)", text)  # vitest: "Tests  1 failed | 9 passed (10)"
    if m and ("passed" in m.group(1) or "failed" in m.group(1)):
        failed = int((re.search(r"(\d+) failed", m.group(1)) or [0, 0])[1])
        passed = int((re.search(r"(\d+) passed", m.group(1)) or [0, 0])[1])
        return {"total": int(m.group(2)), "passed": passed, "failed": failed}
    m = re.findall(r"Tests run: (\d+), Failures: (\d+), Errors: (\d+)", text)  # maven: the last line is the total
    if m:
        total, f, e = (int(x) for x in m[-1])
        return {"total": total, "passed": total - f - e, "failed": f + e}
    m = re.search(r"Failed:\s*(\d+), Passed:\s*(\d+), Skipped:\s*(\d+), Total:\s*(\d+)", text)  # dotnet
    if m:
        return {"total": int(m.group(4)), "passed": int(m.group(2)), "failed": int(m.group(1))}
    m = re.findall(r"test result: \w+\. (\d+) passed; (\d+) failed", text)  # cargo
    if m:
        passed, failed = sum(int(a) for a, _ in m), sum(int(b) for _, b in m)
        return {"total": passed + failed, "passed": passed, "failed": failed}
    m = re.search(r"(\d+) tests? completed(?:, (\d+) failed)?", text)  # gradle
    if m:
        total, failed = int(m.group(1)), int(m.group(2) or 0)
        return {"total": total, "passed": total - failed, "failed": failed}
    passed = re.search(r"(\d+) passed", text)  # pytest
    failed = re.search(r"(\d+) failed", text)
    errors = re.search(r"(\d+) errors?\b", text)
    if passed or failed:
        p = int(passed.group(1)) if passed else 0
        f = (int(failed.group(1)) if failed else 0) + (int(errors.group(1)) if errors else 0)
        return {"total": p + f, "passed": p, "failed": f}
    return None


def run_command(command, cwd, timeout=TEST_TIMEOUT):
    """(ok, output) of one shell command in a folder."""
    try:
        out = subprocess.run(command, shell=True, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "Timed out after %d minutes." % (timeout // 60)
    except OSError as e:
        return False, "Could not run it: %s" % e
    return out.returncode == 0, (out.stdout or "") + (out.stderr or "")


def run_tests(command, cwd):
    """{"command", "ok", "total", "passed", "failed", "counted", "tail"} for one repo."""
    ok, output = run_command(command, cwd)
    counts = parse_tests(output)
    rec = {"command": command, "ok": ok, "counted": counts is not None,
           "tail": "\n".join(output.strip().splitlines()[-(5 if ok else 40):])}
    if counts:
        rec.update(counts)
        if not ok and not counts["failed"]:
            rec["failed"] = None  # the run failed, but not on a counted test (a build error, for example)
    else:
        rec.update(total=None, passed=None, failed=0 if ok else None)
    return rec


def tests_numbers(per_repo):
    """The tests part of the proof data from {repo: {"new", "total", "passed", "failed", ...}}.
    A sum is None when no repo gave that number."""
    out, repos = {}, {}
    for name, r in per_repo.items():
        repos[name] = {k: r.get(k) for k in ("new", "total", "passed", "failed")}
    for k in ("new", "total", "passed", "failed"):
        known = [r[k] for r in repos.values() if isinstance(r.get(k), int)]
        out[k] = sum(known) if known else (0 if k == "new" else None)
    out["repos"] = repos
    return out


# --------------------------------------------------------------------------- git


def git(path, *args):
    try:
        out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", str(e)
    return out.returncode, out.stdout or "", (out.stderr or "").strip()


def ref_exists(path, ref):
    return git(path, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0] == 0


def current_branch(path):
    code, out, _ = git(path, "rev-parse", "--abbrev-ref", "HEAD")
    return out.strip() if code == 0 else None


def branch_diff(path, base, branch):
    """(stat, diff) of branch against base, from where they split. Raises ValueError when a ref is missing."""
    for ref in (base, "origin/%s" % base):
        if ref_exists(path, ref):
            base = ref
            break
    else:
        raise ValueError("the base branch %s is not in %s" % (base, path))
    if not ref_exists(path, branch):
        raise ValueError("the branch %s is not in %s" % (branch, path))
    stat = git(path, "diff", "--stat", "--no-color", "%s...%s" % (base, branch))[1]
    diff = git(path, "diff", "--no-color", "%s...%s" % (base, branch))[1]
    return stat, diff


def commit_style(path):
    """True when the repo's recent commits use conventional subjects (feat: ..., fix(x): ...)."""
    code, out, _ = git(path, "log", "-10", "--format=%s")
    subjects = [s for s in out.splitlines() if s.strip()] if code == 0 else []
    conv = sum(1 for s in subjects if re.match(r"^[a-z]+(\([^)]*\))?!?: \S", s))
    return bool(subjects) and conv * 2 >= len(subjects)


# --------------------------------------------------------------------------- words


def _tests_line(t, ran=True):
    if not ran:
        return "%s new. The suite was not run." % (t.get("new") or 0)
    parts = ["%s new" % (t.get("new") or 0)]
    if t.get("total") is not None:
        parts.append("%d in all" % t["total"])
    if t.get("failed") == 0 and t.get("total") is not None:
        result = "all pass"
    elif t.get("failed") == 0:
        result = "the suite passes (the count was not in its output)"
    elif t.get("failed"):
        result = "%s fail" % t["failed"]
    else:
        result = "the suite failed"
    return "%s, %s." % (", ".join(parts), result)


def _rules_line(r):
    if not r.get("checked"):
        return "no review report yet, so no rule was checked."
    text = "%d checked, %s" % (r["checked"], "none broken" if not r.get("broken") else "%d broken (%s)" % (
        r["broken"], "; ".join(r.get("broken_lines") or []) or "see the review reports"))
    if r.get("fixed"):
        text += ", %d fixed in review" % r["fixed"]
    if r.get("notes"):
        text += ", %s" % _plural(r["notes"], "note")
    return text + "."


def _match_line(m):
    if m is None:
        return "switched off (proof.spec_match is false)."
    text = "%d built, %d partly, %d missing" % (m.get("built", 0), m.get("partly", 0), m.get("missing", 0))
    if (m.get("rounds") or 0) > 1:
        text += " (after one extra build round)"
    return text + "."


def section(data):
    """The short "Proof" part of the PR text, from the proof data."""
    tests = data.get("tests") or {}
    lines = ["### Proof", "",
             "- Tests: %s" % _tests_line(tests, data.get("tests_ran", True)),
             "- Rules: %s" % _rules_line(data.get("rules") or {}),
             "- Spec match: %s" % _match_line(data.get("spec_match"))]
    left = data.get("not_proved") or []
    landed = [x for x in data.get("landed") or [] if isinstance(x, dict)]
    head = "Not proved when the PR opened" if landed else "Not proved"
    if left:
        lines.append("- %s:" % head)
        lines += ["  - %s" % x for x in left]
    else:
        lines.append("- %s: nothing." % head)
    if landed:  # fixes land pushed after the proof: the list above may be done by now (trial 1, issue 26)
        lines.append("- Fixed while landing:")
        lines += ["  - %s on %s: %s" % (x.get("commit"), x.get("pr"), x.get("what")) for x in landed]
    return "\n".join(lines) + "\n"


PROOF_PART = re.compile(r"(?ms)^### Proof\n.*?(?=^#{1,3} |^<!--|\Z)")


def note_landed(feature, pr, commit, what):
    """Land pushed a fix after the proof: keep it in the proof data and write the Proof part again.
    Returns the new Proof part, or None when the feature has no finished proof."""
    data = load(feature)
    if not data or data.get("state") != "done":
        return None
    data.setdefault("landed", [])
    if not any(x.get("commit") == commit for x in data["landed"] if isinstance(x, dict)):
        data["landed"].append({"pr": pr, "commit": commit, "what": " ".join(str(what or "").split())[:200]})
    data["pr_section"] = section(data)
    save(feature, data)
    return data["pr_section"]


def with_section(body, part):
    """The PR text with its Proof part replaced (or added at the end)."""
    body = str(body or "")
    if PROOF_PART.search(body):
        return PROOF_PART.sub(lambda m: part.rstrip("\n") + "\n\n", body, count=1).rstrip("\n") + "\n"
    return body.rstrip("\n") + "\n\n" + part


def pr_section(feature):
    """The "Proof" part for the PR text, or None when the proof is not done yet."""
    data = load(feature)
    if not data or data.get("state") != "done":
        return None
    return data.get("pr_section") or section(data)


def render(title, data, items=None):
    """proof.md: the proof for people, in plain English."""
    tests = data.get("tests") or {}
    rules = data.get("rules") or {}
    match = data.get("spec_match")
    left = data.get("not_proved") or []
    if left:
        result = "%s not proved. Read them before you merge." % _plural(len(left), "thing")
    elif tests.get("failed"):
        result = "tests fail. Fix them before the PR is ready."
    else:
        result = "everything in the spec is built, and the checks pass."
    lines = ["# Proof · %s" % title, "",
             "_Written by chopchop on %s. Run the check skill (`--proof`) again after a change._" % data.get("updated", now())[:10],
             "",
             plain.summary_block([
                 ("What", "what was proved before the PR opens."),
                 ("Result", result),
                 ("Tests", _tests_line(tests, data.get("tests_ran", True))),
                 ("Rules", _rules_line(rules)),
                 ("Spec match", _match_line(match))]),
             "## Tests", ""]
    repos = tests.get("repos") or {}
    if repos:
        lines += ["| Repo | New | In all | Pass | Fail |", "| --- | --- | --- | --- | --- |"]
        for name, r in repos.items():
            lines.append("| %s | %s | %s | %s | %s |" % (name, *(("-" if r.get(k) is None else r[k])
                                                               for k in ("new", "total", "passed", "failed"))))
        lines.append("")
    else:
        lines += ["No repo was tested.", ""]
    if not data.get("tests_ran", True):
        lines += ["The test suites were not run for this proof.", ""]
    lines += ["New tests are counted in the diff. The rest comes from the output of each repo's test command.", "",
              "## Rules", "", _rules_line(rules)[0].upper() + _rules_line(rules)[1:], ""]
    for n in rules.get("note_lines") or []:
        lines.append("- Note: %s" % n)
    if rules.get("note_lines"):
        lines.append("")
    lines += ["## Spec match", ""]
    if match is None:
        lines += ["Switched off in chopchop.yaml (`proof.spec_match: false`).", ""]
    else:
        lines += [_match_line(match)[0].upper() + _match_line(match)[1:], ""]
        texts = {i["id"]: i.get("text") for i in items or []}
        if match.get("items"):
            lines += ["| Item | Kind | Result | Where | Note |", "| --- | --- | --- | --- | --- |"]
            for x in match["items"]:
                lines.append("| %s | %s | %s | %s | %s |" % (
                    x["id"], x["kind"], x["result"] if x["result"] == "built" else "**%s**" % x["result"],
                    "`%s`" % x["where"] if x.get("where") else "-",
                    (x.get("note") or texts.get(x["id"]) or "").replace("|", "\\|").replace("\n", " ")))
            lines.append("")
    lines += ["## Not proved", ""]
    lines += ["- %s" % x for x in left] or ["Nothing. Every item was proved."]
    lines.append("")
    return "\n".join(lines)
