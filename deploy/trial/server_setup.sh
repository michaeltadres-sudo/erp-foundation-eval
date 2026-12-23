#!/usr/bin/env bash
# TRIAL-HOST (D-135) Part B, step 1: harden a NEW Oracle Always Free Ubuntu 24.04 (Arm) server and install what the trial copy needs.
# Run once as root by the deploy workflow over SSH (idempotent: a second run changes nothing). Fake data only; no secret is read or printed here.
#   - SSH: key login only (no password, no keyboard-interactive, no root login)
#   - firewall: the image's own iptables rules (Oracle images ship netfilter-persistent; ufw on top of them is not recommended by Oracle), with
#     only 22, 80, 443 open from outside; the program's own port 8080 is closed to the outside even though Docker publishes it (DOCKER-USER)
#   - automatic security updates; 4 GB swap for the first build; Docker + compose; Caddy for HTTPS (Let's Encrypt, free)
#   - TRIAL_HOSTNAME (e.g. 158-101-1-2.sslip.io, a free name that points at the server's own IP) is the HTTPS name
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
: "${TRIAL_HOSTNAME:?TRIAL_HOSTNAME is not set}"
[[ "$TRIAL_HOSTNAME" =~ ^[a-z0-9.-]+$ ]] || { echo "TRIAL_HOSTNAME has characters it may not have"; exit 1; }
say() { echo "[setup $(date +%H:%M:%S)] $*"; }
export DEBIAN_FRONTEND=noninteractive
[ "$(uname -m)" = aarch64 ] || say "note: not an Arm server ($(uname -m)); the same steps apply"

say "1 packages"
apt-get update -q >/dev/null
apt-get install -yq docker.io docker-compose-v2 caddy git curl jq python3 python3-requests openssl unattended-upgrades netfilter-persistent iptables-persistent >/dev/null
systemctl enable --now docker >/dev/null
id ubuntu >/dev/null 2>&1 && usermod -aG docker ubuntu

say "2 SSH: key login only"
cat > /etc/ssh/sshd_config.d/10-paris-trial.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
CONF
sshd -t && systemctl reload ssh

say "3 automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

say "4 firewall: only 22, 80, 443 from outside"
for p in 80 443; do
  iptables -C INPUT -p tcp -m state --state NEW --dport "$p" -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp -m state --state NEW --dport "$p" -j ACCEPT
done
netfilter-persistent save >/dev/null 2>&1 || true
# Docker publishes 8080 on every interface and its rules come before INPUT: close it to the outside in DOCKER-USER after every Docker start.
cat > /usr/local/sbin/paris-docker-guard <<'GUARD'
#!/bin/sh
for i in $(seq 1 30); do iptables -L DOCKER-USER >/dev/null 2>&1 && break; sleep 1; done
iptables -C DOCKER-USER ! -i lo -p tcp -m conntrack --ctorigdstport 8080 --ctdir ORIGINAL ! -s 127.0.0.0/8 -j DROP 2>/dev/null \
  || iptables -I DOCKER-USER 1 ! -i lo -p tcp -m conntrack --ctorigdstport 8080 --ctdir ORIGINAL ! -s 127.0.0.0/8 -j DROP
GUARD
chmod 755 /usr/local/sbin/paris-docker-guard
cat > /etc/systemd/system/paris-docker-guard.service <<'UNIT'
[Unit]
Description=Close the program's port 8080 to the outside (Caddy serves 443)
After=docker.service
Requires=docker.service
PartOf=docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/paris-docker-guard
[Install]
WantedBy=docker.service
UNIT
systemctl daemon-reload && systemctl enable --now paris-docker-guard.service >/dev/null

say "5 swap (4 GB) for the first build"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "6 HTTPS: Caddy for $TRIAL_HOSTNAME -> the program on 127.0.0.1:8080"
sed "s/__TRIAL_HOSTNAME__/$TRIAL_HOSTNAME/" "$(dirname "$0")/Caddyfile.tmpl" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null && systemctl reload-or-restart caddy

say "DONE (ports open from outside: 22 80 443)"
