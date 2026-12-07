#!/usr/bin/env bash
set -e

# Aperture Science - Plex Migration Wrapper
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -z "$1" ]; then
  echo "Usage: $0 <path_to_plex_backup.zip_or_folder>"
  echo "Example: $0 /media/usb/plex_backup.zip"
  exit 1
fi

python3 "${SCRIPT_DIR}/migrate_plex.py" "$1"
