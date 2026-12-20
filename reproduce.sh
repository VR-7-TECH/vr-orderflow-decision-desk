#!/usr/bin/env bash
# One Meko datapack, two Python processes, two separate temporary SQL ledgers.
set -eu
out=${1:-local-live}
code=0
python run.py --live --interrupt-after 9 --output "$out" || code=$?
[ "$code" = 75 ] || { echo "Expected interruption, got $code." >&2; exit 1; }
python run.py --live --resume --output "$out"
python verify.py "$out/traces.json"
