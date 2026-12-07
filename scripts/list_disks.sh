#!/usr/bin/env bash
# ==============================================================================
# 🗄️ Aperture Science - Inventaire et Santé des Disques Physiques
# ==============================================================================
# Affiche la cartographie complète de vos 9 disques (OS, RAID 1 et 6 disques USB)
# ==============================================================================

set -euo pipefail

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}========================================================================================${NC}"
echo -e "${CYAN}${BOLD}🗄️  Aperture Laboratories — Cartographie Matérielle des Disques${NC}"
echo -e "${BOLD}========================================================================================${NC}"

echo -e "\n${BOLD}1. ÉTAT DU SYSTÈME ET DU STOCKAGE (df -h)${NC}"
echo -e "----------------------------------------------------------------------------------------"
df -h -x tmpfs -x devtmpfs -x overlay || true

echo -e "\n${BOLD}2. ÉTAT DU MIROIR RAID 1 LINUX (2x WD Red 2 To)${NC}"
echo -e "----------------------------------------------------------------------------------------"
if [ -f /proc/mdstat ] && grep -q "md" /proc/mdstat; then
  cat /proc/mdstat
  echo ""
  if command -v mdadm &>/dev/null && [ -e /dev/md0 ]; then
    mdadm --detail /dev/md0 2>/dev/null | grep -E "State :|Active Devices :|Working Devices :|Failed Devices :" || true
  fi
else
  echo -e "${YELLOW}ℹ️  Aucune grappe RAID active (/dev/md0 non détecté). Lancez ./scripts/setup_raid1.sh${NC}"
fi

echo -e "\n${BOLD}3. DISQUES PHYSIQUES ET NUMÉROS DE SÉRIE USINE (lsblk)${NC}"
echo -e "----------------------------------------------------------------------------------------"
lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL,SERIAL,MOUNTPOINTS || true

echo -e "\n${BOLD}4. RÉSUMÉ DE VOS 9 DISQUES CONNUS${NC}"
echo -e "----------------------------------------------------------------------------------------"
cat << 'EOF'
• [OS SSD]        ADATA SU635 240 Go     (Série: 2K342L1KKECA)    -> / (Debian OS)
• [RAID 1 - HDD1] WD Red 2 To SATA       (Série: WD-WCC4M7L93E98) -> /dev/md0 (/mnt/data - Miroir RAID 1)
• [RAID 1 - HDD2] WD Red 2 To SATA       (Série: WD-WCC4M1PCLAR9) -> /dev/md0 (/mnt/data - Miroir RAID 1)
• [USB 6 To]      WD My Book 6 To        (Série: WX22D80E6VEX)    -> Label: WD6
• [USB 5 To]      Seagate Portable 5 To  (Série: NACMEHAY)        -> Label: Seagate5
• [USB 5 To]      WD My Passport 5 To    (Série: WX41EA9946VM)    -> Label: SmallWD5_1
• [USB 5 To]      WD My Passport 5 To    (Série: WXQ1EA95SCUM)    -> Label: SmallWD5_2
• [USB 4 To]      WD Elements 4 To       (Série: WCC4E7LKH0HU)    -> Label: WD4
• [USB 1 To]      Hitachi LaCie 1 To     (Série: 801130168383)    -> Label: LaCie
EOF
echo -e "${BOLD}========================================================================================${NC}\n"
