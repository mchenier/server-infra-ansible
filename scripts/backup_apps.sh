#!/usr/bin/env bash
# ==============================================================================
# Portal Homelab - Application Backup Script
# Creates consistent, timestamped backups of apps with native config/database states
# ==============================================================================
set -euo pipefail

BASE_DIR="/home/martin/portal_data"
BACKUP_DIR="/mnt/wd6/backups"
TIMESTAMP="$(date +'%Y-%m-%d_%H%M%S')"
KEEP_DAYS=7

if [ ! -d "/mnt/wd6" ]; then
    echo "ERREUR : /mnt/wd6 n'est pas monté !" >&2
    exit 1
fi
mkdir -p "${BACKUP_DIR}"

backup_sqlite() {
    local src="$1"
    local dst="$2"
    if [ -f "${src}" ]; then
        python3 -c "import sqlite3; s=sqlite3.connect('${src}'); d=sqlite3.connect('${dst}'); s.backup(d); d.close(); s.close()"
    fi
}

echo "=========================================================="
echo " Starting Portal Applications Backup: ${TIMESTAMP}"
echo " Destination: ${BACKUP_DIR}"
echo "=========================================================="

# 1. Home Assistant
# Native HA backups are created via Web UI: Settings -> System -> Backups
echo "[1/4] Home Assistant..."
mkdir -p "${BACKUP_DIR}/homeassistant"
if [ -d "${BASE_DIR}/homeassistant/config/backups" ]; then
    cp -u "${BASE_DIR}/homeassistant/config/backups"/*.tar "${BACKUP_DIR}/homeassistant/" 2>/dev/null || true
fi
HA_TAR_COUNT=$(find "${BACKUP_DIR}/homeassistant" -name "*.tar" 2>/dev/null | wc -l || true)
echo "  -> Found ${HA_TAR_COUNT} Home Assistant .tar backup(s)."

# 2. SFTPGo (Users, Folders, Virtual permissions)
echo "[2/4] SFTPGo..."
mkdir -p "${BACKUP_DIR}/sftpgo"
if [ -f "${BASE_DIR}/sftpgo/config/sftpgo.db" ]; then
    backup_sqlite "${BASE_DIR}/sftpgo/config/sftpgo.db" "${BACKUP_DIR}/sftpgo/sftpgo_${TIMESTAMP}.db"
    cp -f "${BASE_DIR}/sftpgo/config"/id_* "${BACKUP_DIR}/sftpgo/" 2>/dev/null || true
    echo "  -> SFTPGo database and host keys backed up."
fi

# 3. Plex Media Server Database (Option B: Watch history & metadata backup)
echo "[3/4] Plex Media Server..."
mkdir -p "${BACKUP_DIR}/plex"
PLEX_DB_DIR="${BASE_DIR}/plex/config/Library/Application Support/Plex Media Server/Plug-in Support/Databases"
if [ -f "${PLEX_DB_DIR}/com.plexapp.plugins.library.db" ]; then
    backup_sqlite "${PLEX_DB_DIR}/com.plexapp.plugins.library.db" "${BACKUP_DIR}/plex/plex_library_${TIMESTAMP}.db"
    backup_sqlite "${PLEX_DB_DIR}/com.plexapp.plugins.library.blobs.db" "${BACKUP_DIR}/plex/plex_blobs_${TIMESTAMP}.db"
    echo "  -> Plex library and blobs SQLite databases backed up."
fi

# 4. Duplicati (Database & configurations)
echo "[4/4] Duplicati..."
mkdir -p "${BACKUP_DIR}/duplicati"
if [ -f "${BASE_DIR}/duplicati/config/Duplicati-server.sqlite" ]; then
    backup_sqlite "${BASE_DIR}/duplicati/config/Duplicati-server.sqlite" "${BACKUP_DIR}/duplicati/Duplicati-server_${TIMESTAMP}.sqlite"
    echo "  -> Duplicati server configuration database backed up."
fi

# 5. Retention Cleanup: delete backups older than KEEP_DAYS (except native HA backups)
echo "----------------------------------------------------------"
echo "Cleaning up snapshots on /mnt/wd6/backups older than ${KEEP_DAYS} days..."
find "${BACKUP_DIR}/sftpgo" -name "sftpgo_*.db" -mtime +${KEEP_DAYS} -delete 2>/dev/null || true
find "${BACKUP_DIR}/plex" -name "plex_*.db" -mtime +${KEEP_DAYS} -delete 2>/dev/null || true
find "${BACKUP_DIR}/duplicati" -name "Duplicati-server_*.sqlite" -mtime +${KEEP_DAYS} -delete 2>/dev/null || true

echo "=========================================================="
echo " All Application Backups Completed Successfully!"
echo " Stored on external drive: ${BACKUP_DIR}"
echo "=========================================================="
