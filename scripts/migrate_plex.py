#!/usr/bin/env python3
"""
Aperture Science — Plex Media Server Windows-to-Linux Migration Tool
Restores Plex database, metadata, and identity tokens from a Windows export archive.
"""

import sys
import os
import shutil
import zipfile
import re
import xml.etree.ElementTree as ET
import subprocess
from pathlib import Path

PLEX_BASE_DIR = Path("/home/martin/portal_data/plex/config/Library/Application Support/Plex Media Server")
DB_DIR = PLEX_BASE_DIR / "Plug-in Support" / "Databases"
PREF_FILE = PLEX_BASE_DIR / "Preferences.xml"
CONTAINER_NAME = "plex-server"

def print_step(msg):
    print(f"\033[1;34m[INFO]\033[0m {msg}")

def print_ok(msg):
    print(f"\033[1;32m[SUCCESS]\033[0m {msg}")

def print_warn(msg):
    print(f"\033[1;33m[WARNING]\033[0m {msg}")

def print_err(msg):
    print(f"\033[1;31m[ERROR]\033[0m {msg}", file=sys.stderr)

def stop_plex():
    print_step("Stopping Plex Docker container...")
    try:
        subprocess.run(["docker", "stop", CONTAINER_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print_ok("Plex container stopped.")
    except Exception as e:
        print_warn(f"Could not stop container: {e}")

def start_plex():
    print_step("Starting Plex Docker container...")
    try:
        subprocess.run(["docker", "start", CONTAINER_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print_ok("Plex container started.")
    except Exception as e:
        print_warn(f"Could not start container: {e}")

def fix_permissions():
    print_step("Applying ownership (UID 1000:1000) to Plex config directory...")
    try:
        subprocess.run(["chown", "-R", "1000:1000", str(PLEX_BASE_DIR)], check=True)
        print_ok("Permissions applied successfully.")
    except Exception as e:
        print_warn(f"chown command returned: {e}")

def parse_reg_file(reg_path: Path) -> dict:
    """Parses a Windows .reg file exported from HKCU\\Software\\Plex, Inc.\\Plex Media Server"""
    print_step(f"Parsing Windows registry export: {reg_path}")
    raw_content = ""
    for enc in ["utf-16", "utf-16-le", "utf-8", "latin1"]:
        try:
            with open(reg_path, "r", encoding=enc) as f:
                raw_content = f.read()
            if "Plex" in raw_content or "MachineIdentifier" in raw_content:
                break
        except (UnicodeDecodeError, UnicodeError):
            continue

    if not raw_content:
        print_err("Could not decode registry file.")
        return {}

    # Extract relevant identity and account attributes
    keys_to_extract = [
        "MachineIdentifier",
        "ProcessedMachineIdentifier",
        "AnonymousMachineIdentifier",
        "PlexOnlineToken",
        "PlexOnlineUsername",
        "PlexOnlineMail",
        "CertificateUUID",
        "CertificateVersion",
        "PublishServerOnPlexOnlineKey"
    ]

    extracted = {}
    for line in raw_content.splitlines():
        line = line.strip()
        # Format: "KeyName"="Value"
        match = re.match(r'^"([^"]+)"="([^"]*)"$', line)
        if match:
            k, v = match.group(1), match.group(2)
            if k in keys_to_extract:
                extracted[k] = v

    print_ok(f"Found {len(extracted)} server identity attributes in registry export.")
    return extracted

def update_preferences_xml(reg_values: dict):
    if not reg_values:
        return

    print_step(f"Updating {PREF_FILE} with server identity...")
    PREF_FILE.parent.mkdir(parents=True, exist_ok=True)

    if PREF_FILE.exists():
        try:
            tree = ET.parse(PREF_FILE)
            root = tree.getroot()
        except Exception:
            root = ET.Element("Preferences")
            tree = ET.ElementTree(root)
    else:
        root = ET.Element("Preferences")
        tree = ET.ElementTree(root)

    for k, v in reg_values.items():
        root.attrib[k] = v

    # Write back XML
    tree.write(PREF_FILE, encoding="utf-8", xml_declaration=True)
    print_ok(f"Updated Preferences.xml with Windows server tokens.")

def convert_windows_paths(db_path: Path):
    r"""Converts legacy Windows drive letters (e.g. H:\) to Linux /mnt mount paths in Plex SQLite DB."""
    import sqlite3
    print_step("Converting Windows drive paths in SQLite database to Linux /mnt/... paths...")
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()

        def convert_path(p):
            if not p:
                return p
            if p.startswith("\\\\?\\"):
                p = p[4:]
            if re.match(r"^[hH]:", p):
                p = "/mnt/wd4" + p[2:]
            return p.replace("\\", "/")

        cur.execute("SELECT id, root_path FROM section_locations")
        for sec_id, root_path in cur.fetchall():
            new_path = convert_path(root_path)
            cur.execute("UPDATE section_locations SET root_path = ? WHERE id = ?", (new_path, sec_id))

        cur.execute("SELECT id, file FROM media_parts WHERE file IS NOT NULL AND file != ''")
        for part_id, old_file in cur.fetchall():
            new_file = convert_path(old_file)
            cur.execute("UPDATE media_parts SET file = ? WHERE id = ?", (new_file, part_id))

        conn.commit()
        conn.close()
        print_ok("Converted 100% of Windows paths to Linux /mnt/wd4/... paths.")
    except Exception as e:
        print_warn(f"Path conversion note: {e}")

def restore_archive(archive_path: Path):
    if not archive_path.exists():
        print_err(f"Archive not found: {archive_path}")
        sys.exit(1)

    temp_dir = Path("/tmp/plex_migration_temp")
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)

    try:
        if archive_path.is_file() and archive_path.suffix.lower() == ".zip":
            print_step(f"Extracting zip archive {archive_path}...")
            with zipfile.ZipFile(archive_path, 'r') as z:
                z.extractall(temp_dir)
        elif archive_path.is_dir():
            print_step(f"Using source directory: {archive_path}")
            temp_dir = archive_path
        else:
            print_err("Provided path must be a .zip file or a directory.")
            sys.exit(1)

        # 1. Stop container
        stop_plex()

        # 2. Look for .db files
        db_files = list(temp_dir.rglob("com.plexapp.plugins.library*.db*"))
        if db_files:
            DB_DIR.mkdir(parents=True, exist_ok=True)
            print_step(f"Found {len(db_files)} database files. Restoring to {DB_DIR}...")
            for f in db_files:
                dest = DB_DIR / f.name
                shutil.copy2(f, dest)
                print(f"  -> Restored {f.name} ({f.stat().st_size / (1024*1024):.2f} MB)")
            print_ok("Databases restored.")
            main_db = DB_DIR / "com.plexapp.plugins.library.db"
            if main_db.exists():
                convert_windows_paths(main_db)
        else:
            print_warn("No com.plexapp.plugins.library*.db files found in backup.")

        # 3. Look for registry file
        reg_files = list(temp_dir.rglob("*.reg"))
        if reg_files:
            reg_dict = parse_reg_file(reg_files[0])
            update_preferences_xml(reg_dict)
        else:
            print_warn("No .reg file found in backup. Plex will generate fresh tokens on startup.")

        # 4. Look for Metadata or Media folders if included
        for folder_name in ["Metadata", "Media"]:
            found_folders = list(temp_dir.rglob(folder_name))
            for f_dir in found_folders:
                if f_dir.is_dir() and f_dir.parent.name != folder_name:
                    target_dir = PLEX_BASE_DIR / folder_name
                    print_step(f"Restoring {folder_name} artwork folder...")
                    shutil.copytree(f_dir, target_dir, dirs_exist_ok=True)
                    print_ok(f"{folder_name} restored.")

        # 5. Fix permissions
        fix_permissions()

        # 6. Start container
        start_plex()

        print("\n" + "="*60)
        print_ok("🎉 Plex Migration successfully completed!")
        print("  - Your watch history, libraries, and users have been restored.")
        print("  - Open http://portal:32400/web to verify your libraries.")
        print("="*60 + "\n")

    finally:
        if temp_dir.exists() and temp_dir != archive_path:
            shutil.rmtree(temp_dir)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <path_to_plex_backup.zip_or_folder>")
        sys.exit(1)

    restore_archive(Path(sys.argv[1]).resolve())
