"""Every path chopchop uses, in one place. No other code builds workspace or feature paths by hand.

The workspace (_chopchop/) in the new layout (v2):

  _chopchop/
    chopchop.yaml
    rules/            all.yaml, <repo>.yaml, learned.yaml
    notes/            system-map.md and .json, <repo>.md, learned.md
    lessons/          inbox/ (one JSON file per candidate), log.md
    features/<NNN-name>/
    .worktrees/<feature>/<repo>/
    prs/              review comments of a PR that belongs to no feature

Older workspaces (v1) keep some of this elsewhere: system/ for the map, repos/<name>.md for
the repo notes, guidelines.md for the team's rules, and feature folders right in _chopchop/.
A path with a v1 twin gives the place that exists (v2 first). When neither exists, a v1
workspace keeps the v1 place and a v2 workspace the v2 one, so a v1 workspace never turns
into a half v2 one by itself. Only init moves a workspace to v2.

A feature folder in v2 keeps the documents on top and the machine files under work/:

  requirement.md  scope.md  design.md  spec.md  tasks/  proof.md  land.md  work/

In v1 the documents sit in requirements/, design/ and spec/, with brief.md for the scope,
grooming.md for the triage notes, check.md for the proof and comments.md for the land report.
The layout is read from each folder, so both kinds can live in one workspace.
"""

import re
from pathlib import Path

WORKSPACE_DIR = "_chopchop"
CONFIG_FILE = "chopchop.yaml"
FEATURES_DIR = "features"
FOLDER_RE = re.compile(r"^(\d{3,})-(.+)$")

V1, V2 = 1, 2

# The gate a person (or an agent) says yes at, by layout. v1 calls the scope gate "brief".
GATES = {V1: ("brief", "design", "spec"), V2: ("scope", "design", "spec")}

# The order of the documents a person reads. Keys of FeatureLayout.documents().
DOCUMENTS = ("requirement", "scope", "triage_notes", "design", "options", "spec", "proof", "land")


def _pick(new, old, v1_workspace=False):
    """The v2 path if it exists, else the v1 path if it exists, else the one of this workspace's layout."""
    if new.exists():
        return new
    if old.exists() or v1_workspace:
        return old
    return new


# --------------------------------------------------------------------------- the workspace


class Workspace:
    """Paths of one _chopchop/ folder. Every attribute is a Path. Nothing is created here."""

    def __init__(self, root):
        self.root = Path(root)

    def __repr__(self):
        return "Workspace(%s)" % self.root

    # the config
    @property
    def config(self):
        return self.root / CONFIG_FILE

    # rules
    @property
    def rules_dir(self):
        return self.root / "rules"

    @property
    def rules_all(self):
        return self.rules_dir / "all.yaml"

    @property
    def rules_learned(self):
        return self.rules_dir / "learned.yaml"

    def rules_for(self, repo):
        """rules/<repo>.yaml: the team's rules for one repo."""
        return self.rules_dir / ("%s.yaml" % repo)

    @property
    def guidelines(self):
        """v1 only: _chopchop/guidelines.md. The rules/ files replace it in v2."""
        return self.root / "guidelines.md"

    # notes
    @property
    def notes_dir(self):
        return self.root / "notes"

    @property
    def system_dir(self):
        """Where the system map lives: notes/ (v2) or system/ (v1)."""
        old = self.root / "system"
        return _pick(self.notes_dir / "system-map.json", old / "system-map.json", self.version == V1).parent

    @property
    def system_map_json(self):
        return self.system_dir / "system-map.json"

    @property
    def system_map_md(self):
        return self.system_dir / "system-map.md"

    def repo_notes(self, repo):
        """How one repo codes and tests: notes/<repo>.md, or v1 repos/<repo>.md."""
        name = "%s.md" % repo
        return _pick(self.notes_dir / name, self.root / "repos" / name, self.version == V1)

    def style_file(self, repo):
        """A style file init writes from the code: notes/<repo>-style.md, or v1 styles/<repo>.md."""
        return _pick(self.notes_dir / ("%s-style.md" % repo), self.root / "styles" / ("%s.md" % repo),
                     self.version == V1)

    @property
    def learned_notes(self):
        return self.notes_dir / "learned.md"

    @property
    def team_decisions(self):
        """Decisions the team made once for every feature (the design skill): notes/team-decisions.md,
        or v1 team-decisions.md in _chopchop/."""
        return _pick(self.notes_dir / "team-decisions.md", self.root / "team-decisions.md", self.version == V1)

    # lessons
    @property
    def lessons_dir(self):
        return self.root / "lessons"

    @property
    def lessons_inbox(self):
        return self.lessons_dir / "inbox"

    @property
    def lessons_log(self):
        return self.lessons_dir / "log.md"

    # worktrees
    @property
    def worktrees_dir(self):
        return self.root / ".worktrees"

    def worktree(self, feature, repo):
        """.worktrees/<feature folder name>/<repo>. feature is a name, a Path or a Feature."""
        name = getattr(feature, "name", None) or Path(str(feature)).name
        return self.worktrees_dir / name / str(repo)

    # loose PRs (review comments of a PR with no feature)
    @property
    def loose_prs_dir(self):
        return self.root / "prs"

    # features
    @property
    def features_dir(self):
        return self.root / FEATURES_DIR

    @property
    def version(self):
        """2 when the workspace has any v2 folder (features/, rules/, notes/, lessons/), else 1.
        A workspace that does not exist yet counts as 2: new workspaces are v2."""
        if not self.root.exists():
            return V2
        for d in (self.features_dir, self.rules_dir, self.notes_dir, self.lessons_dir):
            if d.is_dir():
                return V2
        return V1

    def feature_dirs(self):
        """Every feature folder, v1 (right in _chopchop/) and v2 (in features/), by number then name."""
        found = []
        for parent in (self.root, self.features_dir):
            if not parent.is_dir():
                continue
            for p in parent.iterdir():
                if p.is_dir() and FOLDER_RE.match(p.name):
                    found.append(p)
        return sorted(found, key=lambda p: (int(FOLDER_RE.match(p.name).group(1)), p.name, str(p)))

    def new_feature_dir(self, name):
        """Where a new feature folder goes: features/<name> in a v2 workspace (and a new one),
        _chopchop/<name> in a v1 workspace that init has not moved yet."""
        return self.root / name if self.version == V1 else self.features_dir / name

    def feature(self, folder):
        return FeatureLayout(folder)


def workspace(root):
    """The Workspace for a _chopchop/ path."""
    return root if isinstance(root, Workspace) else Workspace(root)


# --------------------------------------------------------------------------- a feature


V1_MARKS = ("requirements", "design", "spec")
V2_MARKS = ("requirement.md", "scope.md", "design.md", "spec.md", "proof.md", "land.md")


def detect(folder):
    """V1 or V2 for one feature folder.

    v2 marks (a document on top, like requirement.md) win, so a stray requirements/ folder made
    by a script that is not moved yet never turns a v2 feature into v1. Then v1 marks
    (requirements/, design/ or spec/ folders). An empty folder is v2 when it sits in features/,
    else v1."""
    folder = Path(folder)
    if any((folder / m).is_file() for m in V2_MARKS):
        return V2
    if any((folder / m).is_dir() for m in V1_MARKS):
        return V1
    return V2 if folder.parent.name == FEATURES_DIR else V1


class FeatureLayout:
    """Paths of one feature folder, for either layout. Every path attribute is a Path."""

    def __init__(self, folder, version=None):
        self.folder = Path(getattr(folder, "path", folder))
        self.version = version or detect(self.folder)

    def __repr__(self):
        return "FeatureLayout(%s, v%d)" % (self.folder, self.version)

    @property
    def name(self):
        return self.folder.name

    @property
    def workspace(self):
        """The _chopchop/ folder this feature lives in."""
        return self.folder.parent.parent if self.folder.parent.name == FEATURES_DIR else self.folder.parent

    @property
    def is_v2(self):
        return self.version == V2

    def _v(self, v1, v2):
        return self.folder / (v2 if self.is_v2 else v1)

    # machine files
    @property
    def work(self):
        return self.folder / "work"

    @property
    def events(self):
        return self.work / "events.jsonl"

    @property
    def auto(self):
        return self.work / "auto.json"

    @property
    def dashboard_notes(self):
        return self.work / ".dashboard-notes.json"

    @property
    def dropped(self):
        """Set when a person drops the feature: {"by", "when", "why"}. The branch and PRs stay."""
        return self.work / "dropped.json"

    @property
    def reviews_dir(self):
        return self.work / "reviews"

    def review_report(self, task_id):
        """The review report of one task (stream D): work/reviews/<TID>.json. See CONTRACTS.md."""
        return self.reviews_dir / ("%s.json" % str(task_id).upper())

    # intake
    @property
    def requirements_dir(self):
        """The folder that holds requirement.md: requirements/ (v1) or the feature folder (v2)."""
        return self.folder if self.is_v2 else self.folder / "requirements"

    @property
    def requirement(self):
        return self.requirements_dir / "requirement.md"

    # triage
    @property
    def scope(self):
        """The triage result for a person: scope.md (v2) or requirements/brief.md (v1)."""
        return self._v("requirements/brief.md", "scope.md")

    @property
    def triage_notes(self):
        """Questions and answers of triage: work/triage.md (v2) or requirements/grooming.md (v1)."""
        return self._v("requirements/grooming.md", "work/triage.md")

    @property
    def triage_dir(self):
        """Triage state and checker reports: work/triage/ (v2) or work/groom/ (v1)."""
        return self._v("work/groom", "work/triage")

    @property
    def triage_json(self):
        """The triage result as data (verdicts, size, has_states). See CONTRACTS.md."""
        return self.triage_dir / ("triage.json" if self.is_v2 else "groom.json")

    # design
    @property
    def design(self):
        return self._v("design/design.md", "design.md")

    @property
    def design_dir(self):
        """The design's data files: design/ (v1) or work/design/ (v2)."""
        return self._v("design", "work/design")

    @property
    def options(self):
        """options.md, the real choices of the design, for people."""
        return self.design_dir / "options.md"

    @property
    def options_json(self):
        return self.work / "options.json"

    @property
    def architecture(self):
        return self.design_dir / "architecture.json"

    @property
    def flow(self):
        return self.design_dir / "flow.json"

    @property
    def sources(self):
        return self.design_dir / "SOURCES.md"

    # spec
    @property
    def spec(self):
        return self._v("spec/spec.md", "spec.md")

    @property
    def spec_dir(self):
        """spec/ (v1) or work/ (v2): where spec.json sits."""
        return self._v("spec", "work")

    @property
    def spec_json(self):
        return self.spec_dir / "spec.json"

    @property
    def signoffs(self):
        """Manual checks and journeys a person signed (the spec skill's work/proof.json)."""
        return self.work / "proof.json"

    @property
    def verify_dir(self):
        return self.work / "verify"

    # build
    @property
    def tasks_dir(self):
        return self.folder / "tasks"

    # proof
    @property
    def proof(self):
        """The proof for people: proof.md (v2) or check.md (v1)."""
        return self._v("check.md", "proof.md")

    @property
    def proof_data(self):
        """The proof numbers as data (stream F). See CONTRACTS.md."""
        return self.work / "proof-data.json"

    # land
    @property
    def land(self):
        """The land report for people: land.md (v2) or comments.md (v1)."""
        return self._v("comments.md", "land.md")

    @property
    def land_json(self):
        return self.work / "land.json"

    @property
    def comments_dir(self):
        """The comments skill's state: work/comments/ (both layouts)."""
        return self.work / "comments"

    # learning
    @property
    def numbers(self):
        """The feature's numbers for the learning trend. See CONTRACTS.md."""
        return self.work / "numbers.json"

    # gates
    @property
    def gates(self):
        """The three gate names in order: (brief|scope, design, spec)."""
        return GATES[self.version]

    @property
    def scope_gate(self):
        """"scope" for v2, "brief" for v1."""
        return self.gates[0]

    def source(self, name):
        """Where a design or spec file handed to tasks --new goes. In v2 a design.md or spec.md is the
        feature's own document on top; any other file goes in the design folder."""
        if self.is_v2 and name in ("design.md", "spec.md"):
            return self.design if name == "design.md" else self.spec
        return self.design_dir / name

    def gate_doc(self, gate):
        """The document a gate approves. "brief" and "scope" both mean the scope document."""
        if gate in ("brief", "scope"):
            return self.scope
        if gate in ("design", "spec"):
            return getattr(self, gate)
        raise ValueError("Unknown gate %r. Gates: brief or scope, design, spec." % gate)

    # all of it
    def documents(self):
        """{key: Path} of the documents a person reads, in line order, only the ones that exist."""
        return {k: getattr(self, k) for k in DOCUMENTS if getattr(self, k).is_file()}

    def as_dict(self):
        keys = ["folder", "workspace", "dropped", "work", "events", "auto", "requirement", "scope", "triage_notes", "triage_dir",
                "triage_json", "design", "design_dir", "options", "options_json", "architecture", "flow",
                "sources", "spec", "spec_json", "signoffs", "verify_dir", "tasks_dir", "proof", "proof_data",
                "land", "land_json", "comments_dir", "numbers"]
        out = {k: str(getattr(self, k)) for k in keys}
        out["version"] = self.version
        return out


def feature_of(path):
    """The FeatureLayout that holds a file (like design/design.md or spec.md), or None."""
    p = Path(path)
    for folder in [p] + list(p.parents):
        if FOLDER_RE.match(folder.name) and (folder.parent.name == FEATURES_DIR
                                              or (folder.parent / CONFIG_FILE).exists()
                                              or folder.parent.name == WORKSPACE_DIR):
            return FeatureLayout(folder)
    for folder in [p] + list(p.parents):
        if FOLDER_RE.match(folder.name):
            return FeatureLayout(folder)
    return None


def feature(folder, version=None):
    """The FeatureLayout of a folder, a Feature or a FeatureLayout."""
    if isinstance(folder, FeatureLayout):
        return folder
    return FeatureLayout(folder, version)
