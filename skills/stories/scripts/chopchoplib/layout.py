"""Every path chopchop uses, in one place. No other code builds workspace or feature paths by hand.

The workspace (_chopchop/):

  _chopchop/
    chopchop.yaml
    rules/            all.yaml, <repo>.yaml, learned.yaml
    notes/            system-map.md and .json, <repo>.md, learned.md
    lessons/          inbox/ (one JSON file per candidate), log.md
    features/<NNN-name>/
    .worktrees/<feature>/<repo>/
    prs/              review comments of a PR that belongs to no feature

A feature folder keeps the documents on top and the machine files under work/:

  requirement.md  scope.md  design.md  spec.md  tasks/  proof.md  land.md  work/
"""

import re
from pathlib import Path

WORKSPACE_DIR = "_chopchop"
CONFIG_FILE = "chopchop.yaml"
FEATURES_DIR = "features"
FOLDER_RE = re.compile(r"^(\d{3,})-(.+)$")

# The gates a person (or an agent) says yes at, in order.
GATES = ("scope", "design", "spec")

# The order of the documents a person reads. Keys of FeatureLayout.documents().
DOCUMENTS = ("requirement", "scope", "triage_notes", "design", "options", "spec", "proof", "land")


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

    # notes
    @property
    def notes_dir(self):
        return self.root / "notes"

    @property
    def system_dir(self):
        """Where the system map lives: notes/."""
        return self.notes_dir

    @property
    def system_map_json(self):
        return self.system_dir / "system-map.json"

    @property
    def system_map_md(self):
        return self.system_dir / "system-map.md"

    def repo_notes(self, repo):
        """How one repo codes and tests: notes/<repo>.md."""
        return self.notes_dir / ("%s.md" % repo)

    def style_file(self, repo):
        """A style file init writes from the code: notes/<repo>-style.md."""
        return self.notes_dir / ("%s-style.md" % repo)

    @property
    def learned_notes(self):
        return self.notes_dir / "learned.md"

    @property
    def team_decisions(self):
        """Decisions the team made once for every feature (the design skill): notes/team-decisions.md."""
        return self.notes_dir / "team-decisions.md"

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

    def feature_dirs(self):
        """Every feature folder in features/, by number then name."""
        if not self.features_dir.is_dir():
            return []
        found = [p for p in self.features_dir.iterdir() if p.is_dir() and FOLDER_RE.match(p.name)]
        return sorted(found, key=lambda p: (int(FOLDER_RE.match(p.name).group(1)), p.name))

    def new_feature_dir(self, name):
        """Where a new feature folder goes: features/<name>."""
        return self.features_dir / name

    def feature(self, folder):
        return FeatureLayout(folder)


def workspace(root):
    """The Workspace for a _chopchop/ path."""
    return root if isinstance(root, Workspace) else Workspace(root)


# --------------------------------------------------------------------------- a feature


class FeatureLayout:
    """Paths of one feature folder. Every path attribute is a Path."""

    def __init__(self, folder):
        self.folder = Path(getattr(folder, "path", folder))

    def __repr__(self):
        return "FeatureLayout(%s)" % self.folder

    @property
    def name(self):
        return self.folder.name

    @property
    def workspace(self):
        """The _chopchop/ folder this feature lives in."""
        return self.folder.parent.parent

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
        """The folder that holds requirement.md: the feature folder."""
        return self.folder

    @property
    def requirement(self):
        return self.folder / "requirement.md"

    # triage
    @property
    def scope(self):
        """The triage result for a person."""
        return self.folder / "scope.md"

    @property
    def triage_notes(self):
        """Questions and answers of triage."""
        return self.work / "triage.md"

    @property
    def triage_dir(self):
        """Triage state and checker reports."""
        return self.work / "triage"

    @property
    def triage_json(self):
        """The triage result as data (verdicts, size, has_states). See CONTRACTS.md."""
        return self.triage_dir / "triage.json"

    # design
    @property
    def design(self):
        return self.folder / "design.md"

    @property
    def design_dir(self):
        """The design's data files: work/design/."""
        return self.work / "design"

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
        return self.folder / "spec.md"

    @property
    def spec_dir(self):
        """work/: where spec.json sits."""
        return self.work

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
        """The proof for people."""
        return self.folder / "proof.md"

    @property
    def proof_data(self):
        """The proof numbers as data (stream F). See CONTRACTS.md."""
        return self.work / "proof-data.json"

    # land
    @property
    def land(self):
        """The land report for people."""
        return self.folder / "land.md"

    @property
    def land_json(self):
        return self.work / "land.json"

    @property
    def comments_dir(self):
        """The comments skill's state: work/comments/."""
        return self.work / "comments"

    # learning
    @property
    def numbers(self):
        """The feature's numbers for the learning trend. See CONTRACTS.md."""
        return self.work / "numbers.json"

    # gates
    @property
    def gates(self):
        """The three gate names in order: (scope, design, spec)."""
        return GATES

    def source(self, name):
        """Where a design or spec file handed to tasks --new goes. A design.md or spec.md is the
        feature's own document on top; any other file goes in the design folder."""
        if name in ("design.md", "spec.md"):
            return self.design if name == "design.md" else self.spec
        return self.design_dir / name

    def gate_doc(self, gate):
        """The document a gate approves."""
        if gate in GATES:
            return getattr(self, gate)
        raise ValueError("Unknown gate %r. Gates: scope, design, spec." % gate)

    # all of it
    def documents(self):
        """{key: Path} of the documents a person reads, in line order, only the ones that exist."""
        return {k: getattr(self, k) for k in DOCUMENTS if getattr(self, k).is_file()}

    def as_dict(self):
        keys = ["folder", "workspace", "dropped", "work", "events", "auto", "requirement", "scope", "triage_notes", "triage_dir",
                "triage_json", "design", "design_dir", "options", "options_json", "architecture", "flow",
                "sources", "spec", "spec_json", "signoffs", "verify_dir", "tasks_dir", "proof", "proof_data",
                "land", "land_json", "comments_dir", "numbers"]
        return {k: str(getattr(self, k)) for k in keys}


def feature_of(path):
    """The FeatureLayout that holds a file (like design.md or work/spec.json), or None."""
    p = Path(path)
    for folder in [p] + list(p.parents):
        if FOLDER_RE.match(folder.name) and folder.parent.name == FEATURES_DIR:
            return FeatureLayout(folder)
    for folder in [p] + list(p.parents):
        if FOLDER_RE.match(folder.name):
            return FeatureLayout(folder)
    return None


def feature(folder):
    """The FeatureLayout of a folder, a Feature or a FeatureLayout."""
    if isinstance(folder, FeatureLayout):
        return folder
    return FeatureLayout(folder)
