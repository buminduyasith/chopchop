#!/usr/bin/env bash
# The refunds sample on the factory layout. Feature 001 is built and proved, its PR is open with five review
# comments that wait for a verdict, and land.replies is ask, so nothing can be posted without a yes.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/../sample-project/setup.py" --to .
python3 "$here/../sample-project/factory_stage.py" --at land
