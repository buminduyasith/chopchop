"""Helper (subagent) settings from chopchop.yaml, and how many helpers a job gets.

  agents:
    max: 3            # most helpers at the same time. 0 = no helpers
    model: inherit    # inherit, sonnet, opus, haiku or fable
    effort: inherit   # inherit, low, medium, high, xhigh or max
    roles:            # optional, per role
      explorer: {model: haiku}

"inherit" means: leave the setting out, so the helper runs like the main chat. A per-call
model can only be an alias (sonnet, opus, haiku, fable), so full model ids are not allowed.
"""

import re
from pathlib import Path

MODELS = ["inherit", "sonnet", "opus", "haiku", "fable"]
EFFORTS = ["inherit", "low", "medium", "high", "xhigh", "max"]
ROLES = ["explorer", "architect", "reviewer", "verifier"]
DEFAULT_MAX = 3
MAX_LIMIT = 20  # Claude Code runs at most 20 subagents at once by default
SIZES = ["small", "medium", "large"]


def settings(cfg):
    """Returns {"set", "max", "model", "effort", "roles", "problems"}. Bad values fall back to defaults.

    cfg is the normalized Config (config.load) or, for older callers, the raw map."""
    if hasattr(cfg, "agent") and hasattr(cfg, "limit"):
        return from_config(cfg)
    raw = (cfg or {}).get("agents")
    out = {"set": isinstance(raw, dict), "max": DEFAULT_MAX, "model": "inherit", "effort": "inherit",
           "roles": {}, "problems": []}
    if not isinstance(raw, dict):
        return out
    mx = raw.get("max")
    if isinstance(mx, bool) or not isinstance(mx, int) or not 0 <= mx <= MAX_LIMIT:
        if mx is not None:
            out["problems"].append("agents.max must be a whole number from 0 to %d (got %r)" % (MAX_LIMIT, mx))
    else:
        out["max"] = mx
    for key, allowed in (("model", MODELS), ("effort", EFFORTS)):
        val = raw.get(key)
        if val is None:
            continue
        if str(val) in allowed:
            out[key] = str(val)
        else:
            out["problems"].append("agents.%s must be one of %s (got %r)" % (key, ", ".join(allowed), val))
    roles = raw.get("roles") or {}
    if not isinstance(roles, dict):
        out["problems"].append("agents.roles must be a map, such as explorer: {model: haiku}")
        roles = {}
    for role, conf in roles.items():
        if role not in ROLES:
            out["problems"].append("agents.roles.%s is not a role. Roles: %s" % (role, ", ".join(ROLES)))
            continue
        if not isinstance(conf, dict):
            out["problems"].append("agents.roles.%s must be a map, such as {model: haiku}" % role)
            continue
        clean = {}
        for key, allowed in (("model", MODELS), ("effort", EFFORTS)):
            if conf.get(key) is None:
                continue
            if str(conf[key]) in allowed:
                clean[key] = str(conf[key])
            else:
                out["problems"].append("agents.roles.%s.%s must be one of %s" % (role, key, ", ".join(allowed)))
        out["roles"][role] = clean
    return out


def from_config(cfg):
    """settings() from a normalized Config. The new shape always has values (its defaults), so it is "set"."""
    if cfg.shape == "old":
        out = settings(cfg.raw)
        out["max"] = cfg.limit("helpers_at_once")
        return out
    default = cfg.agent("default")
    out = {"set": True, "max": cfg.limit("helpers_at_once"), "model": default["model"] or "inherit",
           "effort": default["effort"] or "inherit", "roles": {}, "problems": []}
    for role in ROLES:
        conf = cfg.agent(role)
        diff = {k: v for k, v in conf.items() if v and v != out[k]}
        if diff:
            out["roles"][role] = diff
    return out


def for_role(s, role):
    """What to pass on the Agent call for one role. None means: leave the parameter out."""
    conf = s["roles"].get(role, {})
    model = conf.get("model", s["model"])
    effort = conf.get("effort", s["effort"])
    return {"model": None if model == "inherit" else model, "effort": None if effort == "inherit" else effort}


def describe(s):
    """One sentence: which model and effort the helpers run on."""
    model = "the same model as this chat" if s["model"] == "inherit" else s["model"]
    effort = "the default effort" if s["effort"] == "inherit" else "effort " + s["effort"]
    text = "They run on %s, %s." % (model, effort)
    extra = []
    for role in ROLES:
        conf = s["roles"].get(role) or {}
        parts = [conf["model"]] if conf.get("model") else []
        parts += ["effort " + conf["effort"]] if conf.get("effort") else []
        if parts:
            extra.append("%s on %s" % (role, ", ".join(parts)))
    if extra:
        text += " Except: %s." % "; ".join(extra)
    if not s["set"]:
        text += " Helper settings are not saved yet: ask the 3 helper questions before starting any helper."
    return text


def known_repos(given, known):
    """The repo names from --repos (a,b or a b). A name that is not in chopchop.yaml is refused."""
    names = [r.strip() for x in (given or []) for r in str(x).split(",") if r.strip()]
    unknown = [n for n in names if known and n not in known]
    if unknown:
        raise ValueError("Not in chopchop.yaml: %s. Repos: %s." % (", ".join(unknown), ", ".join(sorted(known))))
    return names


def plan(size, repos, s, choices=True):
    """How many helpers of each role a job gets. max is a ceiling, not a target.

    small:  chopchop reads the code itself, 1 reviewer.
    medium: 1 explorer per repo, 1 architect when there are real choices, 2 reviewers.
    large:  1 explorer per repo, 1 architect, 4 reviewers.
    """
    if size not in SIZES:
        raise ValueError("size must be one of %s" % ", ".join(SIZES))
    if s["max"] == 0:
        return {"explorer": 0, "architect": 0, "reviewer": 0, "at_once": 0, "rounds": 0,
                "line": "No helpers (agents.max is 0). chopchop does every step itself."}
    explore = 0 if size == "small" else len(repos)
    architect = 0 if size == "small" or not choices else 1
    review = {"small": 1, "medium": 2, "large": 4}[size]
    widest = max(explore, review, architect)
    at_once = min(s["max"], widest)
    rounds = -(-explore // at_once) if explore and at_once else 0
    parts = []
    if explore:
        parts.append("%d explorer%s (%s)" % (explore, "" if explore == 1 else "s", ", ".join(repos)))
    if architect:
        parts.append("1 architect")
    parts.append("%d reviewer%s" % (review, "" if review == 1 else "s"))
    total = explore + architect + review
    line = "Using %d helper%s: %s." % (total, "" if total == 1 else "s", ", ".join(parts))
    if explore > at_once:
        line += " At most %d at once, so the explorers run in %d turns." % (at_once, rounds)
    line += " " + describe(s)
    return {"explorer": explore, "architect": architect, "reviewer": review, "at_once": at_once,
            "rounds": rounds, "line": line}


# --------------------------------------------------------------------------- chopchop.yaml


def render_block(mx, model, effort, roles=None):
    lines = ["# Helpers (subagents). max is a ceiling: chopchop uses only as many as a job needs.",
             "agents:",
             "  max: %d            # most helpers at the same time. 0 = no helpers" % mx,
             "  model: %s    # inherit, sonnet, opus, haiku or fable" % model,
             "  effort: %s   # inherit, low, medium, high, xhigh or max" % effort]
    if roles:
        lines.append("  roles:")
        for role in ROLES:
            conf = roles.get(role)
            if conf:
                inner = ", ".join("%s: %s" % (k, conf[k]) for k in ("model", "effort") if conf.get(k))
                lines.append("    %s: {%s}" % (role, inner))
    return "\n".join(lines) + "\n"


def check_values(mx, model, effort, roles=None):
    problems = settings({"agents": {"max": mx, "model": model, "effort": effort, "roles": roles or {}}})["problems"]
    if problems:
        raise ValueError("; ".join(problems))


def _block(lines, key):
    """(start, end) of the top-level `key:` block in a list of lines, or None."""
    start = next((i for i, l in enumerate(lines) if re.match(r"^%s\s*:" % key, l)), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][:1] in " \t"):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start, end


def write_new_shape(text, mx, model, effort):
    """The new config shape (PLAN 4): agents.default {model, effort} and limits.helpers_at_once.
    Other agent roles and other limits stay as they are."""
    lines = text.rstrip("\n").split("\n")
    default = ", ".join("%s: %s" % (k, v) for k, v in (("model", model), ("effort", effort)) if v and v != "inherit")
    found = _block(lines, "agents")
    if found:
        start, end = found
        body = [l for l in lines[start + 1:end] if not re.match(r"^\s+default\s*:", l)]
        inner = (["  default: {%s}" % default] if default else []) + body
        lines[start:end] = ["agents:"] + inner if any(l.strip() for l in inner) else []
    elif default:
        lines += ["", "agents:", "  default: {%s}" % default]
    found = _block(lines, "limits")
    if found:
        start, end = found
        body = [l for l in lines[start + 1:end] if not re.match(r"^\s+helpers_at_once\s*:", l)]
        lines[start:end] = ["limits:", "  helpers_at_once: %d" % mx] + body
    else:
        lines += ["", "limits:", "  helpers_at_once: %d" % mx]
    return "\n".join(lines) + "\n"


def write_block(cfg_path, mx, model, effort, roles=None, shape="old"):
    """Save the helper settings in chopchop.yaml. Other text stays as it is.

    The new shape gets agents.default and limits.helpers_at_once (trial 1: an old agents: block in a
    new config was refused by the config check). The old shape keeps its agents: block."""
    check_values(mx, model, effort, roles)
    path = Path(cfg_path)
    original = path.read_text(encoding="utf-8")
    if shape == "new":
        path.write_text(write_new_shape(original, mx, model, effort), encoding="utf-8")
        return str(path)
    path.with_name(path.name + ".bak").write_text(original, encoding="utf-8")
    lines = original.split("\n")
    start = next((i for i, l in enumerate(lines) if re.match(r"^agents\s*:", l)), None)
    if start is not None:
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or lines[end][:1] in " \t"):
            end += 1
        while start > 0 and lines[start - 1].startswith("#"):
            start -= 1  # its comment lines go too
        while end > start and not lines[end - 1].strip():
            end -= 1
        lines[start:end] = render_block(mx, model, effort, roles).rstrip("\n").split("\n")
        text = "\n".join(lines)
    else:
        text = "\n".join(lines).rstrip("\n") + "\n\n" + render_block(mx, model, effort, roles)
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
    return str(path)
