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
if [ "${PARIS_GOING_BACK:-}" = 1 ]; then      # D-149: the update service is going back to this version: its packages are here, the internet may not be
  say "going back: packages left as they are"
else
  apt-get update -q >/dev/null
  apt-get install -yq docker.io docker-compose-v2 caddy git curl jq python3 python3-requests openssl unattended-upgrades netfilter-persistent iptables-persistent >/dev/null
fi
systemctl enable --now docker >/dev/null
id ubuntu >/dev/null 2>&1 && usermod -aG docker ubuntu
printf '#!/bin/sh\nexec bash /home/ubuntu/paris/deploy/trial/pw_tty.sh\n' > /usr/local/bin/paris-password; chmod 755 /usr/local/bin/paris-password   # he types: ssh -t ubuntu@<IP> paris-password
# the one-time first-password page (opened only on purpose: sudo paris-first-password-open; confirmed: paris-first-password-confirm <number>)
printf '#!/bin/sh\nexec bash /home/ubuntu/paris/deploy/trial/first_password/fp_open.sh\n' > /usr/local/bin/paris-first-password-open
printf '#!/bin/sh\nexec bash /home/ubuntu/paris/deploy/trial/first_password/fp_confirm.sh "$@"\n' > /usr/local/bin/paris-first-password-confirm
printf '#!/bin/sh\nexec bash /home/ubuntu/paris/deploy/trial/first_password/fp_open.sh --cashier\n' > /usr/local/bin/paris-cashier-password-open   # 24 Dec: one fake cashier
chmod 755 /usr/local/bin/paris-first-password-open /usr/local/bin/paris-first-password-confirm /usr/local/bin/paris-cashier-password-open
id paris-fp >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin paris-fp
install -d -o paris-fp -g ubuntu -m 2775 /var/lib/paris-trial/fp                   # the page's open file (read by Caddy) and its done mark; ubuntu may remove them
install -d -o paris-fp -g ubuntu -m 2770 /var/lib/paris-trial/fp-confirm            # the confirm channel: ubuntu writes, paris-fp reads
# review of f2c11d2 (M1): whose turn it is (written by fp_open.sh as root) and each opening's used mark (written by the two tools as ubuntu):
# places the page's user cannot write, so the tools never trust the page user's own folder (deploy/trial/fp_guard.sh)
install -d -o root -g root -m 755 /var/lib/paris-trial/fp-turn
install -d -o ubuntu -g ubuntu -m 755 /var/lib/paris-trial/fp-used
if [ -e /var/lib/paris-trial/fp/password-set ] && [ ! -e /var/lib/paris-trial/fp-used/owner ]; then   # set through the page before this update
  install -o ubuntu -g ubuntu -m 644 /dev/null /var/lib/paris-trial/fp-used/owner
fi
install -d -o root -g root -m 755 /usr/local/lib/paris-fp
install -o root -g root -m 644 "$(dirname "$0")/first_password/service.py" /usr/local/lib/paris-fp/service.py
printf '%s\n' 'paris-fp ALL=(ubuntu) NOPASSWD: /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_owner_password.sh' \
  'paris-fp ALL=(ubuntu) NOPASSWD: /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_cashier_password.sh' > /etc/sudoers.d/paris-fp.tmp
chmod 440 /etc/sudoers.d/paris-fp.tmp && visudo -cf /etc/sudoers.d/paris-fp.tmp >/dev/null && mv /etc/sudoers.d/paris-fp.tmp /etc/sudoers.d/paris-fp \
  || { rm -f /etc/sudoers.d/paris-fp.tmp; echo "STOP: the sudo rule for the first-password page"; exit 1; }
install -m 644 "$(dirname "$0")/first_password/paris-first-password.service" /etc/systemd/system/paris-first-password.service
systemctl daemon-reload

say "2 SSH: key login only"
cat > /etc/ssh/sshd_config.d/10-paris-trial.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
CONF
sshd -t && systemctl try-reload-or-restart ssh

say "3 automatic security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

say "4 firewall: only 22, 80, 443 from outside"
IF=$(ip -o -4 route show to default | awk '{print $5; exit}')
[ -n "$IF" ] || { echo "no default route interface"; exit 1; }
for p in 80 443; do
  iptables -C INPUT -p tcp -m state --state NEW --dport "$p" -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp -m state --state NEW --dport "$p" -j ACCEPT
done
# Saved for reboots by editing the image's own rules file (never netfilter-persistent save: it would also save Docker's chains, review M2)
R=/etc/iptables/rules.v4
if [ -f "$R" ]; then
  for p in 80 443; do
    line="-A INPUT -p tcp -m state --state NEW -m tcp --dport $p -j ACCEPT"
    grep -qxF -- "$line" "$R" || sed -i "0,/^-A INPUT -j REJECT/s//$(printf '%s' "$line" | sed 's/[\/&]/\\&/g')\n-A INPUT -j REJECT/" "$R"
    grep -qxF -- "$line" "$R" || { echo "could not save the rule for $p"; exit 1; }
  done
fi
# Belt and braces: the program's web port is bound to 127.0.0.1 (TRIAL_BIND_LOCAL); this also drops any outside connection to it (review M3)
cat > /usr/local/sbin/paris-docker-guard <<GUARD
#!/bin/sh
for i in \$(seq 1 30); do iptables -L DOCKER-USER >/dev/null 2>&1 && break; sleep 1; done
iptables -C DOCKER-USER -i $IF -p tcp -m conntrack --ctorigdstport 8080 --ctdir ORIGINAL -j DROP 2>/dev/null \\
  || iptables -I DOCKER-USER 1 -i $IF -p tcp -m conntrack --ctorigdstport 8080 --ctdir ORIGINAL -j DROP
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
RemainAfterExit=yes
ExecStart=/usr/local/sbin/paris-docker-guard
[Install]
WantedBy=docker.service
UNIT
systemctl daemon-reload && systemctl enable --now paris-docker-guard.service >/dev/null
systemctl restart paris-docker-guard.service

say "5 swap (4 GB) for the first build"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "6 HTTPS: Caddy for $TRIAL_HOSTNAME -> a holding page until the copy is built and locked, then the program on 127.0.0.1:8080"
install -d -o ubuntu -g ubuntu -m 755 /var/lib/paris-trial      # trial_up.sh (as ubuntu) writes /var/lib/paris-trial/open as its last step
sed "s/__TRIAL_HOSTNAME__/$TRIAL_HOSTNAME/" "$(dirname "$0")/Caddyfile.tmpl" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null && systemctl reload-or-restart caddy

say "7 the trial copy starts again after a reboot or a Docker update"
printf 'TRIAL_HOSTNAME=%s\n' "$TRIAL_HOSTNAME" > /etc/paris-trial.env && chmod 644 /etc/paris-trial.env
# review of f2c11d2 (M2): after an update that stopped once the new program was in the containers, bootstrap.sh puts the OLD commit back on disk,
# so the start after a reboot may run old code that does not know the mark. This check lives outside the checkout and says it first.
cat > /usr/local/sbin/paris-trial-half-check <<'HALF'
#!/bin/sh
if [ -f lab_state/update_incomplete ]; then
  echo "HALF-UPDATED: an update to commit $(head -c 40 lab_state/update_incomplete) stopped after the new program went into the containers and the database was migrated; the checkout on disk may be the older commit. Run the same update again (safe), or restore the backup taken at its start with the older commit, then rm /home/ubuntu/paris/lab_state/update_incomplete."
fi
exit 0
HALF
chmod 755 /usr/local/sbin/paris-trial-half-check
cat > /etc/systemd/system/paris-trial.service <<'UNIT'
[Unit]
Description=PARIS trial copy (fake data): start it again after a reboot
After=docker.service network-online.target paris-docker-guard.service
Wants=network-online.target
[Service]
Type=oneshot
User=ubuntu
EnvironmentFile=/etc/paris-trial.env
WorkingDirectory=/home/ubuntu/paris
ExecStartPre=-/usr/local/sbin/paris-trial-half-check
# D-149: while an update is under way or stuck, a start after a reboot opens nothing (no "-": the unit fails); the update service then
# finishes or goes back by itself, and starts the program itself
ExecStartPre=+/usr/bin/test ! -e /var/lib/paris-update/current.json
ExecStartPre=+/usr/bin/test ! -e /var/lib/paris-update/stuck
ExecStart=/usr/bin/bash deploy/trial/trial_up.sh --start
TimeoutStartSec=1800
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload && systemctl enable paris-trial.service >/dev/null

say "8 the update service of the owner's «ركّب التحديث» button (D-149; root only, outside the checkout)"
# never `systemctl restart` or `stop` paris-update.service here: during an update this script runs INSIDE it
install -d -o root -g root -m 700 /var/lib/paris-update
install -d -o root -g root -m 755 /usr/local/lib/paris-update
# review 1 #4: during an update (current.json there) this script runs inside the service: the running, tested service.py stays, so a cut is
# brought back by the version that started the update; the new one waits beside it as service.py.next, for the service to put in place
# once the update ended well (the server thread's side: done OK moves service.py.next over service.py)
if [ -e /var/lib/paris-update/current.json ]; then
  install -o root -g root -m 644 "$(dirname "$0")/update_service/service.py" /usr/local/lib/paris-update/service.py.next
  echo "INFO the update service itself is replaced after this update ends well, not during it"
else
  install -o root -g root -m 644 "$(dirname "$0")/update_service/service.py" /usr/local/lib/paris-update/service.py
fi
install -o root -g root -m 644 "$(dirname "$0")/update_service/paris-update.service" "$(dirname "$0")/update_service/paris-update.timer" /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now paris-update.timer >/dev/null

say "DONE (ports open from outside: 22 80 443)"
