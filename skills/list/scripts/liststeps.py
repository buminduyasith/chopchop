"""The list's step machine: --next and --drop. The table in spec section 8 is the rule.

--next reads list.json and the files of the child feature, saves the step, and prints at most 4 lines:
List, Step, Do (or Ask) and Then. The main chat does only what the Do line says. Nothing here calls auto,
and no agent has a deadline: an agent runs as one turn, like a builder in auto.
Standard library only. Python 3.8+.
"""

import sys
from pathlib import Path

from listlib import (AUTO, BAD, NOTES, TASKS, UsageError, both, can_accept, emit, end_item, find_list, findings_of,
                     item_of, line, read_json, review_folder, round_files, runnable, settle, spec_ready, sync_hand_builds)
from chopchoplib import events, features, gitops, helpers, stage
from chopchoplib import tasks as tasklib
from chopchoplib.config import load_config

if str(AUTO.parent) not in sys.path:
    sys.path.insert(0, str(AUTO.parent))          # auto's own path block then puts the code and tasks scripts on it

import chopchop_auto  # noqa: E402  (own_pending)
import chopchop_tasks  # noqa: E402  (repos_of, repo_dir)

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "templates"
SKILLS = HERE.parents[1]
LIST_SCRIPT = HERE / "chopchop_list.py"

MAX_TRIES = 2         # writer tries per step, reviewer tries per round: one retry with a fresh agent
MAX_FIX_ROUNDS = 2    # checked in listreview.cmd_reviewed
MAX_REPOS = 3
REVIEWER = "chopchop:reviewer"
DEFAULT_MODEL = "sonnet"    # writers, fixers, reviewers, builders and code reviewers, when chopchop.yaml names none
DEFAULT_EFFORT = "high"
BUILD_DO = ("run /chopchop:auto %d here with --no-pause: no Start? question, no --step or --wave pause "
            "(the list's approval is the go). Start each builder and code reviewer with model %s, effort %s, unless auto names its own model. "
            "When it reports a stopped task, do not ask: run --next. It says --skip %d.")
DRAFT_DO = ("show the list and the dashboard link, ask: approve or change it? Say once: this is the one yes, but a "
            "reviewer may still stop to ask when a change goes against the goal or changes how existing code works.")
LENS_LINES = {
    "mock-lead": "mock-lead: the hardest questions a tech lead would ask of the design.",
    "cold-read": "cold-read: read the spec as a builder with nothing else open, and list what is still missing.",
    "test-gaps": "test-gaps: the inputs and failures no test covers. Look at the unit and integration tests only: "
                 "this spec has no journeys and no manual checks, on purpose.",
    "risk": "risk: security, data loss, money and migration gaps.",
}


class StackError(Exception):
    pass


# --------------------------------------------------------------------------- words for the lines


def agent_words(ws, role=None):
    """' (model sonnet, effort high)' from chopchop.yaml agents:, the way design and spec --prepare read it.
    The writer uses the default model and effort; the reviewer uses calls.reviewer. A model or effort the config
    does not give (missing or inherit) is sonnet and high: cheaper than the chat's own model."""
    return " (model %s, effort %s)" % agent_call(ws, role)


def agent_call(ws, role=None):
    """(model, effort) for one agent: chopchop.yaml agents: when set, else sonnet and high."""
    s = helpers.settings(load_config(ws))
    call = helpers.for_role(s, role) if role else {"model": None if s["model"] == "inherit" else s["model"],
                                                   "effort": None if s["effort"] == "inherit" else s["effort"]}
    return call.get("model") or DEFAULT_MODEL, call.get("effort") or DEFAULT_EFFORT


def by_n(fl, n):
    """An item by its number in the list. A Needs number is that, never a feature number."""
    for it in fl.state["items"]:
        if it["n"] == int(n):
            return it
    raise UsageError("List %03d has no item %s." % (fl.number, n))


def num(it):
    return "%03d" % it["feature"] if it.get("feature") else "item %d" % it["n"]


def label(it):
    return "%s %s" % (num(it), it["title"])


def head(fl):
    n = len(fl.state.get("items") or [])
    return line("List", "%s · %s · %d feature%s" % (fl.folder.name, fl.state["status"], n, "" if n == 1 else "s"))


def step_text(it):
    step, tries = it["step"], int(it.get("tries") or 0)
    if step in ("writing", "tasks"):
        return "%s (try %d of %d)" % (step, tries, MAX_TRIES)
    if step == "fixing":
        return "fixing, round %d (try %d of %d)" % (it["round"], tries, MAX_TRIES)
    if step == "reviewing":
        return "reviewing, round %d" % max(int(it.get("round") or 0), 1)
    return step


def item_lines(fl, it, do=None, ask=None, then="--next"):
    """The 4 lines List, Step, Do (or Ask), Then."""
    return [head(fl), line("Step", "%s · %s" % (label(it), step_text(it))),
            line("Ask", ask) if ask else line("Do", do), line("Then", then)]


def sentence(text):
    return str(text).strip().rstrip(".") + "."


def root_of(fl, it, seen=None):
    """The failed or dropped item behind a blocked one, through a chain of blocked items. None: blocked for another reason."""
    seen = seen or set()
    if it["n"] in seen or not str(it.get("reason") or "").startswith("needs"):
        return None
    seen.add(it["n"])
    for n in it["needs"]:
        need = by_n(fl, n)
        if need["step"] in ("failed", "dropped"):
            return need
        if need["step"] == "blocked":
            found = root_of(fl, need, seen)
            if found:
                return found
    return None


def blocked_why(fl, it):
    reason = str(it.get("reason") or "it cannot go on")
    if not reason.startswith("needs"):
        return "%s is blocked: %s" % (num(it), reason)
    why = "%s %s" % (num(it), reason)
    gone = next((by_n(fl, n) for n in it["needs"] if by_n(fl, n)["step"] == "failed"), None)
    if gone and gone.get("reason"):
        why += ": %s" % str(gone["reason"]).strip().rstrip(".")
    return why


def ask_lines(fl):
    """The 4 lines List, Step, Ask, Then for an asking item, or once for all the blocked items. The same every time."""
    st = fl.state
    asking = st.get("asking")
    if asking:
        it = next((x for x in st["items"] if x["n"] == asking.get("item")), None) or \
            next((x for x in st["items"] if x["step"] == "asking"), None)
        if it:
            reply = "go on" if asking.get("kind") == "repos" else "<the person's answer>"
            then = '--answer %d --text "%s", --accept %d --by "<name>" to build it as it is, or --drop %d' % (
                it["n"], reply, it["n"], it["n"])
            if asking.get("kind") == "skip":
                then = "fix it by hand, then --skip %d again" % it["n"]
            return [head(fl), line("Step", "%s · asking" % label(it)), line("Ask", asking.get("why") or "a person decides"),
                    line("Then", then)]
    blocked = [x for x in st["items"] if x["step"] == "blocked"] or st["items"][:1]
    it = blocked[0]
    why = " ".join(sentence(blocked_why(fl, x)) for x in blocked)
    then = " and ".join("--drop %d" % x["n"] for x in blocked)
    root = root_of(fl, it)
    if root and root["step"] == "failed" and root.get("feature"):
        accept = '--accept %d --by "<name>" to build %s as it is, ' % (root["n"], num(root)) if can_accept(root) else ""
        then = "%s%s, or build %s by hand with /chopchop:run %d, then --next" % (accept, then, num(root), root["feature"])
    step = "%s · blocked" % label(it) if len(blocked) == 1 else "%s and %d more · blocked" % (label(it), len(blocked) - 1)
    return [head(fl), line("Step", step), line("Ask", why), line("Then", then)]


# --------------------------------------------------------------------------- briefs and agents


def fill(name, values):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{%s}}" % key, str(value))
    return text


def write_brief(fl, file, template, values):
    folder = fl.folder / "briefs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / file
    path.write_text(fill(template, values), encoding="utf-8")
    return path


def common(ws, fl, it, feature):
    return {"folder": feature.name, "list": fl.folder.name, "path": str(feature.path), "title": it["title"],
            "message": str(fl.state.get("message") or "").strip(), "workspace": str(ws),
            "design_skill": SKILLS / "design" / "SKILL.md", "spec_skill": SKILLS / "spec" / "SKILL.md",
            "number": feature.number, "round_file": review_folder(feature) / ("round-%d.md" % int(it.get("round") or 0))}


def fix_file(feature, n):
    """work/list-review/fix-N.md: the [high] lines, the asks and the answers of round N. A fixer never gets a [low] line."""
    src = review_folder(feature) / ("round-%d.md" % n)
    found = findings_of(src.read_text(encoding="utf-8") if src.is_file() else "")
    rows = ["- [high] %s" % x for x in found["high"]] + ["- [ask] %s" % x for x in found["ask"]] + \
        ["- [answer] %s" % x for x in found["answer"]]
    path = review_folder(feature) / ("fix-%d.md" % n)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def round_note(feature, n):
    """What the reviewer of round n reads first. From round 2 it checks the fixes and new high findings only."""
    if n <= 1:
        return "This is round 1: read it all."
    files = ", ".join("`%s`" % p for _, p in round_files(feature) if _ < n)
    return ("This is round %d. The earlier rounds are in %s. A writer fixed their [high] lines and followed the "
            "[answer] lines. Check only that each earlier [high] finding is fixed, and look for NEW [high] findings. "
            "Do not add new [low] findings: the [low] lines of earlier rounds are kept as notes." % (n, files or "work/list-review/"))


def start_writer(ws, fl, it, feature, kind, stack=None, notes=None):
    """Fills templates/<kind>.md into briefs/NNN-<kind>-<tries>.md, tries + 1, saves, and names a general-purpose agent."""
    it["step"] = {"write": "writing", "fix": "fixing", "tasks": "tasks"}[kind]
    it["tries"] = int(it.get("tries") or 0) + 1
    fl.save()                                                  # saved before the agent is named (R10)
    values = common(ws, fl, it, feature)
    values["try"] = it["tries"]
    if kind == "tasks":
        values.update(tasks_values(ws, feature, stack or {}))
    if kind == "fix":
        values["round_file"] = fix_file(feature, max(int(it.get("round") or 0), 1))
    path = write_brief(fl, "%03d-%s-%d.md" % (feature.number, kind, it["tries"]), kind + ".md", values)
    events.log(fl.folder, "list", "%s: %s agent started (try %d)." % (label(it), kind, it["tries"]))
    do = "start a general-purpose agent%s with %s" % (agent_words(ws), path)
    lines = item_lines(fl, it, do)
    open_notes = review_folder(feature) / NOTES
    if kind == "tasks" and it["tries"] == 1 and open_notes.is_file():
        lines[1] += " · review notes still open: %s/work/list-review/%s" % (feature.name, NOTES)
    lines[2:2] = list(notes or [])                             # a Stack line, only when two earlier items changed one repo
    return 0, lines


def lenses_of(feature):
    size = str(features.read_front_matter(feature.path / "design" / "design.md").get("size") or "small").lower()
    out = ["mock-lead", "cold-read"]
    if size in ("medium", "large"):
        out.append("test-gaps")
    if size == "large":
        out.append("risk")
    return out


def words_of(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def start_reviewer(ws, fl, it, feature):
    """The same with review.md and chopchop:reviewer. Lenses: mock-lead and cold-read; test-gaps for medium or large; risk for large."""
    it["step"] = "reviewing"
    it["round"] = max(int(it.get("round") or 0), 1)
    it["review_tries"] = int(it.get("review_tries") or 0) + 1
    fl.save()
    lenses = lenses_of(feature)
    values = common(ws, fl, it, feature)
    values.update(lenses=words_of(lenses), lens_lines="\n".join("- " + LENS_LINES[x] for x in lenses), round=it["round"],
                  round_note=round_note(feature, it["round"]))
    path = write_brief(fl, "%03d-review-%d.md" % (feature.number, it["review_tries"]), "review.md", values)
    events.log(fl.folder, "list", "%s: reviewer started (round %d, try %d)." % (label(it), it["round"], it["review_tries"]))
    do = "start %s%s with %s, then --reviewed %d --by %s with its reply" % (
        REVIEWER, agent_words(ws, "reviewer"), path, it["n"], REVIEWER)
    return 0, item_lines(fl, it, do)


# --------------------------------------------------------------------------- the child's files


def marked_docs(feature):
    return [feature.path / "design" / "design.md", feature.path / "spec" / "spec.md"]


def tasks_cut(feature):
    """tasks/T*.md exist and plan.md has feature_branch."""
    folder = feature.path / "tasks"
    meta = features.read_front_matter(folder / tasklib.PLAN_FILE)
    return bool(list(folder.glob("T*.md"))) and bool(meta.get("feature_branch"))


def task_repos(ws, feature):
    """{repo: path} of the repos the item's tasks use, from chopchop.yaml."""
    paths, _ = chopchop_tasks.repos_of(load_config(ws), ws)
    found = tasklib.load_tasks(feature.path / tasklib.TASKS_DIR)
    names = sorted({str(t.get("repo")) for t in found if t.get("repo")})
    return {n: chopchop_tasks.repo_dir(ws, paths[n]) for n in names if n in paths}


def dirty_repos(ws, feature):
    """['app has uncommitted files: notes.txt'] for each repo the item's tasks touch."""
    out = []
    for name, path in task_repos(ws, feature).items():
        if not gitops.is_repo(path):
            continue
        files = [p["path"] for p in chopchop_auto.own_pending(path, ws)]
        if files:
            out.append("%s has uncommitted files: %s" % (name, ", ".join(files[:5])))
    return out


def spec_repos(feature):
    """Distinct repo values of the packages in spec/spec.json."""
    spec = read_json(feature.path / "spec" / "spec.json") or {}
    return {str(p.get("repo")) for p in spec.get("packages") or [] if isinstance(p, dict) and p.get("repo")}


def repo_count(feature):
    return len(spec_repos(feature))


def auto_json(feature):
    return read_json(feature.path / "work" / "auto.json")


def stopped_reason(feature, tid):
    """'T02 stopped: <why>' from auto.json."""
    t = ((auto_json(feature) or {}).get("tasks") or {}).get(tid) or {}
    return "%s stopped: %s" % (tid, str(t.get("why") or "no reason given").strip().rstrip("."))


def stack_from(ws, fl, it):
    """({repo: build branch}, lines). The earlier needed item's build branch in each repo it changed, pushed or not.
    Two needed items in one repo: the latest in list order wins. A missing branch: StackError, the item is blocked."""
    out, lines = {}, []
    used = spec_repos(features.resolve(ws, str(it["feature"])))   # tasks --from refuses a repo the feature does not use
    for n in sorted(it["needs"]):                             # list order, so the latest is set last
        earlier = by_n(fl, n)
        if not earlier.get("feature"):
            continue
        run = auto_json(features.resolve(ws, str(earlier["feature"]))) or {}
        for repo, r in (run.get("repos") or {}).items():
            if repo not in used:
                continue                                      # cut from the base branch
            if not any(t.get("repo") == repo and t.get("state") == "committed" for t in (run.get("tasks") or {}).values()):
                continue                                      # the earlier item did not change this repo
            branch, path = r["build_branch"], Path(r["path"])
            if not (gitops.local_branch_exists(path, branch) or gitops.remote_branch_exists(path, branch)):
                raise StackError("%s is not in %s: nothing to stack on" % (branch, repo))
            if repo in out:
                lines.append(line("Stack", "%s from %s (item %d, the latest that changed %s)" % (repo, branch, n, repo)))
            out[repo] = branch
    return out, lines


def tasks_values(ws, feature, stack):
    """The exact tasks commands for the tasks brief. An existing feature branch keeps its name."""
    current = features.read_front_matter(feature.path / "tasks" / tasklib.PLAN_FILE).get("feature_branch")
    script = "python3 %s" % TASKS
    branch = "%s --branch %d --create%s%s --workspace %s" % (
        script, feature.number, "".join(" --from %s=%s" % kv for kv in stack.items()),
        " --branch-name %s" % current if current else "", ws)
    return {"from_spec_cmd": "%s --from-spec %d --workspace %s" % (script, feature.number, ws), "branch_cmd": branch,
            "stack_note": ("Cut from the build branch of the earlier feature in: %s." % ", ".join(
                "%s (%s)" % kv for kv in stack.items())) if stack else "No earlier feature changed these repos: cut from the base branch.",
            "branch_note": ("The feature branch %s is already named in plan.md, so the command keeps it." % current)
            if current else "The command picks the name from chopchop.yaml."}


# --------------------------------------------------------------------------- moves that end an item or stop the list


def block(fl, it, why):
    """Step blocked with a reason, saved. The list goes on with the items that do not need it."""
    it.update(step="blocked", reason=why)
    settle(fl)
    fl.save()
    events.log(fl.folder, "list", "%s is blocked: %s." % (label(it), why))


def block_waiting(fl):
    """Block each queued item that needs a failed, dropped or blocked item. List order, so a chain blocks in one pass."""
    hit = []
    for it in fl.state["items"]:
        if it["step"] != "queued":
            continue
        gone = [n for n in it["needs"] if by_n(fl, n)["step"] in BAD]
        if gone:
            early = by_n(fl, gone[0])
            block(fl, it, "needs %s, which %s" % (num(early), "is blocked" if early["step"] == "blocked" else early["step"]))
            hit.append(it)
    return hit


def fail(fl, it, why):
    """The item fails and blocks only the items that need it. Exit 0 while another item can run, else the question."""
    hit = end_item(fl, it, "failed", why)
    events.log(fl.folder, "list", "%s failed: %s." % (label(it), why))
    if not runnable(fl) and any(x["step"] == "blocked" for x in fl.state["items"]):
        return 1, ask_lines(fl)
    text = sentence(why)
    if hit:
        text += " Blocked: %s." % ", ".join(num(x) for x in hit)
    return 0, [head(fl), line("Step", "%s · failed" % label(it)), line("Why", text), line("Then", "--next")]


def ask_repos(fl, it, n):
    it["step"] = "asking"
    fl.state.update(status="stopped", asking={"item": it["n"], "kind": "repos", "why":
                    "Feature %d touches %d repos. More than %d: I stop here. Say go on, or drop it." % (it["feature"], n, MAX_REPOS)})
    fl.save()
    return 1, ask_lines(fl)


# --------------------------------------------------------------------------- the draft list


def list_values(ws, fl):
    return {"list": fl.folder.name, "message": str(fl.state.get("message") or "").strip(), "workspace": str(ws),
            "words": fl.words, "template": TEMPLATES / "list.md", "save_cmd": "python3 %s --save %d --workspace %s" % (
                LIST_SCRIPT, fl.number, ws), "number": fl.number}


def draft_move(ws, fl):
    """A draft list: a writer brief (list-writer.md), or the ask to approve (exit 1), or 'did not finish' after 2 tries."""
    st = fl.state
    if st.get("items"):                                       # saved: a person says yes or asks for a change
        brief = write_brief(fl, "list-writer-change.md", "list-writer.md", list_values(ws, fl))
        return 1, [head(fl), line("Step", "feature list · draft, saved"), line("Do", DRAFT_DO),
                   line("Then", 'a yes: --approve %d --by "<the developer>". A change: start a general-purpose agent with %s '
                        "and the developer's words" % (fl.number, brief))]
    if int(st.get("tries") or 0) >= MAX_TRIES:
        return 1, [head(fl), line("Step", "feature list · draft, not saved"),
                   line("Ask", "The list writer did not finish. Tell the developer."),
                   line("Then", "the developer gives more words, or deletes lists/%s and starts again with --new" % fl.folder.name)]
    st["tries"] = int(st.get("tries") or 0) + 1
    fl.save()
    brief = write_brief(fl, "list-writer-%d.md" % st["tries"], "list-writer.md", list_values(ws, fl))
    events.log(fl.folder, "list", "List writer started (try %d)." % st["tries"])
    return 0, [head(fl), line("Step", "feature list · writing (try %d of %d)" % (st["tries"], MAX_TRIES)),
               line("Do", "start a general-purpose agent%s with %s" % (agent_words(ws), brief)), line("Then", "--next")]


# --------------------------------------------------------------------------- --next


def next_move(ws, fl):
    """(exit code, lines), by the step table of spec section 8. The step is saved before an agent is named (R10)."""
    st = fl.state
    if st["status"] == "draft":
        return draft_move(ws, fl)                            # writer for list.md, or ask for the yes
    items = st["items"]
    sync_hand_builds(ws, fl)                                 # a failed or blocked item built by hand is done
    if st.get("asking"):
        return 1, ask_lines(fl)                              # the same lines every time
    missing = next((x for x in items if not x.get("feature")), None)
    if missing:                                              # an approve that stopped before every child was made
        return 0, [head(fl), line("Step", "feature %d %s · not made yet" % (missing["n"], missing["title"])),
                   line("Do", 'run --approve %d --by "%s" again to make the features that are not made yet' % (
                       fl.number, st.get("approved_by") or "<the developer>")), line("Then", "--next")]
    block_waiting(fl)                                        # only the items that need a failed one wait
    left = runnable(fl)
    if not left:
        if any(x["step"] == "blocked" for x in items):
            st["status"] = "stopped"
            return 1, ask_lines(fl)                          # asked once, when nothing else can run
        st["status"] = "done"
        return 0, [head(fl), line("Next", end_text(fl))]
    st["status"] = "running"
    it = left[0]                                             # list order (R6)
    feature = features.resolve(ws, str(it["feature"]))
    step = it["step"]
    if step == "queued":
        it.update(round=0, tries=0, review_tries=0)
        return start_writer(ws, fl, it, feature, "write")    # step writing, tries 1
    if step in ("writing", "fixing"):
        if step == "fixing" and it["tries"] == 0:
            return start_writer(ws, fl, it, feature, "fix")  # tries 1
        if not spec_ready(ws, feature):                       # spec --build exit 0
            if it["tries"] >= MAX_TRIES:
                return fail(fl, it, "the writer could not finish the design and the spec")
            return start_writer(ws, fl, it, feature, "write" if step == "writing" else "fix")   # a fresh writer
        n = repo_count(feature)
        if step == "writing" and n > MAX_REPOS:
            return ask_repos(fl, it, n)
        it.update(step="reviewing", round=it["round"] + 1, review_tries=0)
        return start_reviewer(ws, fl, it, feature)            # review_tries 1
    if step == "reviewing":                                  # the reviewer never came back
        if it["review_tries"] >= MAX_TRIES:
            return fail(fl, it, "the review did not finish")
        return start_reviewer(ws, fl, it, feature)
    if step == "saving":                                     # --skip stopped half way: it runs again
        return 0, item_lines(fl, it, "--skip %d" % it["n"])
    if step in ("reviewed", "tasks"):                        # tasks only after a fresh mark
        if not all(stage.reviewed(features.read_front_matter(p), p) for p in marked_docs(feature)):
            raise UsageError("%03d has no agent review yet (%s)." % (it["feature"], both(it)))
        if step == "reviewed" or not tasks_cut(feature):
            if step == "tasks" and it["tries"] >= MAX_TRIES:
                return fail(fl, it, "the tasks were not cut")
            try:
                stack, notes = stack_from(ws, fl, it)
            except StackError as e:
                block(fl, it, str(e))
                return next_move(ws, fl)                     # the other items go on
            if step == "reviewed":
                it.update(step="tasks", tries=0)
            return start_writer(ws, fl, it, feature, "tasks", stack=stack, notes=notes)   # keeps an existing branch name
        dirty = dirty_repos(ws, feature)                      # before auto could stop on it
        if dirty:
            return 1, item_lines(fl, it, ask="%s. Commit or stash them, then --next." % "; ".join(dirty))
        it["step"] = "building"
    raw = auto_json(feature) or {}
    if raw.get("closed") == "failed":                        # a person closed the run by hand
        return fail(fl, it, "the build was closed as failed: %s" % (raw.get("why") or "no reason given"))
    run = stage.auto_view(raw)
    if run and run["stopped"]:
        it["reason"] = stopped_reason(feature, run["stopped"][0])   # 'T02 stopped: the tests fail', read by --skip
        return 0, item_lines(fl, it, "--skip %d" % it["n"])
    if run and run["finished"]:
        it.update(step="done", result=", ".join(str(x) for x in run["prs"].values()) or "pushed", reason=None)
        events.log(fl.folder, "list", "%s is done: %s." % (label(it), it["result"]))
        return next_move(ws, fl)
    return 0, item_lines(fl, it, BUILD_DO % ((it["feature"],) + agent_call(ws) + (it["n"],)))


def end_text(fl):
    """The Next line when every item ended. It names the items a person may still accept."""
    text = "nothing. Every feature has its PRs or a reason."
    open_ = [x for x in fl.state["items"] if can_accept(x)]
    if open_:
        text += " %s failed its review: a person may say --accept %d --by \"<name>\" to build it as it is." % (
            " and ".join(num(x) for x in open_), open_[0]["n"])
    return text


def cmd_next(args, ws):
    fl = find_list(ws, args.next)
    code, lines = next_move(ws, fl)
    fl.save()                                                # the step is on disk before the lines are shown
    emit(args, {"list": fl.folder.name, "status": fl.state["status"], "code": code, "lines": lines}, lines)
    return code


# --------------------------------------------------------------------------- --drop


def cmd_drop(args, ws):
    """A person leaves an item out. Every later item that needs it is blocked."""
    fl = find_list(ws, None)
    if fl.state["status"] == "draft":
        raise UsageError("The list is still a draft. Change list.md instead of dropping a feature.")
    it, _ = item_of(ws, fl, args.drop)
    if it["step"] == "done":
        raise UsageError("%s is done and its PRs are open. Close them on GitHub." % both(it).capitalize())
    if it["step"] == "dropped":
        raise UsageError("%s is already dropped." % both(it).capitalize())
    if (fl.state.get("asking") or {}).get("item") == it["n"]:
        fl.state["asking"] = None
    hit = end_item(fl, it, "dropped", "dropped by a person")
    events.log(fl.folder, "list", "%s dropped by a person." % label(it))
    lines = [line("Dropped", "item %d, %s" % (it["n"], label(it)))]
    lines += [line("Blocked", "%s %s" % (num(x), x["reason"])) for x in hit]
    emit(args, {"dropped": it["n"], "blocked": [x["n"] for x in hit], "status": fl.state["status"]},
         lines + [line("Next", "--next")])
    return 0
