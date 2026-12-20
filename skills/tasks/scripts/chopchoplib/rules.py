"""Review rules: the base review that always runs, and the team's rules by file.

The base review ships with chopchop: 18 numbered checks (B1 to B18) for any language. The
team's rules live in _chopchop/rules/:

  rules/all.yaml        rules for every repo, plus `skip` globs and `base: {off: [B18]}`
  rules/<repo>.yaml     rules for one repo
  rules/learned.yaml    rules chopchop learned, each with `repo` (optional) and `from`
  <repo>/.chopchop/rules.yaml   rules a repo carries itself

A script matches the changed files to the rules. The model never picks which rules apply.
Each rule has a stable id: `<file>:R<n>`, n counted from 1 in file order, or `id: R7` to keep
an id when rules above it are removed. `<file>` is all, the repo name, learned, or
`<repo>.local` for the repo's own file.

Globs are matched against repo-relative paths: `*` is any text inside one folder, `**` crosses
folders (`**/` may match no folder at all), `?` is one letter, `{a,b}` is a or b. A glob with
no `/` matches the file name in any folder, like `.gitignore` does. Case does not matter
(`*mapper*.xml` finds `UserMapper.xml`).

Standard library only. CONTRACTS.md section 5.2 has the shapes.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from . import config as configlib
from . import layout

LEVELS = ("must", "should")
RULE_KEYS = ("id", "for", "rule", "level", "from", "repo", "never")
FILE_KEYS = ("rules", "skip", "base")
ID_RE = re.compile(r"^R[1-9]\d*$")
BASE_ID_RE = re.compile(r"^B([1-9]\d*)$")
REPEAT_AT = 3  # the same rule broken in this many tasks of one feature is a lesson candidate

# The rules/all.yaml init writes for a new workspace.
STARTER_RULES = """# rules/all.yaml: your team's rules for every repo.
# chopchop's own base review (B1 to B18) always runs too. These add to it.
# A rule for one repo goes in rules/<repo>.yaml. See docs/factory/PLAN.md section 7.

rules: []
#  - for: "**/*"                 # a glob. ** crosses folders. {a,b} is allowed
#    rule: No secrets, keys or passwords in code.
#    level: must                 # must (the default) blocks the commit. should is a note in the PR

skip: []                         # files never reviewed, like "**/generated/**"

base:
  "off": []                      # switch off one base check by its id, like B18. In quotes: a bare off is false in YAML
"""

BASE = [
    ("B1", "Does it work", "It does what the task says."),
    ("B2", "Does it work", "Empty, zero, huge and missing values are handled."),
    ("B3", "Does it work", "Errors are handled, not hidden."),
    ("B4", "Does it work", "A second click, a retry, or two things at once do no harm."),
    ("B5", "Is it safe", "No secrets in code or logs."),
    ("B6", "Is it safe", "Input is checked where it comes in."),
    ("B7", "Is it safe", "Who may call it is checked."),
    ("B8", "Is it safe", "No injection (SQL, shell, HTML, paths)."),
    ("B9", "Is it safe", "Personal data stays out of logs."),
    ("B10", "Data", "A data change can run twice, or be undone."),
    ("B11", "Data", "Nothing that worked is removed without saying so."),
    ("B12", "Tests", "Each test can fail and checks a real value."),
    ("B13", "Tests", "The failure cases are tested."),
    ("B14", "Fit", "It looks like the code next to it."),
    ("B15", "Fit", "No dead code, debug prints or leftovers."),
    ("B16", "Fit", "Only the task's files changed."),
    ("B17", "Promises", "A public API or event keeps its shape, or the change is called out."),
    ("B18", "Waste", "Nothing clearly wasteful, like a query inside a loop."),
]
BASE_IDS = [b[0] for b in BASE]


class RulesError(Exception):
    pass


def now():
    return datetime.now().isoformat(timespec="seconds")


def base():
    """The base review: [{"id": "B1", "group": "Does it work", "text": "..."}, ...]."""
    return [{"id": i, "group": g, "text": t} for i, g, t in BASE]


def base_text(bid):
    return next((t for i, _, t in BASE if i == bid), None)


def is_base_id(text):
    return str(text or "").strip().upper() in BASE_IDS


# --------------------------------------------------------------------------- globs


def _expand_braces(pattern):
    """'src/{a,b}/*.{js,ts}' -> four patterns. Nested braces work too."""
    m = re.search(r"\{([^{}]*)\}", pattern)
    if not m:
        return [pattern]
    out = []
    for part in m.group(1).split(","):
        out += _expand_braces(pattern[:m.start()] + part + pattern[m.end():])
    return out


def _to_regex(pattern):
    out, i, n = [], 0, len(pattern)
    while i < n:
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return "".join(out)


_CACHE = {}


def glob_regex(pattern):
    """The compiled regex of one glob (braces expanded)."""
    pattern = str(pattern).strip()
    if pattern not in _CACHE:
        parts = []
        for p in _expand_braces(pattern):
            p = p[2:] if p.startswith("./") else p
            p = p.lstrip("/")
            if "/" not in p:
                p = "**/" + p  # no folder in the glob: the file name in any folder
            parts.append(_to_regex(p))
        _CACHE[pattern] = re.compile("^(?:%s)$" % "|".join(parts), re.IGNORECASE)
    return _CACHE[pattern]


def clean_path(path):
    p = str(path).replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def glob_match(pattern, path):
    """True when the repo-relative path matches the glob (or one glob of a list)."""
    if isinstance(pattern, (list, tuple)):
        return any(glob_match(p, path) for p in pattern)
    return bool(glob_regex(pattern).match(clean_path(path)))


# --------------------------------------------------------------------------- rule files


class RuleSet:
    """The rules that apply to one repo. `rules` keeps file order: all, repo, learned, local."""

    def __init__(self, repo):
        self.repo = repo
        self.rules = []      # {"id", "source", "for", "rule", "level", "from"}
        self.skip = []       # {"glob", "source"}
        self.base_off = []   # base ids switched off in rules/all.yaml
        self.sources = []    # the rule files read, as shown in ids and messages
        self.problems = []   # broken files left out (load with strict=False)

    def as_dict(self):
        return {"repo": self.repo, "rules": [dict(r) for r in self.rules], "skip": [dict(s) for s in self.skip],
                "base_off": list(self.base_off), "sources": list(self.sources)}


def _read_yaml(path, label):
    text = path.read_text(encoding="utf-8")
    try:
        data = configlib.parse_yaml(text)
    except configlib.ConfigError as e:
        raise RulesError("%s: %s. Put globs in quotes, like for: \"**/*.java\"." % (label, e))
    except Exception as e:  # noqa: BLE001  PyYAML's own errors carry the line
        hint = " Put globs in quotes, like for: \"**/*.java\"." if "alias" in str(e) or "*" in str(e) else ""
        raise RulesError("%s is not valid YAML: %s.%s" % (label, " ".join(str(e).split()), hint))
    return text, data


def _off_list(base_block):
    """`base: {off: [B18]}`. A bare off is the boolean False in YAML, also as a key: accept both."""
    if not isinstance(base_block, dict):
        return None, base_block is not None
    if set(base_block) - {"off", False}:
        return None, True
    value = base_block.get("off", base_block.get(False))
    if value is None:
        return [], False
    if isinstance(value, str):
        value = [value]
    return value, not isinstance(value, list)


def parse_file(path, label, prefix, repo=None, allow_base=False, learned=False):
    """Read one rule file. Returns (rules, skip, base_off). Raises RulesError with every problem,
    each with the file, the line and how to fix it."""
    path = Path(path)
    text, data = _read_yaml(path, label)
    lines = configlib.key_lines(text)
    problems = []

    def err(key, message):
        no = lines.get(key)
        problems.append("%s%s: %s" % (label, " line %d" % no if no else "", message))

    if data is None:
        return [], [], []
    if not isinstance(data, dict):
        raise RulesError("%s: the file must be a map with `rules:` (and in all.yaml `skip:` and `base:`)." % label)
    for key in data:
        if key not in FILE_KEYS or (key == "base" and not allow_base):
            if key == "base":
                err(key, "`base:` goes in rules/all.yaml only. Move it there.")
            else:
                err(str(key), "unknown key %r. Use rules%s." % (key, ", skip or base" if allow_base else " or skip"))

    rules, used = [], {}
    items = data.get("rules")
    if items is None:
        items = []
    if not isinstance(items, list):
        err("rules", "`rules:` must be a list, each item starting with `- for:`.")
        items = []
    for n, item in enumerate(items, 1):
        key = "rules[%d]" % (n - 1)
        if not isinstance(item, dict):
            err(key, "rule %d must be a map with `for:` and `rule:`." % n)
            continue
        for k in item:
            if k not in RULE_KEYS:
                err("%s.%s" % (key, k), "rule %d has an unknown key %r. Use: %s." % (n, k, ", ".join(RULE_KEYS)))
        text_ = item.get("rule")
        if not isinstance(text_, str) or not text_.strip():
            err("%s.rule" % key if "rule" in item else key, "rule %d has no `rule:` text. Write what the code must do." % n)
            continue
        globs = item.get("for", "**/*")
        if isinstance(globs, str):
            globs_list = [globs]
        elif isinstance(globs, list) and globs and all(isinstance(g, str) and g.strip() for g in globs):
            globs_list = globs
        else:
            err("%s.for" % key, "rule %d: `for:` must be a glob in quotes, like \"**/*.java\", or a list of them." % n)
            continue
        bad = [g for g in globs_list if g.count("{") != g.count("}")]
        if bad:
            err("%s.for" % key, "rule %d: the glob %r has a { with no } (or the other way)." % (n, bad[0]))
            continue
        level = item.get("level", "must")
        level = "must" if level is None else str(level).strip().lower()
        if level not in LEVELS:
            err("%s.level" % key, "rule %d: level is %r. Use must (blocks the commit) or should (a note in the PR)."
                % (n, item.get("level")))
            continue
        rid = item.get("id")
        if rid is None:
            rid = "R%d" % n
        else:
            rid = str(rid).strip().upper()
            if not ID_RE.match(rid):
                err("%s.id" % key, "rule %d: id is %r. Use R and a number, like R7." % (n, item.get("id")))
                continue
        if rid in used:
            err("%s.id" % key if "id" in item else key, "rule %d has the id %s, like rule %d. Give one of them "
                "another id, like `id: R%d`." % (n, rid, used[rid], len(items) + 1))
            continue
        used[rid] = n
        owner = item.get("repo")
        if owner is not None and not isinstance(owner, str):
            err("%s.repo" % key, "rule %d: repo must be one repo name." % n)
            continue
        if owner and repo is not None and owner != repo:
            continue  # a learned rule for another repo
        never = item.get("never") or []
        if isinstance(never, str):
            never = [never]
        if not isinstance(never, list) or not all(isinstance(x, str) and x.strip() for x in never):
            err("%s.never" % key, "rule %d: `never:` is a list of names the code must not use, like "
                "[ClickException]." % n)
            continue
        frm = item.get("from")
        rules.append({"id": "%s:%s" % (prefix, rid), "source": label, "for": globs if isinstance(globs, str) else list(globs),
                      "rule": " ".join(text_.split()), "level": level, "from": str(frm) if frm else None,
                      "never": [x.strip() for x in never]})

    skip = data.get("skip") or []
    if isinstance(skip, str):
        skip = [skip]
    if not isinstance(skip, list) or not all(isinstance(s, str) and s.strip() for s in skip):
        err("skip", "`skip:` must be a list of globs in quotes, like - \"**/generated/**\".")
        skip = []

    off = []
    if allow_base and "base" in data:
        got, bad = _off_list(data.get("base"))
        if bad:
            err("base", "`base:` takes one key, off, with a list of base ids, like base: {off: [B18]}.")
        else:
            for i, b in enumerate(got or []):
                bid = str(b).strip().upper()
                if bid not in BASE_IDS:
                    err("base.off[%d]" % i if lines.get("base.off[%d]" % i) else "base",
                        "%r is not a base check. Use B1 to B18." % b)
                elif bid not in off:
                    off.append(bid)
    if problems:
        raise RulesError("\n".join(problems))
    return rules, [{"glob": s, "source": label} for s in skip], off


def repo_path_of(ws, repo):
    """The repo's folder from chopchop.yaml, or None."""
    try:
        cfg = configlib.load(ws, strict=False)
        return cfg.repo(repo).path
    except Exception:  # noqa: BLE001  no config, or a repo it does not list
        return None


def load(ws, repo, repo_path=None, strict=True):
    """The RuleSet for one repo. Raises RulesError("rules/all.yaml line 4: ...") on a broken file.
    strict=False: a broken file is left out and its problems are in rs.problems."""
    w = layout.workspace(ws)
    rs = RuleSet(repo)
    problems = []
    local = None
    if repo_path is None and repo:
        repo_path = repo_path_of(ws, repo)
    if repo_path is not None:
        local = Path(repo_path) / ".chopchop" / "rules.yaml"
    files = [(w.rules_all, "rules/all.yaml", "all", True, False)]
    if repo:
        files.append((w.rules_for(repo), "rules/%s.yaml" % repo, repo, False, False))
    files.append((w.rules_learned, "rules/learned.yaml", "learned", False, True))
    if local is not None and repo:
        files.append((local, "%s/.chopchop/rules.yaml" % repo, "%s.local" % repo, False, False))
    for path, label, prefix, allow_base, learned in files:
        if not Path(path).is_file():
            continue
        try:
            rules, skip, off = parse_file(path, label, prefix, repo=repo, allow_base=allow_base, learned=learned)
        except RulesError as e:
            problems.append(str(e))
            continue
        rs.sources.append(label)
        rs.rules += rules
        rs.skip += skip
        rs.base_off += [b for b in off if b not in rs.base_off]
    rs.problems = problems
    if problems and strict:
        raise RulesError("\n".join(problems))
    return rs


# --------------------------------------------------------------------------- matching


def match(ws, repo, files, repo_path=None, ruleset=None):
    """Which rules apply to these files. files: repo-relative paths. Returns the dict of CONTRACTS 5.2."""
    rs = ruleset if ruleset is not None else load(ws, repo, repo_path)
    paths = []
    for f in files:
        p = clean_path(f.get("path") if isinstance(f, dict) else f)
        if p and p not in paths:
            paths.append(p)
    skipped = [p for p in paths if any(glob_match(s["glob"], p) for s in rs.skip)]
    kept = [p for p in paths if p not in skipped]
    out = []
    for r in rs.rules:
        out.append(dict(r, files=[p for p in kept if glob_match(r["for"], p)]))
    return {"repo": repo, "rules": out, "base": [{"id": b, "on": b not in rs.base_off} for b in BASE_IDS],
            "skipped": skipped}


def matched(m):
    """The rules of a match that matched at least one file."""
    return [r for r in (m or {}).get("rules") or [] if r.get("files")]


def base_on(m):
    """Base ids that are on in a match (all of them when there is no match)."""
    if not m:
        return list(BASE_IDS)
    return [b["id"] for b in m.get("base") or [] if b.get("on")]


def rule_by_id(m, rid):
    return next((r for r in (m or {}).get("rules") or [] if r["id"] == rid), None)


def _for_text(r):
    g = r["for"]
    return ", ".join("`%s`" % x for x in g) if isinstance(g, list) else "`%s`" % g


def _files_text(files, limit=6):
    shown = ", ".join("`%s`" % f for f in files[:limit])
    return shown + (" and %d more" % (len(files) - limit) if len(files) > limit else "")


def brief_lines(m):
    """Markdown lines for the builder brief and the review pack: the team's rules that match the files."""
    rules = matched(m)
    lines = []
    if rules:
        lines += ["Each rule has an id. `must` rules block the commit. `should` rules are notes for the PR.", ""]
        for r in rules:
            lines.append("- **%s** (%s, %s): %s Files: %s." % (r["id"], r["level"], _for_text(r), r["rule"].rstrip(".") + ".",
                                                               _files_text(r["files"])))
            if r.get("never"):
                lines.append("  Never use: %s" % ", ".join("`%s`" % x for x in r["never"]))
            if r.get("from"):
                lines.append("  Learned from: %s" % r["from"])
    else:
        lines.append("- No team rule matches these files.")
    if (m or {}).get("skipped"):
        lines += ["", "Never reviewed (`skip`): %s." % _files_text(m["skipped"])]
    return lines


def writer_brief(ws, cfg, path):
    """The team's rules of every repo and the policy documents, for the design and spec writers (trial 2,
    row 7: a spec pinned what a `must` rule forbids). Writes the file at path; returns (path, number of rules)."""
    lines = ["# Team rules and policies for this feature", "",
             "The design and the spec follow these. A `must` rule is never broken by a decision, a contract or a",
             "sketch. When the code or the style file says otherwise, the team rule wins: say so.", ""]
    count = 0
    repos = cfg.repos() if cfg.repos_listed() else {}
    for name, repo in repos.items():
        try:
            rs = load(ws, name, repo.path, strict=False)
        except Exception:  # noqa: BLE001  a broken rules file is reported by the review, not here
            continue
        lines += ["## %s" % name, ""]
        if not rs.rules:
            lines += ["- No team rule.", ""]
            continue
        for r in rs.rules:
            count += 1
            lines.append("- **%s** (%s, %s): %s" % (r["id"], r["level"], _for_text(r), r["rule"]))
            if r.get("never"):
                lines.append("  Never use: %s" % ", ".join("`%s`" % x for x in r["never"]))
        lines.append("")
    policies = cfg.review_policy()
    lines += ["## Policy documents", ""] + (["- `%s`" % x for x in policies] or ["- None."])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path), count


def never_problems(ws, repo, files, text, repo_path=None):
    """Lines of a document that use a name a matching rule says never to use: [(rule id, name, line no)]."""
    try:
        m = match(ws, repo, files, repo_path)
    except RulesError:
        return []
    out = []
    lines = str(text or "").splitlines()
    for r in matched(m):
        for name in r.get("never") or []:
            rx = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(name))
            for n, line in enumerate(lines, 1):
                if rx.search(line):
                    out.append((r["id"], name, n))
    return out


def base_lines(m=None):
    """Markdown lines: the base checks that are on, and the ones switched off."""
    on = set(base_on(m))
    lines, group = [], None
    for i, g, t in BASE:
        if i not in on:
            continue
        if g != group:
            lines.append("- %s:" % g)
            group = g
        lines.append("  - **%s** %s" % (i, t))
    off = [i for i in BASE_IDS if i not in on]
    if off:
        lines += ["", "Switched off in rules/all.yaml: %s. Do not raise them." % ", ".join(off)]
    return lines


# --------------------------------------------------------------------------- extra reviewers


def reviewers_for(reviewers, repo, files):
    """The extra reviewers (cfg.reviewers()) that review this change: their `repos` hold the repo
    (or say nothing) and one of their `for` globs matches a file (or they say nothing)."""
    paths = [clean_path(f.get("path") if isinstance(f, dict) else f) for f in files]
    out = []
    for r in reviewers or []:
        if r.get("repos") and repo not in r["repos"]:
            continue
        globs = r.get("for") or []
        hit = [p for p in paths if glob_match(globs, p)] if globs else list(paths)
        if globs and not hit:
            continue
        out.append(dict(r, files=hit))
    return out


# --------------------------------------------------------------------------- the review setup


def context(ws, repo, files, repo_path=None, touches=None):
    """Everything about rules a builder or a reviewer needs, without failing.

    files: the changed files. touches: a task's planned files and globs, for the builder's brief
    (a glob shows as itself in the rule's files). Returns {"match", "policy", "knowledge",
    "reviewers", "lessons", "agent", "problems"}. A broken rule file or config is a problem line,
    never an exception: the review still runs on the base checks."""
    out = {"match": None, "policy": [], "knowledge": [], "reviewers": [], "lessons": "off", "problems": [],
           "agent": {"model": None, "effort": None}}
    cfg = None
    if ws is not None:
        try:
            cfg = configlib.load(ws, strict=False)
        except Exception as e:  # noqa: BLE001  no config: the base review only
            out["problems"].append(str(e))
    if cfg is not None:
        if repo_path is None:
            try:
                repo_path = cfg.repo(repo).path
            except Exception:  # noqa: BLE001
                repo_path = None
        out["policy"] = cfg.review_policy()
        try:
            out["knowledge"] = cfg.knowledge(repo)
        except Exception:  # noqa: BLE001  a repo the config does not list
            out["knowledge"] = cfg.knowledge()
        out["lessons"] = cfg.lessons()
        out["agent"] = cfg.agent("code-reviewer", repo)
    rs = RuleSet(repo)
    if ws is not None:
        rs = load(ws, repo, repo_path, strict=False)
        out["problems"] += rs.problems
    origin = {}
    if touches is not None:  # before the build: the task's planned files, and a probe for a glob
        files = list(files) + [f for f in files_for(repo_path, touches) if f not in files]
        origin = probes(touches, [r["for"] for r in rs.rules])
        files += [p for p in origin if p not in files]
    out["match"] = match(ws, repo, files, ruleset=rs)
    if origin:
        for r in out["match"]["rules"]:
            r["files"] = _unique(origin.get(f, f) for f in r["files"])
        out["match"]["skipped"] = _unique(origin.get(f, f) for f in out["match"]["skipped"])
    if cfg is not None:
        out["reviewers"] = reviewers_for(cfg.reviewers(), repo, files)
        for r in out["reviewers"]:
            r["files"] = _unique(origin.get(f, f) for f in r["files"])
    return out


def _unique(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def _concrete(glob):
    """One path a glob matches: braces take their first choice, wildcards become x."""
    g = _expand_braces(glob)[0]
    g = g.replace("**/", "").replace("**", "x").replace("*", "x").replace("?", "x")
    return clean_path(g) or "x"


def probes(touches, rule_globs):
    """{probe path: touch glob}. A task's touches may be globs for files that do not exist yet.
    A probe is a path the touch glob matches, once as it is (src/api/** -> src/api/x) and once
    with the file name of each rule glob (src/api/x.java for **/*.java), so a rule for those
    files shows up in the brief before the files are written."""
    out = {}
    names = []
    for g in rule_globs:
        for one in (g if isinstance(g, list) else [g]):
            for e in _expand_braces(str(one)):
                last = e.rstrip("/").split("/")[-1]
                if last and last not in ("**", "*"):
                    names.append(_concrete(last))
    for t in touches or []:
        t = clean_path(t)
        if not any(c in t for c in "*?{"):
            continue
        for alt in _expand_braces(t):
            base = _concrete(alt)
            out.setdefault(base, t)
            last = alt.split("/")[-1]
            if any(c in last for c in "*?"):
                folder = base.rsplit("/", 1)[0] if "/" in base else ""
                for n in names:
                    p = "%s/%s" % (folder, n) if folder else n
                    if glob_match(alt, p):
                        out.setdefault(p, t)
    return out


def files_for(repo_path, touches, limit=400):
    """The repo files a task's `touches` name: a plain path as it is, a glob as the tracked files
    it matches (at most `limit`). For the builder's brief, before any file is written."""
    out = []
    globs = []
    for t in touches or []:
        t = clean_path(t)
        if not t:
            continue
        if any(c in t for c in "*?{"):
            globs.append(t)
        elif t not in out:
            out.append(t)
    if globs and repo_path is not None:
        import subprocess
        try:
            res = subprocess.run(["git", "ls-files"], cwd=str(repo_path), capture_output=True, text=True, timeout=60)
            tracked = res.stdout.splitlines() if res.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            tracked = []
        for f in tracked:
            if len(out) >= limit:
                break
            if f not in out and any(glob_match(g, f) for g in globs):
                out.append(f)
    return out


def match_empty(repo, files):
    return match(None, repo, files, ruleset=RuleSet(repo))


# --------------------------------------------------------------------------- the PR text


def pr_notes(reports):
    """The broken `should` rules of review reports (CONTRACTS 5.3), as lines for the PR text.
    reports: dicts, or paths of report files."""
    out = []
    for r in reports or []:
        if not isinstance(r, dict):
            try:
                r = json.loads(Path(r).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        task = r.get("task")
        for n in r.get("notes") or []:
            line = "%s: %s" % (task, n) if task else str(n)
            if line not in out:
                out.append(line)
    return out


# --------------------------------------------------------------------------- lesson candidates


def repeat_findings(reports, at=REPEAT_AT):
    """[(repo, rule id, [task ids])]: a base or rule id broken in `at` or more tasks."""
    seen = {}
    for r in reports:
        broken = {x["id"] for x in (r.get("rules") or []) + (r.get("base") or []) if x.get("result") == "broken"}
        for rid in broken:
            seen.setdefault((r.get("repo"), rid), []).append(r.get("task"))
    return [(repo, rid, sorted(set(tasks))) for (repo, rid), tasks in sorted(seen.items(), key=lambda kv: (str(kv[0][0]), kv[0][1]))
            if len(set(tasks)) >= at]


def write_repeat_candidates(ws, feature_dir, lessons="ask", at=REPEAT_AT):
    """Write a `repeat_finding` lesson candidate (CONTRACTS 5.5) for each base or rule id broken in
    `at` or more tasks of this feature. Once per feature and id. Nothing when lessons is off.
    Returns the files written."""
    if lessons == "off" or ws is None:
        return []
    w = layout.workspace(ws)
    fl = layout.feature(feature_dir)
    reports = []
    if fl.reviews_dir.is_dir():
        for f in sorted(fl.reviews_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("task"):
                reports.append(data)
    found = repeat_findings(reports, at)
    if not found:
        return []
    inbox = w.lessons_inbox
    have = set()
    if inbox.is_dir():
        for f in inbox.glob("*.json"):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if c.get("feature") == fl.name and c.get("signal") == "repeat_finding":
                have.add((c.get("source") or {}).get("ref"))
    number = (layout.FOLDER_RE.match(fl.name).group(1) if layout.FOLDER_RE.match(fl.name) else "000")
    stamp = datetime.now()
    written, k = [], 0
    for repo, rid, tasks in found:
        ref = "%s:%s:%s" % (fl.name, repo, rid)
        if ref in have:
            continue
        k += 1
        cid = "%s-%s-%d" % (stamp.strftime("%Y%m%d-%H%M%S"), number, k)
        while (inbox / ("%s.json" % cid)).exists():
            k += 1
            cid = "%s-%s-%d" % (stamp.strftime("%Y%m%d-%H%M%S"), number, k)
        what = base_text(rid) if is_base_id(rid) else rid
        text = ("%s was broken in %d tasks of %s (%s): %s Say how this repo does it right, so the builder gets it "
                "right the first time." % (rid, len(tasks), fl.name, ", ".join(tasks), what if is_base_id(rid) else "the team rule %s." % rid))
        cand = {"version": 1, "id": cid, "created": stamp.isoformat(timespec="seconds"), "feature": fl.name,
                "signal": "repeat_finding",
                "source": {"kind": "review", "ref": ref, "url": None,
                           "text": "%s broken in %s." % (rid, ", ".join(tasks))},
                "proposal": {"lands_in": "notes/%s.md" % repo if repo else "notes/learned.md", "repo": repo,
                             "for": None, "rule": None, "text": text},
                "state": "candidate", "why": None, "decided_by": None, "decided": None}
        inbox.mkdir(parents=True, exist_ok=True)
        path = inbox / ("%s.json" % cid)
        path.write_text(json.dumps(cand, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(path)
    return written
