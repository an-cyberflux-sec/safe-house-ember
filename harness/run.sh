#!/bin/sh
# Safe House Ember harness — judge path, step 2.
# Usage:
#   ./run.sh --manifest clips.json            (dry-run; default, no network)
#   ./run.sh --manifest clips.json --mode live --pricing pricing.json
# Live mode also needs EMBER_API_KEY in the environment.
set -eu
cd "$(dirname "$0")"
exec python3 harness.py "$@"
