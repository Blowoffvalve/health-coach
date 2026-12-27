#!/bin/bash
# Prepares a new Ubuntu server for the coach, as root; from the Mac: `server/cloud.sh setup`. Safe to run again.
# Makes the `coach` account (same SSH keys as root), installs Docker, lets in only SSH and web traffic, turns off SSH
# passwords, and keeps the system updated by itself.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "setup-cloud.sh: run as root" >&2; exit 2; }
# Before anything else: turning passwords off without a key would lock everyone out.
[ -s /root/.ssh/authorized_keys ] || { echo "setup-cloud.sh: root has no SSH key; add yours first" >&2; exit 2; }

echo "== Packages"
export DEBIAN_FRONTEND=noninteractive
mkdir -p /etc/docker
# Container logs would otherwise grow until the disk is full.
echo '{"log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}}' > /etc/docker/daemon.json
# A machine just made is still updating itself.
if command -v cloud-init > /dev/null; then cloud-init status --wait || true; fi
apt-get -o DPkg::Lock::Timeout=300 update -q
apt-get -o DPkg::Lock::Timeout=300 install -qy docker.io docker-compose-v2 docker-buildx curl python3 rsync ufw unattended-upgrades
systemctl enable --now docker

echo "== Account"
id coach > /dev/null 2>&1 || useradd --create-home --shell /bin/bash coach
install -d -o coach -g coach -m 700 /home/coach/.ssh
install -o coach -g coach -m 600 /root/.ssh/authorized_keys /home/coach/.ssh/authorized_keys
echo 'coach ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/coach
chmod 440 /etc/sudoers.d/coach
visudo -cqf /etc/sudoers.d/coach
install -d -m 755 /srv/appdata

echo "== Only SSH (keys only) and web traffic"
# Named to come first: sshd takes the first value it reads.
echo 'PasswordAuthentication no' > /etc/ssh/sshd_config.d/10-coach.conf
sshd -t
systemctl reload ssh
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

echo "== Updates by themselves, with a restart when one needs it"
cat > /etc/apt/apt.conf.d/52coach <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "03:30";
CONF
# Every deploy leaves the image it replaced.
printf '#!/bin/sh\ndocker image prune -f > /dev/null\n' > /etc/cron.weekly/coach-docker-prune
chmod 755 /etc/cron.weekly/coach-docker-prune
echo "Ready. Next: server/cloud.sh deploy"
