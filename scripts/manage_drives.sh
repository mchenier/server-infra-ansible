#!/usr/bin/env bash
export PATH="/home/martin/.local/bin:$PATH"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "${DIR}/manage_drives.py" "$@"
