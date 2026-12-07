#!/usr/bin/env bash
# ==============================================================================
# 🛡️ Aperture Science - Scanner Antivirus Sandbox (ClamAV + SHA256 VirusTotal)
# ==============================================================================
# Usage :
#   scan-sandbox                    # Analyse le fichier le plus récent téléchargé
#   scan-sandbox /chemin/fichier    # Analyse un fichier spécifique
#   scan-sandbox --all              # Analyse tous les fichiers du sas de téléchargement
# ==============================================================================

set -euo pipefail

DOWNLOADS_DIR="/home/martin/portal_data/sandbox_browser/downloads"

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}==================================================================${NC}"
echo -e "${CYAN}${BOLD}🧪 Aperture Laboratories — Scanner de Quarantaine Sandbox${NC}"
echo -e "${BOLD}==================================================================${NC}"

# Déterminer la cible à analyser
TARGET="${1:-}"

if [[ -z "$TARGET" ]]; then
  # Trouver le fichier le plus récemment modifié dans le dossier downloads
  TARGET="$(find "$DOWNLOADS_DIR" -type f -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -n1 | cut -d' ' -f2- || true)"
  if [[ -z "$TARGET" ]]; then
    echo -e "${YELLOW}ℹ️  Aucun fichier trouvé dans le sas de téléchargement :${NC}"
    echo -e "   $DOWNLOADS_DIR"
    echo -e "Téléchargez un fichier dans Chromium (port 3001) puis relancez cette commande."
    exit 0
  fi
  echo -e "Cible auto-détectée (dernier fichier) : ${BOLD}$(basename "$TARGET")${NC}"
elif [[ "$TARGET" == "--all" ]]; then
  TARGET="$DOWNLOADS_DIR"
  echo -e "Cible : ${BOLD}Tout le répertoire du sas Sandbox${NC}"
else
  if [[ ! -e "$TARGET" ]]; then
    # Vérifier s'il est relatif au dossier Downloads
    if [[ -e "${DOWNLOADS_DIR}/${TARGET}" ]]; then
      TARGET="${DOWNLOADS_DIR}/${TARGET}"
    else
      echo -e "${RED}[ERREUR] Le fichier ou dossier spécifié n'existe pas : ${TARGET}${NC}"
      exit 1
    fi
  fi
  echo -e "Cible spécifiée : ${BOLD}$TARGET${NC}"
fi

echo ""

# Si c'est un fichier individuel, afficher les métadonnées et le lien VirusTotal
if [[ -f "$TARGET" ]]; then
  FILE_SIZE="$(du -h "$TARGET" | cut -f1)"
  FILE_TYPE="$(file -b "$TARGET" 2>/dev/null || echo "Inconnu")"

  echo -e "${BLUE}📁 Fichier :${NC} ${BOLD}$(basename "$TARGET")${NC} (${FILE_SIZE})"
  echo -e "${BLUE}🔍 Type MIME réel :${NC} ${FILE_TYPE}"

  echo -e "${BLUE}⏳ Calcul du Hash SHA256 en cours...${NC}"
  SHA256="$(sha256sum "$TARGET" | awk '{print $1}')"
  echo -e "${BLUE}🔑 Hash SHA256 :${NC} ${BOLD}${SHA256}${NC}"
  echo ""
  echo -e "${CYAN}🌐 Verdict VirusTotal instantané (0 Mo téléversé, basé sur le hash) :${NC}"
  echo -e "👉 ${BOLD}https://www.virustotal.com/gui/file/${SHA256}${NC}"
  echo -e "   (Ouvrez ce lien pour voir l'avis des 70 moteurs antivirus)"
  echo ""
fi

# Analyse locale ClamAV
echo -e "${BLUE}🛡️  Lancement du scan ClamAV local approfondi...${NC}"
echo -e "   (Inspection des 3.6+ millions de signatures de virus, archives et exécutables)"
echo -e "------------------------------------------------------------------"

SCAN_EXIT=0

if command -v clamscan &>/dev/null; then
  # Mode 1 : ClamAV natif sur l'hôte
  clamscan -r -i --max-filesize=2000M --max-scansize=2000M "$TARGET" || SCAN_EXIT=$?
else
  # Mode 2 : ClamAV containerisé éphémère (sans installation requise)
  TARGET_BASENAME="$(basename "$TARGET")"
  DOCKER_RUN="docker run"
  if ! docker ps &>/dev/null && command -v sg &>/dev/null; then
    DOCKER_RUN="sg docker -c \"docker run"
  fi

  if [[ "$DOCKER_RUN" == *"sg docker"* ]]; then
    if [[ -f "$TARGET" ]]; then
      sg docker -c "docker run --rm --entrypoint clamscan -v '$DOWNLOADS_DIR:/scandir:ro' clamav/clamav:stable -i --max-filesize=2000M --max-scansize=2000M '/scandir/${TARGET_BASENAME}'" || SCAN_EXIT=$?
    else
      sg docker -c "docker run --rm --entrypoint clamscan -v '$DOWNLOADS_DIR:/scandir:ro' clamav/clamav:stable -r -i --max-filesize=2000M --max-scansize=2000M /scandir" || SCAN_EXIT=$?
    fi
  else
    if [[ -f "$TARGET" ]]; then
      docker run --rm --entrypoint clamscan \
        -v "$DOWNLOADS_DIR:/scandir:ro" \
        clamav/clamav:stable \
        -i --max-filesize=2000M --max-scansize=2000M "/scandir/${TARGET_BASENAME}" || SCAN_EXIT=$?
    else
      docker run --rm --entrypoint clamscan \
        -v "$DOWNLOADS_DIR:/scandir:ro" \
        clamav/clamav:stable \
        -r -i --max-filesize=2000M --max-scansize=2000M /scandir || SCAN_EXIT=$?
    fi
  fi
fi

echo -e "------------------------------------------------------------------"

if [ "$SCAN_EXIT" -eq 0 ]; then
  echo -e "${GREEN}${BOLD}✅ VERDICT : FICHIER SAIN / AUCUN VIRUS DÉTECTÉ${NC}"
  echo ""
  echo -e "👉 Vous pouvez récupérer ce fichier en toute sécurité sur votre PC physique :"
  if [[ -f "$TARGET" ]]; then
    echo -e "   Partage Windows : ${BOLD}\\\\portal\\sandbox\\$(basename "$TARGET")${NC}"
  else
    echo -e "   Partage Windows : ${BOLD}\\\\portal\\sandbox${NC}"
  fi
elif [ "$SCAN_EXIT" -eq 1 ]; then
  echo -e "${RED}${BOLD}🚨 ALERTE : MENACE DÉTECTÉE PAR CLAMAV !${NC}"
  echo ""
  echo -e "${YELLOW}⚠️  Recommandation : Ne transférez PAS ce fichier sur votre PC physique.${NC}"
  echo -e "   Pour purger la sandbox et les téléchargements : ${BOLD}./scripts/reset_sandbox.sh --all${NC}"
else
  echo -e "${YELLOW}ℹ️  Scan terminé avec le code d'état ${SCAN_EXIT}.${NC}"
fi

echo -e "${BOLD}==================================================================${NC}"
