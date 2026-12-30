#!/usr/bin/env python3
"""Prove Local and VPS run identical CODE+CONFIG (excluding .env secrets).
Run on both machines; compare output. Git SHA + config hash must match."""
import hashlib, json, os, subprocess
def sha(cmd):
    try: return subprocess.check_output(cmd, text=True).strip()
    except Exception: return "no-git"
files = []
for root, dirs, names in os.walk("quant_gold"):
    dirs[:] = [d for d in dirs if d != "__pycache__"]
    for n in sorted(names):
        if n.endswith(".py"): files.append(os.path.join(root, n))
h = hashlib.sha256()
for f in sorted(files): h.update(open(f, "rb").read())
cfg = open("config.json", "rb").read() if os.path.exists("config.json") else b"no-config.json"
print(json.dumps({"version": open("VERSION").read().strip(),
                  "git_sha": sha(["git", "rev-parse", "HEAD"]),
                  "code_hash": h.hexdigest()[:16],
                  "config_hash": hashlib.sha256(cfg).hexdigest()[:16]}, indent=2))
