#!/usr/bin/env bash
# quant-gold VPS hardening: firewall, fail2ban, auto security updates, sysctl.
# SAFE: does NOT disable SSH password login (avoids lockout) unless you opt in:
#   HARDEN_SSH=1 bash deploy/harden_vps.sh   # key-only SSH, only if a key exists
set -euo pipefail
echo "== quant-gold VPS hardening =="
sudo apt-get update -y
sudo apt-get install -y ufw fail2ban unattended-upgrades

# Firewall: deny inbound except SSH (rate-limited). Bot needs no inbound ports.
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw limit 22/tcp comment 'SSH rate-limited'
sudo ufw --force enable
sudo ufw status verbose

# fail2ban: ban SSH brute-force (5 tries -> 1h ban, repeat offenders longer)
sudo tee /etc/fail2ban/jail.local >/dev/null <<'EOF'
[DEFAULT]
bantime = 3600
findtime = 600
maxretry = 5
backend = systemd
[sshd]
enabled = true
EOF
sudo systemctl enable --now fail2ban
sudo fail2ban-client status sshd || true

# Automatic security updates
sudo tee /etc/apt/apt.conf.d/20auto-upgrades >/dev/null <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
sudo systemctl enable --now unattended-upgrades

# Kernel/network hardening
sudo tee /etc/sysctl.d/99-quant-gold.conf >/dev/null <<'EOF'
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.icmp_echo_ignore_broadcasts = 1
kernel.randomize_va_space = 2
fs.protected_hardlinks = 1
fs.protected_symlinks = 1
EOF
sudo sysctl --system >/dev/null

# App secrets + service permissions
chmod 600 /opt/quant-gold/.env 2>/dev/null || true
chmod 700 /opt/quant-gold 2>/dev/null || true

if [ "${HARDEN_SSH:-0}" = "1" ]; then
  if [ -s "$HOME/.ssh/authorized_keys" ]; then
    sudo tee /etc/ssh/sshd_config.d/99-quant-gold.conf >/dev/null <<'EOF'
PasswordAuthentication no
PermitRootLogin no
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
EOF
    sudo sshd -t && sudo systemctl restart ssh || sudo systemctl restart sshd
    echo "SSH key-only enabled. TEST A NEW SSH SESSION before closing this one!"
  else
    echo "REFUSED HARDEN_SSH: no authorized_keys found (would lock you out)."
  fi
fi
echo "== Hardening done: UFW + fail2ban + auto-updates + sysctl =="
