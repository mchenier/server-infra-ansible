#!/usr/bin/env bash
# ==============================================================================
# Aperture Science - Configuration & Montage permanent de tous les disques dans /mnt
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ce script doit être exécuté avec les privilèges root : sudo $0"
  exit 1
fi

echo "1. Création des répertoires de montage dans /mnt..."
mkdir -p /mnt/data
mkdir -p /mnt/wd6
mkdir -p /mnt/seagate5
mkdir -p /mnt/wd4
mkdir -p /mnt/lacie
mkdir -p /mnt/smallwd5_1
mkdir -p /mnt/smallwd5_2

# Démontage et suppression de l'ancien dossier/lien usb_wd6
umount /mnt/usb_wd6 2>/dev/null || true
rm -rf /mnt/usb_wd6

echo "2. Mise à jour de /etc/fstab..."
cp /etc/fstab "/etc/fstab.bak.$(date +%s)"

sed -i '\|/mnt/photos|d' /etc/fstab
sed -i '\|/mnt/data|d' /etc/fstab
sed -i '\|/mnt/wd6|d' /etc/fstab
sed -i '\|/mnt/usb_wd6|d' /etc/fstab
sed -i '\|/mnt/seagate5|d' /etc/fstab
sed -i '\|/mnt/wd4|d' /etc/fstab
sed -i '\|/mnt/lacie|d' /etc/fstab
sed -i '\|/mnt/smallwd5_1|d' /etc/fstab
sed -i '\|/mnt/smallwd5_2|d' /etc/fstab

cat << 'EOF' >> /etc/fstab
# Disques de stockage Aperture Homelab (Montage persistant /mnt)
UUID=9246e64a-60b1-4763-bc3d-c95a220ba217 /mnt/data       ext4    defaults,noatime,nofail 0 2
UUID=160840210840026B                      /mnt/wd6        ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
UUID=149271F59271DBA4                      /mnt/seagate5   ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
UUID=F63E69C33E697D8D                      /mnt/wd4        ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
UUID=B6D2A475D2A43B8D                      /mnt/lacie      ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
UUID=DA3EB3C93EB39D47                      /mnt/smallwd5_1 ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
UUID=F096CF2696CEEC62                      /mnt/smallwd5_2 ntfs-3g uid=1000,gid=1000,umask=000,nofail 0 0
EOF

echo "3. Montage de tous les disques..."
systemctl daemon-reload
mount -a

echo "4. Configuration des permissions..."
chown -R martin:martin /mnt/data 2>/dev/null || true
mkdir -p /mnt/data/Martin/Pictures/Photos
chown -R martin:martin /mnt/data/Martin/Pictures/Photos 2>/dev/null || true

echo ""
echo "=================================================================="
echo "✅ SUCCÈS : Tous les disques sont montés dans /mnt !"
echo "=================================================================="
df -h /mnt/data /mnt/wd6 /mnt/seagate5 /mnt/wd4 /mnt/lacie /mnt/smallwd5_1 /mnt/smallwd5_2
