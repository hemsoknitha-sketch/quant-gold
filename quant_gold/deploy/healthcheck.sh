#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
echo "== service =="; systemctl is-active quant-gold || true
echo "== memory =="; free -h; ps -o pid,rss,cmd -C python3 | head -5
echo "== version =="; python3 verify_version.py
echo "== config check (no secrets printed) =="; .venv/bin/python -m quant_gold.main --mode check || python3 -m quant_gold.main --mode check
echo "== recent logs =="; journalctl -u quant-gold -n 20 --no-pager 2>/dev/null || tail -20 *.log 2>/dev/null || true
