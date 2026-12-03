#!/usr/bin/env bash
# The refunds sample (4 git repos with traps), moved to the factory layout and config, with no feature yet.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/../sample-project/setup.py" --to .
python3 "$here/../sample-project/factory_stage.py" --at new
