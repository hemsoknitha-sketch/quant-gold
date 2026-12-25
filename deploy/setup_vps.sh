#!/usr/bin/env bash
# Google VPS free tier: 1GB RAM / 30GB disk. Ubuntu/Debian. Run as sudo user.
# Swap 4GB = OOM insurance ONLY (not speed). Bot target <250MB RSS.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/quant-gold}"
REPO="${REPO:-https://github.com/hemsoknitha-sketch/quant-gold.git}"

# 1) 4GB swapfile (idempotent)
if [ ! -f /swapfile ]; then
  sudo fallocate -l 4G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=4096
  sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi
free -h

# 2) Python + git
sudo apt-get update && sudo apt-get install -y python3 python3-venv git

# 3) Clone or update code (Local pushes to GitHub; VPS pulls — identical code via SHA)
if [ -d "$APP_DIR/.git" ]; then git -C "$APP_DIR" pull --ff-only;
else sudo git clone "$REPO" "$APP_DIR"; sudo chown -R "$USER" "$APP_DIR"; fi
cd "$APP_DIR"
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
[ -f config.json ] || cp config.example.json config.json
[ -f .env ] || { cp .env.example .env; echo ">>> EDIT .env NOW: demo API key etc. EXECUTOR_ROLE=executor on VPS only"; }

# 4) systemd service (MemoryMax protects the 1GB box)
sudo cp deploy/quant-gold.service /etc/systemd/system/
sudo sed -i "s|__APP_DIR__|$APP_DIR|g; s|__USER__|$USER|g" /etc/systemd/system/quant-gold.service
sudo systemctl daemon-reload && sudo systemctl enable quant-gold

# 5) logrotate
sudo tee /etc/logrotate.d/quant-gold >/dev/null <<LOG
$APP_DIR/*.log { daily rotate 7 compress missingok notifempty copytruncate }
LOG

# 6) Firewall note: bot needs NO inbound ports (outbound API/Telegram only).
echo "Firewall: keep inbound closed except SSH (22). No web port needed."
python3 verify_version.py
echo "Start DEMO first:  sudo systemctl start quant-gold && journalctl -u quant-gold -f"
