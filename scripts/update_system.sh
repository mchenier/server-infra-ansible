#!/usr/bin/env bash
# ==============================================================================
# 🔄 SCRIPT DE MAINTENANCE & MISES À JOUR DU SERVEUR PORTAL
# ==============================================================================
# Met à jour :
#   1. L'OS Debian (paquets, correctifs de sécurité, Docker engine)
#   2. Les conteneurs Docker (pull des dernières images + Terraform apply)
#   3. Nettoyage des images orphelines et du cache
#
# Utilisation :
#   maj-systeme          # Mise à jour complète (OS + Docker + Nettoyage)
#   maj-systeme --os     # Mise à jour OS Debian uniquement
#   maj-systeme --docker # Mise à jour conteneurs Docker uniquement
#   maj-systeme --clean  # Nettoyage espace disque (images orphelines, cache apt)
#   maj-systeme --check  # Vérifier les mises à jour sans les appliquer
# ==============================================================================

set -e

# Résoudre le chemin réel du script en suivant tous les liens symboliques
SOURCE_PATH="${BASH_SOURCE[0]}"
REAL_SCRIPT="$(readlink -f "$SOURCE_PATH" 2>/dev/null || echo "$SOURCE_PATH")"
SCRIPT_DIR="$(cd "$(dirname "$REAL_SCRIPT")" && pwd)"
INFRA_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

# Sécurité supplémentaire : vérifier l'existence de main.tf
if [ ! -f "${INFRA_DIR}/main.tf" ]; then
  if [ -f "${HOME}/server-infra/main.tf" ]; then
    INFRA_DIR="${HOME}/server-infra"
  elif [ -f "/home/martin/server-infra/main.tf" ]; then
    INFRA_DIR="/home/martin/server-infra"
  fi
fi

# Couleurs
BLUE='\033[0;34m'
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BOLD='\033[1m'
NC='\033[0m'

DO_OS=true
DO_DOCKER=true
DO_CLEAN=true
CHECK_ONLY=false

# Analyse des arguments
for arg in "$@"; do
  case $arg in
    --os)
      DO_OS=true
      DO_DOCKER=false
      DO_CLEAN=false
      ;;
    --docker)
      DO_OS=false
      DO_DOCKER=true
      DO_CLEAN=true
      ;;
    --clean)
      DO_OS=false
      DO_DOCKER=false
      DO_CLEAN=true
      ;;
    --check)
      CHECK_ONLY=true
      ;;
    --help|-h)
      echo -e "${BOLD}Usage : maj-systeme [OPTIONS]${NC}"
      echo "  (sans option)   Mise à jour complète : OS Debian + Docker + Nettoyage"
      echo "  --os            Mettre à jour uniquement l'OS Debian"
      echo "  --docker        Mettre à jour uniquement les conteneurs Docker"
      echo "  --clean         Nettoyer les images Docker orphelines et le cache"
      echo "  --check         Vérifier les mises à jour disponibles sans installer"
      exit 0
      ;;
  esac
done

echo -e "${CYAN}${BOLD}"
echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║      🌀 MAINTENANCE & MISES À JOUR DU SERVEUR PORTAL           ║"
echo "╚══════════════════════════════════════════════════════════════════╝"
echo -e "${NC}"

# ------------------------------------------------------------------------------
# 1. Vérification simple sans appliquer (--check)
# ------------------------------------------------------------------------------
if [ "$CHECK_ONLY" = true ]; then
  echo -e "${BLUE}🔍 Recherche des mises à jour système disponibles...${NC}"
  sudo apt-get update -qq
  UPGRADES=$(apt-get -s upgrade | grep -P "^\d+ upgraded" || true)
  echo -e "${GREEN}📦 Statut paquets Debian : ${UPGRADES}${NC}"

  echo -e "\n${BLUE}🐳 Statut des conteneurs en cours :${NC}"
  sg docker -c "docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'"
  exit 0
fi

# ------------------------------------------------------------------------------
# 2. Mise à jour de l'OS Debian
# ------------------------------------------------------------------------------
if [ "$DO_OS" = true ]; then
  echo -e "${BLUE}${BOLD}[1/3] 🐧 Mise à jour du système d'exploitation Debian...${NC}"
  echo -e "${CYAN}→ Synchronisation des dépôts apt...${NC}"
  sudo apt-get update

  echo -e "\n${CYAN}→ Installation des paquets et correctifs de sécurité...${NC}"
  sudo env DEBIAN_FRONTEND=noninteractive apt-get upgrade -yq

  echo -e "\n${CYAN}→ Suppression des dépendances obsolètes...${NC}"
  sudo apt-get autoremove -yq
  sudo apt-get clean

  echo -e "${GREEN}✓ Système Debian à jour !${NC}\n"
fi

# ------------------------------------------------------------------------------
# 3. Mise à jour des conteneurs Docker via Terraform
# ------------------------------------------------------------------------------
if [ "$DO_DOCKER" = true ]; then
  echo -e "${BLUE}${BOLD}[2/3] 🐳 Mise à jour des conteneurs Docker...${NC}"
  echo -e "${CYAN}→ Téléchargement des dernières versions d'images...${NC}"

  IMAGES=(
    "nginx:alpine"
    "lscr.io/linuxserver/chromium:latest"
    "ich777/luckybackup:latest"
    "drakkan/sftpgo:alpine"
    "qmcgaw/gluetun:latest"
    "lscr.io/linuxserver/qbittorrent:latest"
    "ghcr.io/gtsteffaniak/filebrowser:stable-slim"
    "lscr.io/linuxserver/plex:latest"
    "lscr.io/linuxserver/duplicati:latest"
    "tailscale/tailscale:latest"
    "ghcr.io/home-assistant/home-assistant:stable"
    "lscr.io/linuxserver/duckdns:latest"
    "crazymax/samba:latest"
  )

  for img in "${IMAGES[@]}"; do
    echo -n "  ↓ $img ... "
    sg docker -c "docker pull $img" >/dev/null 2>&1 && echo -e "${GREEN}OK${NC}" || echo -e "${YELLOW}Ignoré${NC}"
  done

  if [ ! -f "${INFRA_DIR}/main.tf" ]; then
    echo -e "${RED}❌ Erreur : Dossier d'infrastructure Terraform introuvable dans '${INFRA_DIR}'.${NC}"
    exit 1
  fi

  echo -e "\n${CYAN}→ Application propre via Terraform (recréation transparente si nouvelle image)...${NC}"
  sg docker -c "terraform -chdir=\"${INFRA_DIR}\" apply -auto-approve"

  echo -e "${GREEN}✓ Conteneurs Docker à jour et synchronisés avec Terraform !${NC}\n"
fi

# ------------------------------------------------------------------------------
# 4. Nettoyage de l'espace disque
# ------------------------------------------------------------------------------
if [ "$DO_CLEAN" = true ]; then
  echo -e "${BLUE}${BOLD}[3/3] 🧹 Nettoyage de l'espace disque...${NC}"
  
  # Nettoyage images orphelines Docker
  echo -e "${CYAN}→ Suppression des anciennes images Docker inutilisées...${NC}"
  sg docker -c "docker image prune -f" || true

  # Nettoyage logs journald de plus de 7 jours (uniquement si OS inclus)
  if [ "$DO_OS" = true ]; then
    echo -e "${CYAN}→ Nettoyage des journaux système (> 7 jours)...${NC}"
    sudo journalctl --vacuum-time=7d >/dev/null 2>&1 || true
  fi

  echo -e "${GREEN}✓ Nettoyage terminé !${NC}\n"
fi

# ------------------------------------------------------------------------------
# 5. Rapport final & Vérification Reboot
# ------------------------------------------------------------------------------
echo -e "${CYAN}══════════════════════════════════════════════════════════════════${NC}"
echo -e "${BOLD}${GREEN}🎉 MAINTENANCE TERMINÉE AVEC SUCCÈS !${NC}"
echo -e "${CYAN}══════════════════════════════════════════════════════════════════${NC}"

# Espace disque disponible
echo -e "\n${BOLD}💾 Espace disque partition racine (/) :${NC}"
df -h / | awk 'NR==1 || NR==2'

# Vérification si un redémarrage est requis (mise à jour du noyau Linux)
if [ -f /var/run/reboot-required ]; then
  echo -e "\n${YELLOW}${BOLD}⚠️  ATTENTION : Un redémarrage du serveur est requis pour activer le nouveau noyau Linux !${NC}"
  if [ -f /var/run/reboot-required.pkgs ]; then
    echo -e "${YELLOW}Paquets concernés :${NC}"
    cat /var/run/reboot-required.pkgs
  fi
  echo -e "${CYAN}Pour redémarrer quand vous le souhaitez : ${BOLD}sudo reboot${NC}"
else
  echo -e "\n${GREEN}✓ Aucun redémarrage requis (le système tourne à 100% sur la dernière version).${NC}"
fi
echo ""
