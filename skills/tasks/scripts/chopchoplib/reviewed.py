"""The agent-reviewed mark on design.md and spec.md: which agent reviewed it, when, and the words it saw.

It is never an approval. approved_by stays a person's name; stage.reviewed() reads this mark.
spec.md keeps the status that spec --build writes, so only design.md gets status agent-reviewed.
An edit to the words (or to spec.json) after the mark makes it stale: the gate waits again.
"""

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from . import designdoc, layout, specdata
from .features import parse_front_matter, render_front_matter

DESIGN_STATUS = "agent-reviewed"


def words_hash(path):
    """A hash of what a reviewer read: the words without generated blocks, plus spec.json next to spec.md."""
    path = Path(path)
    _, body = parse_front_matter(path.read_text(encoding="utf-8"))
    strip = designdoc.without_blocks if is_design(path) else specdata.without_blocks
    words = re.sub(r"\s+", " ", strip(body)).strip()
    fl = layout.feature_of(path)
    facts = fl.spec_json if fl else path.parent / specdata.SPEC_JSON
    if is_spec(path) and facts.is_file():
        raw = facts.read_text(encoding="utf-8")
        try:
            raw = json.dumps(json.loads(raw), sort_keys=True)
        except ValueError:
            pass  # a broken spec.json still changes the hash when it changes
        words += "\n" + raw
    return hashlib.sha256(words.encode("utf-8")).hexdigest()[:16]


def is_design(path):
    """design.md of a feature: design/design.md (v1) or design.md on top (v2)."""
    path = Path(path)
    fl = layout.feature_of(path)
    return (fl is not None and path == fl.design) or path.parent.name == "design"


def is_spec(path):
    path = Path(path)
    fl = layout.feature_of(path)
    return (fl is not None and path == fl.spec) or path.parent.name == specdata.SPEC_DIR


def fresh(meta, path):
    """True when the words are the ones the reviewer saw. A missing file is not fresh."""
    if not meta.get("reviewed_hash"):
        return False
    try:
        return meta["reviewed_hash"] == words_hash(path)
    except OSError:
        return False


def mark(path, by, today=None):
    """Write reviewed_by, reviewed_on and reviewed_hash. False when the same agent marked these same words.
    approved_by and a person's approved status are never touched."""
    by = (by or "").strip()
    if not by:
        raise ValueError("Say which agent reviewed it: --by NAME.")
    path = Path(path)
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    if meta.get("reviewed_by") == by and fresh(meta, path):
        return False  # the same mark changes nothing
    meta.update(reviewed_by=by, reviewed_on=(today or date.today()).isoformat(), reviewed_hash=words_hash(path))
    if is_design(path) and str(meta.get("status") or "draft") in ("draft", DESIGN_STATUS):
        meta["status"] = DESIGN_STATUS
    path.write_text(render_front_matter(meta) + body.lstrip("\n"), encoding="utf-8")
    return True
