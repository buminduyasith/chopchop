#!/usr/bin/env bash
# The refunds sample on the factory layout. Feature 001 is triaged by the real groom script and its scope waits for a yes.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/../sample-project/setup.py" --to .
python3 "$here/../sample-project/factory_stage.py" --at scope-gate
