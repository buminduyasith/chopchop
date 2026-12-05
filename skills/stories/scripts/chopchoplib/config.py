"""Find the _chopchop workspace and load chopchop.yaml.

load_config() returns the raw map (older code). load() returns a Config: one normalized view of
the old shape (team, base_branch, repos with style, guidelines, agents with max/model/effort,
auto, branches) and the new shape (project, repos, lines, review, proof, land, learning, agents,
limits). New code asks the Config, never the raw keys. A wrong key or value in the new shape is
a ConfigError that names the line and says how to fix it.

Uses PyYAML when it is installed. Otherwise falls back to a small parser that
handles the subset chopchop.yaml uses: nested maps, lists, quoted strings,
numbers, booleans, null and comments.
"""

import os
import re
import subprocess
from pathlib import Path

WORKSPACE_DIR = "_chopchop"
CONFIG_FILE = "chopchop.yaml"


class ConfigError(Exception):
    pass


# --------------------------------------------------------------------------- workspace


def find_workspace(explicit=None, start=None):
    """Return the _chopchop folder path. It may not exist yet.

    Order: explicit path, CHOPCHOP_HOME, then a walk up from `start` (default: the current folder).
    A workspace inside the git root is always used. One ABOVE the git root (a folder that holds
    several repos) is used only when this repo is listed under `repos:` in its chopchop.yaml.
    Otherwise it is ignored and the answer is <git root>/_chopchop, so the skills say "Run init first".
    """
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("CHOPCHOP_HOME")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(start).resolve() if start else Path.cwd().resolve()
    top = git_toplevel(here)
    top = top.resolve() if top else None
    for folder in [here] + list(here.parents):
        ws = folder / WORKSPACE_DIR
        if not (ws / CONFIG_FILE).is_file():
            continue
        above = top is not None and folder in top.parents
        if not above or repo_is_listed(ws, top):
            return ws
    return (top or here) / WORKSPACE_DIR


def repo_is_listed(ws, repo):
    """True when chopchop.yaml in `ws` lists `repo` under repos:. A broken config counts as no."""
    try:
        data = parse_yaml((Path(ws) / CONFIG_FILE).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        data = expand_env(data, [])
        repos = data.get("repos")
        if isinstance(repos, dict):
            entries = list(repos.values())
        elif isinstance(repos, list):
            entries = repos
        else:
            return False
        want = Path(repo).resolve()
        # new shape: paths are relative to the config file; old shape: to the folder that holds _chopchop/
        base = Path(ws) if any(k in data for k in NEW_KEYS) else Path(ws).parent
        for entry in entries:
            path = entry.get("path") if isinstance(entry, dict) else entry
            path = Path(str(path or ".")).expanduser()
            if not path.is_absolute():
                path = base / path
            if path.resolve() == want:
                return True
    except Exception:  # a broken parent config must never stop the skills
        return False
    return False


def git_toplevel(path):
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(path),
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def exclude_workspace(ws):
    """Keep _chopchop/ out of git without a commit: add it to .git/info/exclude (local only).

    Returns (file_changed, already_ignored). Nothing is done when the workspace is not directly
    inside a git repo. The line is not added when .gitignore or the exclude file already has it."""
    ws = Path(ws)
    top = git_toplevel(ws.parent)
    if not top or ws.name != WORKSPACE_DIR or ws.parent.resolve() != top.resolve():
        return None, False
    pattern = re.compile(r"(?m)^/?_chopchop/?\s*$")
    gi = top / ".gitignore"
    if gi.is_file() and pattern.search(gi.read_text(encoding="utf-8")):
        return None, True
    try:
        out = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=str(top),
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, False
    if out.returncode != 0 or not out.stdout.strip():
        return None, False
    exclude = Path(out.stdout.strip())
    if not exclude.is_absolute():
        exclude = top / exclude
    current = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    if pattern.search(current):
        return None, True
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as fh:
        fh.write(("" if current.endswith("\n") or not current else "\n")
                 + "# chopchop workspace (local, never committed)\n_chopchop/\n")
    return str(exclude), False


def load_config(workspace):
    path = Path(workspace) / CONFIG_FILE
    if not path.is_file():
        raise ConfigError(
            "No %s found in %s. Run init first." % (CONFIG_FILE, workspace))
    data = parse_yaml(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError("%s must be a map at the top level." % path)
    missing = []
    data = expand_env(data, missing)
    data["_missing_env"] = sorted(set(missing))
    data["_path"] = str(path)
    return data


# --------------------------------------------------------------------------- env vars

_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand_env(value, missing):
    if isinstance(value, dict):
        return {k: expand_env(v, missing) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v, missing) for v in value]
    if isinstance(value, str):
        def sub(m):
            name, default = m.group(1), m.group(2)
            if name in os.environ and os.environ[name] != "":
                return os.environ[name]
            if default is not None:
                return default
            missing.append(name)
            return ""
        return _ENV.sub(sub, value)
    return value


# --------------------------------------------------------------------------- yaml


def parse_yaml(text):
    try:
        import yaml  # type: ignore
    except ImportError:
        return mini_yaml(text)
    return yaml.safe_load(text)


def mini_yaml(text):
    lines = []
    for raw in text.splitlines():
        stripped = _strip_comment(raw).rstrip()
        if not stripped.strip() or stripped.strip() == "---":
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append((indent, stripped.strip()))
    if not lines:
        return {}
    value, _ = _parse_block(lines, 0, lines[0][0])
    return value


def _parse_block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return _parse_list(lines, i, indent)
    return _parse_map(lines, i, indent)


def _parse_map(lines, i, indent):
    out = {}
    while i < len(lines):
        ind, content = lines[i]
        if ind < indent:
            break
        if ind > indent:
            raise ConfigError("Bad indentation near: %s" % content)
        key, rest = _split_key(content)
        i += 1
        if rest == "":
            if i < len(lines) and (lines[i][0] > ind or (lines[i][0] == ind and lines[i][1].startswith("- "))):
                out[key], i = _parse_block(lines, i, lines[i][0])
            else:
                out[key] = None
        else:
            out[key] = _scalar(rest)
    return out, i


def _parse_list(lines, i, indent):
    out = []
    while i < len(lines):
        ind, content = lines[i]
        if ind < indent or not (content.startswith("- ") or content == "-"):
            break
        item = content[2:].strip() if content != "-" else ""
        i += 1
        if item == "":
            if i < len(lines) and lines[i][0] > ind:
                value, i = _parse_block(lines, i, lines[i][0])
                out.append(value)
            else:
                out.append(None)
        elif _looks_like_pair(item):
            # "- key: value" starts a map inside the list
            child_indent = ind + 2
            sub = [(child_indent, item)]
            while i < len(lines) and lines[i][0] >= child_indent:
                sub.append(lines[i])
                i += 1
            value, _ = _parse_map(sub, 0, child_indent)
            out.append(value)
        else:
            out.append(_scalar(item))
    return out, i


def _looks_like_pair(item):
    if item[:1] in "\"'[{":
        return False
    return bool(re.match(r"^[^:]+:(\s|$)", item))


def _split_key(content):
    m = re.match(r"""^("[^"]*"|'[^']*'|[^:]+?)\s*:(?:\s+(.*))?$""", content)
    if not m:
        raise ConfigError("Expected 'key: value' but got: %s" % content)
    key = m.group(1)
    if key[:1] in "\"'":
        key = key[1:-1]
    return key, (m.group(2) or "").strip()


def _strip_comment(line):
    quote = None
    for idx, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1] in " \t"):
            return line[:idx]
    return line


def _scalar(text):
    text = text.strip()
    if text[:1] == '"' and text[-1:] == '"' and len(text) >= 2:
        return bytes(text[1:-1], "utf-8").decode("unicode_escape")
    if text[:1] == "'" and text[-1:] == "'" and len(text) >= 2:
        return text[1:-1].replace("''", "'")
    if text[:1] == "[" and text[-1:] == "]":
        inner = text[1:-1].strip()
        return [_scalar(p) for p in _split_flow(inner)] if inner else []
    if text[:1] == "{" and text[-1:] == "}":
        inner = text[1:-1].strip()
        out = {}
        for part in _split_flow(inner) if inner else []:
            k, v = _split_key(part)
            out[k] = _scalar(v) if v else None
        return out
    low = text.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    if re.match(r"^-?\d+$", text):
        return int(text)
    if re.match(r"^-?\d+\.\d+$", text):
        return float(text)
    return text


def _split_flow(text):
    parts, depth, quote, cur = [], 0, None, ""
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


# --------------------------------------------------------------------------- the normalized config
#
# Config is the one view of chopchop.yaml that new code reads. CONTRACTS.md lists every accessor.

NEW_KEYS = ("project", "lines", "review", "proof", "land", "learning", "limits")
OLD_HINTS = {"team": "project.name", "base_branch": "project.base_branch",
             "guidelines": "rules/all.yaml next to chopchop.yaml",
             "auto": "limits.fix_rounds and land.open_as", "comments": "land.ignore and land.keep"}
MODELS = ("inherit", "sonnet", "opus", "haiku", "fable")
EFFORTS = ("inherit", "low", "medium", "high", "xhigh", "max")
ROLES = ("analyst", "architect", "developer", "reviewer")
# Agent files and older role names, mapped to the four roles of the config.
ROLE_OF = {"groomer": "analyst", "explorer": "analyst", "retro": "analyst", "builder": "developer",
           "triager": "developer", "code-reviewer": "reviewer", "verifier": "reviewer"}
OWNERS = ("you", "lead", "agent", "none")
GATE_DOCS = ("scope", "design", "spec")
SIZES = ("small", "medium", "large")
TRACKERS = ("jira", "github", "linear", "azure", "none")
LINE_DEFAULTS = {
    "factory": {"questions": "ask", "gates": {"scope": "you", "design": "lead", "spec": "you"},
                "small_work_skips_lead": True, "stop_when": []},
    "dark": {"questions": "decide", "gates": {"scope": "none", "design": "agent", "spec": "agent"},
             "small_work_skips_lead": True, "stop_when": []},
}
PROOF_DEFAULTS = {"tests": "first", "spec_match": True, "model_check": "auto"}
LAND_DEFAULTS = {"pr_into": "base", "open_as": "draft", "fix_checks": True, "fix_reviews": True,
                 "replies": "all", "ignore": [], "keep": []}
AGENT_DEFAULT_NEW = {"model": "sonnet", "effort": "high"}
AGENT_DEFAULT_OLD = {"model": "inherit", "effort": "inherit"}
# name: (default, lowest, highest)
LIMITS = {"fix_rounds": (2, 1, 3), "check_tries": (3, 1, 10), "push_back": (1, 0, 3),
          "helpers_at_once": (3, 0, 20), "run_hours": (6, 1, 48)}
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
KNOWLEDGE_GUIDES = ("README.md", "CLAUDE.md", "AGENTS.md")


def _join(path, key):
    key = str(key)
    if not path:
        return key
    return path + key if key.startswith("[") else path + "." + key


def key_lines(text):
    """{"lines.factory.gates.scope": 12, "review.policy[0]": 40, ...}: the line of every key and list item."""
    out = {}
    stack = []  # (indent, path, is_item)
    count = {}
    for no, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).rstrip()
        body = line.strip()
        if not body or body == "---":
            continue
        indent = len(line) - len(line.lstrip(" "))
        if body.startswith("- ") or body == "-":
            while stack and (stack[-1][0] > indent or (stack[-1][0] == indent and stack[-1][2])):
                stack.pop()
            parent = stack[-1][1] if stack else ""
            idx = count.get(parent, 0)
            count[parent] = idx + 1
            path = _join(parent, "[%d]" % idx)
            out.setdefault(path, no)
            stack.append((indent, path, True))
            rest = body[1:].strip()
            if rest and _looks_like_pair(rest):
                m = re.match(r"""^("[^"]*"|'[^']*'|[^:]+?)\s*:(?:\s+(.*))?$""", rest)
                if m:
                    sub = _join(path, m.group(1).strip("\"'"))
                    out[sub] = no
                    stack.append((indent + 2, sub, False))
                    _flow_lines(out, sub, m.group(2) or "", no)
            continue
        m = re.match(r"""^("[^"]*"|'[^']*'|[^:]+?)\s*:(?:\s+(.*))?$""", body)
        if not m:
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = _join(stack[-1][1] if stack else "", m.group(1).strip("\"'"))
        out[path] = no
        stack.append((indent, path, False))
        _flow_lines(out, path, m.group(2) or "", no)
    return out


def _flow_lines(out, path, value, no):
    value = value.strip()
    if value[:1] == "{" and value[-1:] == "}":
        for part in _split_flow(value[1:-1].strip()):
            m = re.match(r"""^("[^"]*"|'[^']*'|[^:]+?)\s*:(?:\s+(.*))?$""", part)
            if m:
                sub = _join(path, m.group(1).strip("\"'"))
                out[sub] = no
                _flow_lines(out, sub, m.group(2) or "", no)
    elif value[:1] == "[" and value[-1:] == "]":
        for i, part in enumerate(_split_flow(value[1:-1].strip())):
            out[_join(path, "[%d]" % i)] = no
            _flow_lines(out, _join(path, "[%d]" % i), part, no)


class _Checker:
    """Checks values against the new shape. Each problem keeps its key path and line."""

    def __init__(self, lines):
        self.lines = lines
        self.problems = []  # (line or None, path, message)

    def line(self, path):
        while path:
            if path in self.lines:
                return self.lines[path]
            cut = max(path.rfind("."), path.rfind("["))
            path = path[:cut] if cut > 0 else ""
        return None

    def err(self, path, message):
        self.problems.append((self.line(path), path, message))

    def map(self, value, path, keys, example=None):
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.err(path, "%s must be a map%s." % (path, ", like %s" % example if example else ""))
            return {}
        if keys is not None:
            for k in value:
                if k not in keys:
                    self.err(_join(path, k), "%s is not a known key. Keys under %s: %s."
                             % (_join(path, k), path, ", ".join(keys)))
        return value

    def enum(self, value, path, allowed, default):
        if value is None:
            return default
        if value is False and "off" in allowed:  # YAML reads a bare off as false
            return "off"
        if isinstance(value, bool) or str(value) not in allowed:
            self.err(path, "%s is %r. Use one of: %s." % (path, value, ", ".join(allowed)))
            return default
        return str(value)

    def boolean(self, value, path, default):
        if value is None:
            return default
        if not isinstance(value, bool):
            self.err(path, "%s is %r. Use true or false." % (path, value))
            return default
        return value

    def integer(self, value, path, default, lo, hi):
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            self.err(path, "%s is %r. Use a whole number from %d to %d." % (path, value, lo, hi))
            return default
        return value

    def text(self, value, path, default=None):
        if value is None or value == "":
            return default
        if isinstance(value, (dict, list, bool)):
            self.err(path, "%s must be one value, like a name or a path (got %r)." % (path, value))
            return default
        return str(value)

    def texts(self, value, path):
        if value is None:
            return []
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            return [str(value)]
        if not isinstance(value, list):
            self.err(path, "%s must be a list, like [docs/one.md, docs/two/]." % path)
            return []
        out = []
        for i, item in enumerate(value):
            if isinstance(item, (dict, list, bool)) or item is None:
                self.err(_join(path, "[%d]" % i), "%s must be a path or a word (got %r)."
                         % (_join(path, "[%d]" % i), item))
            else:
                out.append(str(item))
        return out

    def agent(self, value, path):
        value = self.map(value, path, ("model", "effort"), "{model: opus, effort: high}")
        out = {}
        for key, allowed in (("model", MODELS), ("effort", EFFORTS)):
            if value.get(key) is not None:
                v = self.enum(value[key], _join(path, key), allowed, None)
                if v:
                    out[key] = v
        return out


class Repo:
    """One repo of the config. path is absolute. knowledge: absolute paths (listed ones always, found ones when they exist)."""

    def __init__(self, name, path, knowledge, checks, agents, listed, listed_knowledge=()):
        self.name, self.path, self.knowledge = name, path, knowledge
        self.checks, self.agents, self.listed = checks, agents, listed
        self.listed_knowledge = list(listed_knowledge)  # as written in chopchop.yaml (old shape: style)

    def __repr__(self):
        return "Repo(%s, %s)" % (self.name, self.path)

    def as_dict(self):
        return {"name": self.name, "path": str(self.path), "knowledge": list(self.knowledge),
                "listed_knowledge": list(self.listed_knowledge),
                "checks": dict(self.checks), "agents": dict(self.agents)}


class Config:
    """The normalized chopchop.yaml. Build it with load(ws)."""

    def __init__(self, workspace, raw, text=""):
        # every path it gives is absolute, whatever path it was given (symlinks are kept as given)
        self.workspace = Path(os.path.abspath(os.path.expanduser(str(workspace))))
        self.path = self.workspace / CONFIG_FILE
        self.raw = raw
        self.missing_env = list(raw.get("_missing_env") or [])
        self.warnings = []
        self.shape = "new" if any(k in raw for k in NEW_KEYS) else "old"
        self._check = _Checker(key_lines(text))
        self.data = self._new(raw) if self.shape == "new" else self._old(raw)
        for name in self.missing_env:
            self.warnings.append("The environment variable %s is not set." % name)

    # ------------------------------------------------------------------ problems

    @property
    def errors(self):
        """Every problem as one line: "chopchop.yaml line 12: ... How to fix it."."""
        out = []
        for line, _path, message in sorted(self._check.problems, key=lambda x: (x[0] is None, x[0] or 0)):
            where = "%s line %d" % (CONFIG_FILE, line) if line else CONFIG_FILE
            out.append("%s: %s" % (where, message))
        return out

    def problems(self):
        """[{"line", "key", "message"}] for scripts that show them one by one."""
        return [{"line": l, "key": p, "message": m} for l, p, m in self._check.problems]

    # ------------------------------------------------------------------ reading the new shape

    def _new(self, raw):
        c = self._check
        top = ("project", "repos", "lines", "review", "proof", "land", "learning", "agents", "limits",
               "branches", "dashboard")
        for key in raw:
            if key.startswith("_") or key in top:
                continue
            if key in OLD_HINTS:
                c.err(key, "%s is a key of the old config. In the new shape use %s." % (key, OLD_HINTS[key]))
            else:
                c.err(key, "%s is not a known key. Top keys: %s." % (key, ", ".join(top)))

        p = c.map(raw.get("project"), "project",
                  ("name", "base_branch", "tracker", "update_tracker", "knowledge"))
        if "project" not in raw:
            c.err("project", "project is missing. Add it with at least `base_branch:`, like "
                  "project: {name: payments, base_branch: main}.")
        project = {
            "name": c.text(p.get("name"), "project.name", self.workspace.parent.name),
            "base_branch": c.text(p.get("base_branch"), "project.base_branch"),
            "tracker": c.enum(p.get("tracker"), "project.tracker", TRACKERS, None),
            "update_tracker": c.boolean(p.get("update_tracker"), "project.update_tracker", False),
            "knowledge": c.texts(p.get("knowledge"), "project.knowledge"),
        }
        if "project" in raw and not project["base_branch"]:
            c.err("project", "project.base_branch is missing. Add the branch PRs go into, like `base_branch: main`.")

        repos = {}
        rv = raw.get("repos")
        if rv is None:
            c.err("repos", "repos is missing. List each code repo with its path, like "
                  "repos: {payments-api: {path: ../payments-api}}.")
        for name, entry in self._repo_entries(rv).items():
            path = "repos.%s" % name
            if isinstance(entry, str) or entry is None:
                entry = {"path": entry}
            if isinstance(entry, dict) and "style" in entry:
                c.err(_join(path, "style"), "%s is from the old config. List the file under knowledge instead."
                      % _join(path, "style"))
            e = c.map(entry, path, ("path", "knowledge", "checks", "agents", "style"), "{path: ../my-repo}")
            checks = c.map(e.get("checks"), _join(path, "checks"), None, "{test: npm test}")
            agents = c.map(e.get("agents"), _join(path, "agents"), ROLES, "{developer: {effort: medium}}")
            repos[name] = {
                "path": c.text(e.get("path"), _join(path, "path"), "."),
                "knowledge": c.texts(e.get("knowledge"), _join(path, "knowledge")),
                "checks": {str(k): c.text(v, _join(_join(path, "checks"), k), "") for k, v in checks.items()},
                "agents": {r: c.agent(v, _join(_join(path, "agents"), r)) for r, v in agents.items()},
            }

        lines = {}
        lv = c.map(raw.get("lines"), "lines", tuple(LINE_DEFAULTS))
        for line, default in LINE_DEFAULTS.items():
            path = "lines.%s" % line
            v = c.map(lv.get(line), path, ("questions", "gates", "small_work_skips_lead", "stop_when"))
            g = c.map(v.get("gates"), _join(path, "gates"), GATE_DOCS, "{scope: you, design: lead, spec: you}")
            lines[line] = {
                "questions": c.enum(v.get("questions"), _join(path, "questions"), ("ask", "decide"),
                                    default["questions"]),
                "gates": {d: c.enum(g.get(d), _join(_join(path, "gates"), d), OWNERS, default["gates"][d])
                          for d in GATE_DOCS},
                "small_work_skips_lead": c.boolean(v.get("small_work_skips_lead"),
                                                   _join(path, "small_work_skips_lead"),
                                                   default["small_work_skips_lead"]),
                "stop_when": c.texts(v.get("stop_when"), _join(path, "stop_when")),
            }

        r = c.map(raw.get("review"), "review", ("policy", "reviewers"))
        reviewers = {}
        rr = c.map(r.get("reviewers"), "review.reviewers", None, "{security: {policy: ../docs/security.md}}")
        for name, entry in rr.items():
            path = "review.reviewers.%s" % name
            e = c.map(entry, path, ("policy", "for", "repos", "agent"), "{policy: ../docs/security.md}")
            policy = c.text(e.get("policy"), _join(path, "policy"))
            if isinstance(entry, dict) and not policy:
                c.err(path, "%s needs a policy: the document this reviewer follows." % path)
            reviewers[str(name)] = {"policy": policy, "for": c.texts(e.get("for"), _join(path, "for")),
                                    "repos": c.texts(e.get("repos"), _join(path, "repos")),
                                    "agent": c.agent(e.get("agent"), _join(path, "agent"))}
            for i, repo in enumerate(reviewers[str(name)]["repos"]):
                if repo not in repos:
                    c.err(_join(_join(path, "repos"), "[%d]" % i), "%s names the repo %r, which is not under repos."
                          % (_join(path, "repos"), repo))
        review = {"policy": c.texts(r.get("policy"), "review.policy"), "reviewers": reviewers}

        pv = c.map(raw.get("proof"), "proof", tuple(PROOF_DEFAULTS))
        proof = {"tests": c.enum(pv.get("tests"), "proof.tests", ("first", "after"), PROOF_DEFAULTS["tests"]),
                 "spec_match": c.boolean(pv.get("spec_match"), "proof.spec_match", PROOF_DEFAULTS["spec_match"]),
                 "model_check": c.enum(pv.get("model_check"), "proof.model_check", ("auto", "always", "off"),
                                       PROOF_DEFAULTS["model_check"])}

        dv = c.map(raw.get("land"), "land", tuple(LAND_DEFAULTS))
        land = {"pr_into": c.text(dv.get("pr_into"), "land.pr_into", "base"),
                "open_as": c.enum(dv.get("open_as"), "land.open_as", ("draft", "ready"), "draft"),
                "fix_checks": c.boolean(dv.get("fix_checks"), "land.fix_checks", True),
                "fix_reviews": c.boolean(dv.get("fix_reviews"), "land.fix_reviews", True),
                "replies": c.enum(dv.get("replies"), "land.replies", ("all", "fixed", "ask"), "all"),
                "ignore": c.texts(dv.get("ignore"), "land.ignore"),
                "keep": c.texts(dv.get("keep"), "land.keep")}

        ev = c.map(raw.get("learning"), "learning", ("lessons",))
        learning = {"lessons": c.enum(ev.get("lessons"), "learning.lessons", ("ask", "auto", "off"), "ask")}

        av = c.map(raw.get("agents"), "agents", ("default",) + ROLES, "{default: {model: sonnet, effort: high}}")
        agents = {"default": dict(AGENT_DEFAULT_NEW)}
        agents["default"].update(c.agent(av.get("default"), "agents.default"))
        for role in ROLES:
            if av.get(role) is not None:
                agents[role] = c.agent(av.get(role), "agents.%s" % role)

        mv = c.map(raw.get("limits"), "limits", tuple(LIMITS))
        limits = {k: c.integer(mv.get(k), "limits.%s" % k, d, lo, hi) for k, (d, lo, hi) in LIMITS.items()}

        return {"project": project, "repos": repos, "repos_listed": bool(repos), "lines": lines,
                "review": review, "proof": proof, "land": land, "learning": learning, "agents": agents,
                "limits": limits, "branches": self._branches(raw), "dashboard": self._dashboard(raw),
                "auto": {"pr": land["open_as"], "pause": None}, "guidelines": None}

    def _repo_entries(self, value):
        """{name: entry} from a map, or a list of {name, path} maps or paths."""
        c = self._check
        out = {}
        if value is None:
            return out
        if isinstance(value, dict):
            items = list(value.items())
        elif isinstance(value, list):
            items = []
            for i, e in enumerate(value):
                if isinstance(e, dict) and e.get("name"):
                    items.append((e["name"], {k: v for k, v in e.items() if k != "name"}))
                elif isinstance(e, str):
                    items.append((Path(e).name, e))
                else:
                    c.err("repos[%d]" % i, "repos[%d] needs a name and a path, like {name: api, path: ../api}." % i)
        else:
            c.err("repos", "repos must be a map of name to path, like repos: {payments-api: ../payments-api}.")
            return out
        for name, entry in items:
            name = str(name)
            if not REPO_NAME_RE.match(name):
                c.err("repos.%s" % name, "The repo name %r may only use letters, numbers, dot, dash and underscore."
                      % name)
                continue
            out[name] = entry
        return out

    def _branches(self, raw):
        v = self._check.map(raw.get("branches"), "branches", ("feature", "task", "build"))
        return {k: str(v[k]) for k in ("feature", "task", "build") if v.get(k)} or None

    def _dashboard(self, raw):
        c = self._check
        v = c.map(raw.get("dashboard"), "dashboard", ("auto", "open", "port"))
        return {"auto": c.boolean(v.get("auto"), "dashboard.auto", True),
                "open": c.boolean(v.get("open"), "dashboard.open", True),
                "port": c.integer(v.get("port"), "dashboard.port", None, 1, 65535)}

    # ------------------------------------------------------------------ reading the old shape

    def _old(self, raw):
        """The old shape never stops a run: odd values become warnings and defaults, as before."""
        strict = self._check
        self._check = _Checker(strict.lines)
        try:
            data = self._old_read(raw)
        finally:
            soft, self._check = self._check, strict
        for line, _path, message in soft.problems:
            self.warnings.append("%s%s" % ("line %d: " % line if line else "", message))
        # Only a repos block that cannot be read at all is an error.
        rv = raw.get("repos")
        if rv is not None and not isinstance(rv, (dict, list)):
            strict.err("repos", "repos must be a map of name to path, like repos: {payments-api: ../payments-api}.")
        return data

    def _old_read(self, raw):
        c = self._check
        repos = {}
        for name, entry in self._repo_entries(raw.get("repos")).items():
            if isinstance(entry, dict):
                style = entry.get("style")
                path = entry.get("path")
            else:
                style, path = None, entry
            repos[name] = {"path": str(path or "."), "knowledge": c.texts(style, "repos.%s.style" % name),
                           "checks": {}, "agents": {}}
        a = raw.get("agents") if isinstance(raw.get("agents"), dict) else {}
        agents = {"default": dict(AGENT_DEFAULT_OLD)}
        for key, allowed in (("model", MODELS), ("effort", EFFORTS)):
            if a.get(key) is not None:
                agents["default"][key] = c.enum(a[key], "agents.%s" % key, allowed, "inherit")
        roles = a.get("roles") if isinstance(a.get("roles"), dict) else {}
        for role, conf in roles.items():
            agents[str(role)] = c.agent(conf, "agents.roles.%s" % role)
        auto = raw.get("auto") if isinstance(raw.get("auto"), dict) else {}
        if auto.get("reviewer_model"):
            agents.setdefault("reviewer", {})["model"] = str(auto["reviewer_model"])
        limits = {k: d for k, (d, _lo, _hi) in LIMITS.items()}
        limits["helpers_at_once"] = c.integer(a.get("max"), "agents.max", 3, 0, 20)
        try:
            limits["fix_rounds"] = max(1, min(3, int(auto.get("rounds") or 2)))
        except (TypeError, ValueError):
            c.err("auto.rounds", "auto.rounds is %r. Use 1, 2 or 3." % auto.get("rounds"))
        pr = str(auto.get("pr") or "draft").lower()
        pause = str(auto.get("pause") or "").lower() or None
        land = dict(LAND_DEFAULTS)
        land["open_as"] = pr if pr in ("draft", "ready") else "draft"
        com = raw.get("comments") if isinstance(raw.get("comments"), dict) else {}
        land["ignore"] = c.texts(com.get("ignore"), "comments.ignore")
        land["keep"] = c.texts(com.get("keep"), "comments.keep")
        return {"project": {"name": str(raw.get("team") or self.workspace.parent.name),
                            "base_branch": str(raw["base_branch"]) if raw.get("base_branch") else None,
                            "tracker": None, "update_tracker": False, "knowledge": []},
                "repos": repos, "repos_listed": bool(repos),
                "lines": {k: {"questions": v["questions"], "gates": dict(v["gates"]),
                              "small_work_skips_lead": v["small_work_skips_lead"], "stop_when": []}
                          for k, v in LINE_DEFAULTS.items()},
                "review": {"policy": [], "reviewers": {}}, "proof": dict(PROOF_DEFAULTS), "land": land,
                "learning": {"lessons": "ask"}, "agents": agents, "limits": limits,
                "branches": self._branches(raw), "dashboard": self._dashboard(raw),
                "auto": {"pr": pr if pr in ("draft", "ready", "push") else "draft",
                         "pause": pause if pause == "wave" else None},
                "guidelines": str(raw["guidelines"]) if raw.get("guidelines") else None}

    # ------------------------------------------------------------------ paths

    @property
    def base_dir(self):
        """Paths in the config are relative to this folder: the config's folder (new shape) or the
        folder that holds _chopchop/ (old shape)."""
        return self.workspace if self.shape == "new" else self.workspace.parent

    def _abs(self, raw, base=None):
        p = Path(str(raw)).expanduser()
        return p if p.is_absolute() else Path(os.path.normpath(str((base or self.base_dir) / p)))

    # ------------------------------------------------------------------ the project

    def project_name(self):
        return self.data["project"]["name"]

    def base_branch(self):
        """The branch PRs go into. None when the old config does not say."""
        return self.data["project"]["base_branch"]

    def tracker(self):
        """jira, github, linear, azure, none, or None when the config does not say."""
        return self.data["project"]["tracker"]

    def update_tracker(self):
        return self.data["project"]["update_tracker"]

    # ------------------------------------------------------------------ repos

    def repos_listed(self):
        """False when the config lists no repo and the repo that holds _chopchop/ stands in."""
        return self.data["repos_listed"]

    def repos(self):
        """{name: Repo} in the config's order. With no repos listed (old shape), the git repo that
        holds _chopchop/ is the one repo."""
        out = {}
        for name, r in self.data["repos"].items():
            path = self._abs(r["path"])
            out[name] = Repo(name, path, self._repo_knowledge(path, r["knowledge"]), r["checks"], r["agents"], True,
                             r["knowledge"])
        if not out:
            top = git_toplevel(self.workspace.parent) or self.workspace.parent
            out[Path(top).name] = Repo(Path(top).name, Path(top), self._repo_knowledge(Path(top), []), {}, {}, False)
        return out

    def repo(self, name):
        repos = self.repos()
        if name not in repos:
            raise ConfigError("The repo %r is not in %s. Repos: %s." % (name, CONFIG_FILE, ", ".join(repos)))
        return repos[name]

    def _repo_knowledge(self, path, listed):
        if listed:
            out = []
            for item in listed:
                p = Path(str(item)).expanduser()
                if p.is_absolute():
                    out.append(p)
                elif self.shape == "old" and not (path / p).exists() and (self.workspace / p).exists():
                    out.append(self.workspace / p)  # an old style file made by init lives in _chopchop/
                else:
                    out.append(Path(os.path.normpath(str(path / p))))
            return [str(p) for p in out]
        found = [path / "docs"] + [path / g for g in KNOWLEDGE_GUIDES]
        return [str(p) for p in found if p.exists()]

    # ------------------------------------------------------------------ knowledge

    def knowledge(self, repo=None):
        """The documents agents read, as absolute paths. Listed ones always; found ones only when they exist.

        The project's list (project.knowledge), or with nothing listed the docs/ folder next to the
        repos. With a repo: that list plus the repo's (repos.<name>.knowledge), or with nothing
        listed the repo's docs/, README.md, CLAUDE.md and AGENTS.md."""
        listed = self.data["project"]["knowledge"]
        if listed:
            out = [str(self._abs(p, self.workspace if self.shape == "new" else None)) for p in listed]
        else:
            docs = self.workspace.parent / "docs"
            out = [str(docs)] if docs.is_dir() else []
        if repo is not None:
            out += self.repo(repo).knowledge
        seen, unique = set(), []
        for p in out:
            if p not in seen:
                seen.add(p)
                unique.append(p)
        return unique

    def guidelines_file(self):
        """Old shape only: the team guidelines file (guidelines: or _chopchop/guidelines.md). None in the new shape."""
        if self.shape == "new":
            return None
        raw = self.data["guidelines"]
        return str(self._abs(raw, self.workspace)) if raw else str(self.workspace / "guidelines.md")

    # ------------------------------------------------------------------ lines and gates

    def _line(self, line):
        if line not in self.data["lines"]:
            raise ConfigError("Unknown line %r. Lines: %s." % (line, ", ".join(self.data["lines"])))
        return self.data["lines"][line]

    def gate(self, doc, line="factory", size=None):
        """Who says yes to a document: you, lead, agent or none. doc is scope (or brief), design or spec.
        Small work with small_work_skips_lead: a lead gate on the design goes to you."""
        doc = "scope" if doc == "brief" else doc
        if doc not in GATE_DOCS:
            raise ConfigError("Unknown gate %r. Gates: scope (brief), design, spec." % doc)
        conf = self._line(line)
        owner = conf["gates"][doc]
        if size == "small" and doc == "design" and owner == "lead" and conf["small_work_skips_lead"]:
            return "you"
        return owner

    def gates(self, line="factory", size=None):
        return {d: self.gate(d, line, size) for d in GATE_DOCS}

    def questions(self, line="factory"):
        """ask (ask a person until nothing is unclear) or decide (agents decide and write it down)."""
        return self._line(line)["questions"]

    def small_work_skips_lead(self, line="factory"):
        return self._line(line)["small_work_skips_lead"]

    def stop_when(self, line="dark"):
        return list(self._line(line)["stop_when"])

    # ------------------------------------------------------------------ review, proof, land, learning

    def review_policy(self):
        """Policy documents every reviewer gets, as absolute paths."""
        return [str(self._abs(p)) for p in self.data["review"]["policy"]]

    def reviewers(self):
        """[{"name", "policy" (absolute), "for": [globs], "repos": [names], "agent": {"model", "effort"}}]."""
        out = []
        for name, r in self.data["review"]["reviewers"].items():
            agent = self.agent("reviewer")
            agent.update({k: (None if v == "inherit" else v) for k, v in r["agent"].items()})
            out.append({"name": name, "policy": str(self._abs(r["policy"])) if r["policy"] else None,
                        "for": list(r["for"]), "repos": list(r["repos"]), "agent": agent})
        return out

    def proof(self):
        """{"tests": first|after, "spec_match": bool, "model_check": auto|always|off}."""
        return dict(self.data["proof"])

    def land(self):
        """{"pr_into": <branch>, "open_as", "fix_checks", "fix_reviews", "replies", "ignore", "keep"}.
        pr_into "base" is turned into the base branch."""
        out = dict(self.data["land"])
        out["ignore"], out["keep"] = list(out["ignore"]), list(out["keep"])
        if out["pr_into"] == "base":
            out["pr_into"] = self.base_branch()
        return out

    def lessons(self):
        """ask, auto or off."""
        return self.data["learning"]["lessons"]

    # ------------------------------------------------------------------ agents and limits

    def agent(self, role, repo=None):
        """{"model", "effort"} for one helper call. None means leave the parameter out (inherit).

        Order: the repo's override for the role, agents.<role>, agents.<the role it maps to>
        (builder -> developer, see ROLE_OF), then agents.default. Each key on its own."""
        names = [role] + ([ROLE_OF[role]] if role in ROLE_OF else [])
        layers = []
        if repo is not None and repo in self.data["repos"]:
            layers += [self.data["repos"][repo]["agents"].get(n) or {} for n in names]
        layers += [self.data["agents"].get(n) or {} for n in names]
        layers.append(self.data["agents"]["default"])
        out = {}
        for key in ("model", "effort"):
            value = next((l[key] for l in layers if l.get(key)), "inherit")
            out[key] = None if value == "inherit" else value
        return out

    def limit(self, name):
        if name not in LIMITS:
            raise ConfigError("Unknown limit %r. Limits: %s." % (name, ", ".join(LIMITS)))
        return self.data["limits"][name]

    def limits(self):
        return dict(self.data["limits"])

    # ------------------------------------------------------------------ older settings still in use

    def branches(self):
        """{"feature", "task", "build"} branch name patterns, or None for the built-in ones."""
        b = self.data["branches"]
        return dict(b) if b else None

    def dashboard(self):
        """{"auto": bool, "open": bool, "port": int or None}."""
        return dict(self.data["dashboard"])

    def auto_options(self):
        """{"pr": draft|ready|push, "pause": "wave" or None}: the old auto: block, for the build loop."""
        return dict(self.data["auto"])

    # ------------------------------------------------------------------ all of it

    def as_dict(self):
        return {"path": str(self.path), "shape": self.shape, "project": dict(self.data["project"],
                knowledge=self.knowledge()), "repos": {n: r.as_dict() for n, r in self.repos().items()},
                "lines": {l: {"questions": self.questions(l), "gates": self.gates(l),
                              "small_work_skips_lead": self.small_work_skips_lead(l), "stop_when": self.stop_when(l)}
                          for l in self.data["lines"]},
                "review": {"policy": self.review_policy(), "reviewers": self.reviewers()},
                "proof": self.proof(), "land": self.land(), "learning": {"lessons": self.lessons()},
                "agents": {r: self.agent(r) for r in ("default",) + ROLES}, "limits": self.limits(),
                "branches": self.branches(), "dashboard": self.dashboard(), "warnings": list(self.warnings),
                "errors": self.errors}


def load(workspace, strict=True):
    """The normalized Config of _chopchop/chopchop.yaml.

    strict: a wrong key or value raises ConfigError with every problem, each with its line.
    Not strict: the Config comes back with defaults in place of the wrong values, and
    config.errors lists the problems (for init and status screens)."""
    path = Path(workspace) / CONFIG_FILE
    if not path.is_file():
        raise ConfigError("No %s found in %s. Run init first." % (CONFIG_FILE, workspace))
    text = path.read_text(encoding="utf-8")
    try:
        data = parse_yaml(text)
    except ConfigError as e:
        raise ConfigError("%s: %s" % (CONFIG_FILE, e))
    except Exception as e:  # noqa: BLE001  PyYAML's own errors carry the line
        raise ConfigError("%s is not valid YAML: %s" % (CONFIG_FILE, e))
    data = data or {}
    if not isinstance(data, dict):
        raise ConfigError("%s must be a map at the top level." % path)
    missing = []
    data = expand_env(data, missing)
    data["_missing_env"] = sorted(set(missing))
    data["_path"] = str(path)
    cfg = Config(workspace, data, text)
    if strict and cfg.errors:
        raise ConfigError("%s has %d problem%s. Fix %s, then run again:\n  - %s"
                          % (CONFIG_FILE, len(cfg.errors), "" if len(cfg.errors) == 1 else "s",
                             "it" if len(cfg.errors) == 1 else "them", "\n  - ".join(cfg.errors)))
    return cfg
