#!/usr/bin/env bash
# Deploy update: git pull -> verify SHA -> restart -> health check.
# Usage: EXPECTED_SHA=<sha-from-local> ./deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
SHA=$(git rev-parse HEAD)
echo "VPS git SHA: $SHA"
if [ -n "${EXPECTED_SHA:-}" ] && [ "$SHA" != "$EXPECTED_SHA" ]; then
  echo "SHA MISMATCH vs Local ($EXPECTED_SHA) — NOT restarting"; exit 1
fi
.venv/bin/pip install -q -r requirements.txt
python3 verify_version.py
.venv/bin/python -m unittest discover -s tests -q
sudo systemctl restart quant-gold
sleep 5
./deploy/healthcheck.sh
