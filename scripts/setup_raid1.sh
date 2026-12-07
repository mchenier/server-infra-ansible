#!/usr/bin/env bash
# ==============================================================================
# 🛡️ Aperture Science - Initialisation du Miroir RAID 1 Photos (2x WD Red 2 To)
# ==============================================================================
# Ce script configure automatiquement le miroir RAID 1 dédié aux PHOTOS sous Debian :
# 1. Détecte les deux disques WD Red par leurs numéros de série usine :
#    - Disque 1 : WD-WCC4M7L93E98 (WDC WD20EFRX-68EUZN0 2 To)
#    - Disque 2 : WD-WCC4M1PCLAR9 (WDC WD20EFRX-68EUZN0 2 To)
# 2. Crée la grappe RAID 1 /dev/md0 via mdadm
# 3. Formate le volume en ext4 avec le label 'RAID1_DATA'
# 4. Configure /etc/fstab et /etc/mdadm/mdadm.conf pour montage automatique au boot
# 5. Monte le volume sur /mnt/data (Miroir RAID 1 Données et Photos)
# ==============================================================================

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}==================================================================${NC}"
echo -e "${CYAN}${BOLD}📸 Aperture Laboratories — Miroir RAID 1 DÉDIÉ DATA (2x WD Red)${NC}"
echo -e "${BOLD}==================================================================${NC}"

if [ "$(id -u)" -ne 0 ]; then
  echo -e "${RED}[ERREUR] Ce script doit être exécuté avec les privilèges root : sudo $0${NC}"
  exit 1
fi

REAL_USER="${SUDO_USER:-$(logname 2>/dev/null || echo "martin")}"
MOUNT_POINT="/mnt/data"

# Numéros de série cibles de vos deux disques WD Red
SERIAL_1="WCC4M7L93E98"
SERIAL_2="WCC4M1PCLAR9"

# 1. Vérifier si le miroir est déjà monté
if mountpoint -q "$MOUNT_POINT"; then
  echo -e "${GREEN}✅ Le miroir RAID 1 Photos est déjà configuré et monté sur ${MOUNT_POINT}.${NC}"
  df -h "$MOUNT_POINT"
  exit 0
fi

# 2. Détection automatique des deux disques par ID matériel
echo -e "${BLUE}1. Recherche des deux disques WD Red 2 To par numéro de série...${NC}"

DISK1="$(ls -1 /dev/disk/by-id/*${SERIAL_1}* 2>/dev/null | grep -v "\-part" | head -n1 || true)"
DISK2="$(ls -1 /dev/disk/by-id/*${SERIAL_2}* 2>/dev/null | grep -v "\-part" | head -n1 || true)"

if [[ -z "$DISK1" ]] || [[ -z "$DISK2" ]]; then
  echo -e "${RED}[ERREUR] Impossible de trouver les deux disques WD Red branchés :${NC}"
  echo -e "  - Disque 1 (${SERIAL_1}) : ${DISK1:-Introuvable}"
  echo -e "  - Disque 2 (${SERIAL_2}) : ${DISK2:-Introuvable}"
  echo ""
  echo -e "${YELLOW}Vérifiez que les câbles SATA et d'alimentation des deux disques sont bien branchés.${NC}"
  echo -e "Disques actuellement détectés sur la machine :"
  lsblk -o NAME,SIZE,MODEL,SERIAL
  exit 1
fi

echo -e "${GREEN}Disque 1 détecté :${NC} $DISK1 (Série: $SERIAL_1)"
echo -e "${GREEN}Disque 2 détecté :${NC} $DISK2 (Série: $SERIAL_2)"
echo ""

# 3. Confirmation de sécurité avant effacement
echo -e "${YELLOW}${BOLD}⚠️  ATTENTION : Cette opération va écraser les anciennes données Windows Storage Spaces${NC}"
echo -e "${YELLOW}sur ces deux disques pour créer le miroir Linux natif /dev/md0 dédié aux PHOTOS.${NC}"
echo -e "Assurez-vous d'avoir bien copié vos fichiers sur votre disque USB externe !"
echo ""
read -p "Voulez-vous procéder à la création du RAID 1 Photos ? (tapez 'oui' pour confirmer) : " CONFIRM

if [[ "$CONFIRM" != "oui" ]]; then
  echo -e "${RED}Opération annulée par l'utilisateur.${NC}"
  exit 0
fi

echo ""
echo -e "${BLUE}2. Arrêt d'éventuelles grappes existantes et démontage...${NC}"
umount "$MOUNT_POINT" 2>/dev/null || true
mdadm --stop /dev/md0 2>/dev/null || true
mdadm --stop /dev/md/* 2>/dev/null || true

echo -e "${BLUE}3. Nettoyage complet des tables de partitions et superblocs résiduels...${NC}"
# Nettoyer les signatures des partitions enfants éventuelles
wipefs -af "${DISK1}"* 2>/dev/null || true
wipefs -af "${DISK2}"* 2>/dev/null || true

# Réinitialiser les premiers Mo pour détruire la table MBR/GPT Windows
dd if=/dev/zero of="$DISK1" bs=1M count=50 status=none 2>/dev/null || true
dd if=/dev/zero of="$DISK2" bs=1M count=50 status=none 2>/dev/null || true

# Nettoyer les superblocs mdadm
mdadm --zero-superblock "$DISK1" 2>/dev/null || true
mdadm --zero-superblock "$DISK2" 2>/dev/null || true

# Informer le noyau des changements de partitions
blockdev --rereadpt "$DISK1" 2>/dev/null || true
blockdev --rereadpt "$DISK2" 2>/dev/null || true
udevadm settle 2>/dev/null || true

echo -e "${BLUE}4. Création de la grappe RAID 1 /dev/md0...${NC}"
mdadm --create /dev/md0 --level=1 --raid-devices=2 --metadata=1.2 --force --run "$DISK1" "$DISK2"
udevadm settle 2>/dev/null || true

echo -e "${BLUE}5. Formatage du volume en ext4 (Label: RAID1_PHOTOS)...${NC}"
mkfs.ext4 -F -L RAID1_PHOTOS /dev/md0
udevadm settle 2>/dev/null || true

echo -e "${BLUE}6. Configuration de la persistance au démarrage (/etc/mdadm/mdadm.conf)...${NC}"
mkdir -p /etc/mdadm
# Supprimer toute ancienne entrée /dev/md0 (commentée ou orpheline)
if [ -f /etc/mdadm/mdadm.conf ]; then
  sed -i '/\/dev\/md0/d' /etc/mdadm/mdadm.conf
fi
# Insérer la grappe active
mdadm --detail --scan | grep "/dev/md0" >> /etc/mdadm/mdadm.conf
update-initramfs -u

echo -e "${BLUE}7. Création du point de montage et configuration /etc/fstab...${NC}"
mkdir -p "$MOUNT_POINT"

# Nettoyer toute ancienne ligne /mnt/photos dans /etc/fstab
sed -i '\|'"$MOUNT_POINT"'|d' /etc/fstab

# Montage robuste par UUID de la grappe RAID
MD_UUID="$(blkid -s UUID -o value /dev/md0 2>/dev/null || true)"
if [[ -n "$MD_UUID" ]]; then
  echo "UUID=${MD_UUID} $MOUNT_POINT ext4 defaults,noatime,nofail 0 2" >> /etc/fstab
else
  echo "/dev/md0 $MOUNT_POINT ext4 defaults,noatime,nofail 0 2" >> /etc/fstab
fi

mount -a

echo -e "${BLUE}8. Configuration des permissions pour l'utilisateur ${REAL_USER}...${NC}"
chown -R "${REAL_USER}:${REAL_USER}" "$MOUNT_POINT"
chmod -R 775 "$MOUNT_POINT"

echo ""
echo -e "${BOLD}==================================================================${NC}"
echo -e "${GREEN}${BOLD}🎉 SUCCÈS : Miroir RAID 1 Data opérationnel et monté sur ${MOUNT_POINT} !${NC}"
echo -e "${BOLD}==================================================================${NC}"
echo ""
df -h "$MOUNT_POINT"
echo ""
echo -e "👉 Le volume Miroir RAID 1 est opérationnel :"
echo -e "   - Point de montage Linux : ${BOLD}${MOUNT_POINT}${NC}"
echo -e "   - Partage Windows Samba  : ${BOLD}\\\\portal\\data${NC}"
echo -e "   - Synchronisation mobile  : ${BOLD}PhotoSync / SFTPGo vers /photos${NC}"
echo ""
echo -e "👉 Vous pouvez maintenant gérer vos données et lancer : ${BOLD}terraform apply${NC}"
echo -e "${BOLD}==================================================================${NC}"
