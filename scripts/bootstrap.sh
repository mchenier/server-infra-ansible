#!/usr/bin/env bash
# ==============================================================================
# Portal Homelab - Minimal Ansible Bootstrap (Debian)
# ==============================================================================
# Installs only the minimum prerequisites needed to run the Ansible playbooks:
#   1. APT prerequisites (ansible, python3-docker, python3-bcrypt, git, curl)
#   2. Required Ansible Galaxy collections (requirements.yml)
#   3. Optionally runs playbooks/bootstrap.yml when passed --run
# ==============================================================================

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "[ERROR] Run with sudo: sudo $0 [--run]" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
  REAL_USER="${SUDO_USER}"
elif id "martin" >/dev/null 2>&1; then
  REAL_USER="martin"
else
  REAL_USER="$(logname 2>/dev/null || echo "root")"
fi

echo "==> 1/2 Installing minimal APT packages for Ansible..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  ansible \
  python3-docker \
  python3-bcrypt \
  git \
  curl \
  ca-certificates \
  sudo

echo "==> 2/2 Installing Ansible collections from requirements.yml for '${REAL_USER}'..."
if [ "${REAL_USER}" != "root" ]; then
  sudo -u "${REAL_USER}" -H ansible-galaxy collection install -r "${REPO_DIR}/requirements.yml"
else
  ansible-galaxy collection install -r "${REPO_DIR}/requirements.yml"
fi

if [ "${1:-}" = "--run" ]; then
  echo "==> Running playbooks/bootstrap.yml..."
  cd "${REPO_DIR}"
  if [ "${REAL_USER}" != "root" ]; then
    sudo -u "${REAL_USER}" -H ansible-playbook playbooks/bootstrap.yml --ask-become-pass
  else
    ansible-playbook playbooks/bootstrap.yml
  fi
fi

echo ""
echo "[OK] Ansible prerequisites installed."
echo "Next steps:"
echo "  cd ${REPO_DIR}"
echo "  ansible-playbook playbooks/bootstrap.yml --ask-become-pass   # On a fresh host"
echo "  ansible-playbook playbooks/site.yml --check --diff           # Dry-run check"
echo "  ansible-playbook playbooks/site.yml                          # Deploy services"
