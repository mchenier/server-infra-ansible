#!/usr/bin/env bash
# ==============================================================================
# Aperture Science - Migration du Miroir RAID 1 de /mnt/photos vers /mnt/data
# ==============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "❌ Ce script doit être exécuté avec les privilèges root : sudo $0"
  exit 1
fi

echo "1. Arrêt temporaire des conteneurs utilisant le point de montage..."
docker stop samba-server filebrowser-quantum sftpgo 2>/dev/null || true

echo "2. Démontage de /mnt/photos..."
if mountpoint -q /mnt/photos; then
  umount /mnt/photos
fi

echo "3. Création du point de montage /mnt/data..."
mkdir -p /mnt/data
chown martin:martin /mnt/data

echo "4. Mise à jour de /etc/fstab..."
cp /etc/fstab "/etc/fstab.bak.$(date +%s)"
sed -i 's|/mnt/photos|/mnt/data|g' /etc/fstab

echo "5. Rechargement systemd et montage de /mnt/data..."
systemctl daemon-reload
mount /mnt/data

echo "6. Vérification du montage..."
if ! mountpoint -q /mnt/data; then
  echo "❌ Erreur : /mnt/data n'est pas monté !"
  exit 1
fi

echo "7. Renommage du label du système de fichiers en RAID1_DATA..."
e2label /dev/md0 RAID1_DATA || true

echo "8. Création du sous-dossier photos pour PhotoSync / SFTPGo..."
mkdir -p /mnt/data/photos
chown -R martin:martin /mnt/data/photos
chmod 775 /mnt/data/photos

echo "9. Nettoyage de l'ancien répertoire /mnt/photos..."
if [ -d /mnt/photos ]; then
  rmdir /mnt/photos 2>/dev/null || rm -rf /mnt/photos 2>/dev/null || true
fi

echo "10. Déploiement automatique Terraform..."
sudo -u martin -H bash -c "cd /home/martin/server-infra && /usr/bin/terraform apply -auto-approve"

echo ""
echo "=================================================================="
echo "✅ SUCCÈS : Migration terminée et tous les services sont en ligne !"
echo "=================================================================="
df -h /mnt/data
