#!/usr/bin/env python3
"""Run: a second name for the factory script (skills/factory/scripts/chopchop_factory.py).

/chopchop:run keeps working for one release. Every option is the factory's: see its --help.
Needs the factory and tasks skills next to it. Standard library only. Python 3.8+.
"""

import sys
from pathlib import Path

FACTORY = Path(__file__).resolve().parents[2] / "factory" / "scripts"
if not (FACTORY / "chopchop_factory.py").is_file():
    sys.exit("Error: run needs the factory skill next to it (%s not found)." % FACTORY)
sys.path.insert(0, str(FACTORY))

from chopchop_factory import *  # noqa: E402,F401,F403  the same functions under the old name
from chopchop_factory import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
