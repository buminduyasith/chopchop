"""Feature lists: _chopchop/lists/NNN-slug/list.json (the state) and list.md (the words a person approves).

A list lives under lists/, never right under _chopchop/: a NNN-* folder there is read as a feature.
One list is open at a time. Its items become features one by one, in order.
"""

import json
from datetime import datetime
from pathlib import Path

from .features import FOLDER_RE, slugify

LISTS_DIR = "lists"
STATE_FILE = "list.json"
WORDS_FILE = "list.md"
STATUSES = ["draft", "approved", "running", "stopped", "done"]
OPEN = ("draft", "approved", "running", "stopped")
STEPS = ["queued", "writing", "reviewing", "fixing", "asking", "reviewed", "tasks", "building", "saving",
         "done", "failed", "blocked", "dropped"]
ENDED = ("done", "failed", "dropped")


class ListError(Exception):
    pass


class FeatureList:
    def __init__(self, folder):
        self.folder = Path(folder)
        m = FOLDER_RE.match(self.folder.name)
        if not m:
            raise ListError("%s is not a list folder (NNN-name)." % self.folder)
        self.number, self.slug = int(m.group(1)), m.group(2)
        self.file = self.folder / STATE_FILE
        self.words = self.folder / WORDS_FILE
        try:
            self.state = json.loads(self.file.read_text(encoding="utf-8")) if self.file.is_file() else None
        except ValueError as e:
            raise ListError("%s cannot be read: %s" % (self.file, e))

    def save(self):
        """Write through a .tmp file and a rename, like Run.save in chopchop_auto.py."""
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.file)

    @property
    def locked(self):
        return bool(self.state and self.state.get("approved_by"))

    def item(self, n):
        """An item by its number in the list, or by the feature number it became."""
        for it in (self.state or {}).get("items") or []:
            if it["n"] == int(n) or it.get("feature") == int(n):
                return it
        raise ListError("List %03d has no item or feature %s." % (self.number, n))


def all_lists(ws):
    root = Path(ws) / LISTS_DIR
    if not root.is_dir():
        return []
    return sorted((FeatureList(p) for p in root.iterdir() if p.is_dir() and FOLDER_RE.match(p.name)),
                  key=lambda x: x.number)


def next_number(ws):
    """Highest list number used, plus one. Never reused."""
    return max([x.number for x in all_lists(ws)] or [0]) + 1


def find(ws, number):
    """The list with this number."""
    for x in all_lists(ws):
        if x.number == int(number):
            return x
    raise ListError("There is no list %03d." % int(number))


def is_open(fl):
    """Open: a draft, or a list with any item not done, failed or dropped (a blocked item keeps it open)."""
    st = fl.state or {}
    if st.get("status") == "draft":
        return True
    return any(it.get("step") not in ENDED for it in st.get("items") or [])


def open_list(ws):
    """The one open list, or None."""
    live = [x for x in all_lists(ws) if is_open(x)]
    return live[0] if live else None


def end(fl, it, step, reason):
    """Mark an item failed or dropped, and block every later item that needs it and is not done yet.
    A done item is never ended here: --drop refuses it. Returns the items it blocked. Saves once."""
    if step not in ("failed", "dropped"):
        raise ListError("An item ends as failed or dropped, not %s." % step)
    if it.get("step") == "done":
        raise ListError("Item %s is done. A done item cannot be ended." % it["n"])
    it.update(step=step, reason=reason)
    hit = [x for x in fl.state["items"] if x["n"] > it["n"] and it["n"] in x["needs"] and x["step"] != "done"]
    for x in hit:
        x.update(step="blocked", reason="needs %03d, which %s" % (it.get("feature") or it["n"], step))
    if hit:
        fl.state["status"] = "stopped"
    fl.save()
    return hit


def create(ws, message, name=None):
    found = open_list(ws)
    if found:
        raise ListError("List %s is still open. Carry on with --next, or finish it first." % found.folder.name)
    number = next_number(ws)
    fl = FeatureList(Path(ws) / LISTS_DIR / ("%03d-%s" % (number, slugify(name or message) or "list")))
    fl.state = {"version": 1, "number": number, "slug": fl.slug, "message": message.strip(), "status": "draft",
                "created": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), "approved_by": None, "approved_on": None,
                "tries": 0, "asking": None, "saved": 0, "items": []}
    fl.save()
    return fl


def lock(fl, by, today):
    """One atomic write. False when the list was already locked."""
    if fl.locked:
        return False
    fl.state.update(status="approved", approved_by=by, approved_on=today)
    fl.save()
    return True
