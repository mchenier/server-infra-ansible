#!/usr/bin/env bash
# ==============================================================================
# Aperture Science - Disposable Sandbox Browser Quick Reset
# ==============================================================================
# Usage: ./scripts/reset_sandbox.sh [--all]
#   Sans argument: Réinitialise le profil et le cache du navigateur.
#   Avec --all   : Réinitialise le profil ET vide le dossier de téléchargements.
# ==============================================================================

set -euo pipefail

SANDBOX_DIR="/home/martin/portal_data/sandbox_browser"
CONTAINER_NAME="sandbox-browser"

echo "=========================================================="
echo " [Aperture Laboratories] Réinitialisation Sandbox Browser "
echo "=========================================================="

run_docker() {
  if docker ps >/dev/null 2>&1; then
    docker "$@"
  else
    sg docker -c "docker $(printf ' %q' "$@")"
  fi
}

if ! run_docker ps -a --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
  echo "⚠️ Le conteneur ${CONTAINER_NAME} n'existe pas encore."
  exit 1
fi

echo "1. Arrêt du conteneur ${CONTAINER_NAME}..."
run_docker stop "${CONTAINER_NAME}" || true

echo "2. Purge du profil navigateur (${SANDBOX_DIR}/config)..."
rm -rf "${SANDBOX_DIR}/config"
mkdir -p "${SANDBOX_DIR}/config"

if [[ "${1:-}" == "--all" ]]; then
  echo "3. Purge du dossier Sas de téléchargement (${SANDBOX_DIR}/downloads)..."
  rm -rf "${SANDBOX_DIR}/downloads"
  mkdir -p "${SANDBOX_DIR}/downloads"
else
  echo "3. Dossier de téléchargements conservé (${SANDBOX_DIR}/downloads)."
  echo "   (Passez --all pour vider aussi les téléchargements)"
fi

mkdir -p "${SANDBOX_DIR}/downloads"
chmod -R 775 "${SANDBOX_DIR}"

echo "4. Redémarrage du conteneur ${CONTAINER_NAME} à neuf..."
run_docker start "${CONTAINER_NAME}"

echo ""
echo "✅ SUCCÈS : Navigateur Sandbox réinitialisé à l'état d'usine !"
echo "👉 Accès : http://portal:3000"
echo "=========================================================="
