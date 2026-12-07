#!/usr/bin/env python3
"""
set_qbittorrent_password.py - Configuration automatisée de qBittorrent:
- Identifiants WebUI (Username + PBKDF2)
- Chemins de téléchargement par défaut (/downloads/completed & /downloads/incomplete)
- Dossier surveillé automatique (/watch -> /downloads/completed)
Garantit une reproductibilité à 100% via Terraform sans intervention manuelle.
"""
import sys
import os
import hashlib
import base64
import json

def update_ini_sections(content, updates):
    lines = content.splitlines(keepends=True)
    out = []
    current_section = None
    seen_keys = {sec: set() for sec in updates}
    seen_sections = set()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            if current_section in updates:
                for k, v in updates[current_section].items():
                    if k not in seen_keys[current_section]:
                        out.append(f'{k}={v}\n')
                        seen_keys[current_section].add(k)
            current_section = stripped[1:-1]
            seen_sections.add(current_section)
            out.append(line)
            continue

        if current_section in updates and '=' in stripped:
            key = stripped.split('=', 1)[0].strip()
            if key in updates[current_section]:
                out.append(f'{key}={updates[current_section][key]}\n')
                seen_keys[current_section].add(key)
                continue

        out.append(line)

    if current_section in updates:
        for k, v in updates[current_section].items():
            if k not in seen_keys[current_section]:
                out.append(f'{k}={v}\n')
                seen_keys[current_section].add(k)

    for sec, kvs in updates.items():
        if sec not in seen_sections:
            out.append(f'\n[{sec}]\n')
            for k, v in kvs.items():
                out.append(f'{k}={v}\n')

    return ''.join(out)

def main():
    if len(sys.argv) < 4:
        print("Usage: set_qbittorrent_password.py <config_dir> <username> <password> [watch_dir] [downloads_dir]")
        sys.exit(1)

    config_dir = sys.argv[1]
    username = sys.argv[2]
    password = sys.argv[3]
    watch_dir = sys.argv[4] if len(sys.argv) > 4 else ""
    downloads_dir = sys.argv[5] if len(sys.argv) > 5 else ""

    conf_dir = os.path.join(config_dir, "qBittorrent")
    conf_path = os.path.join(conf_dir, "qBittorrent.conf")

    os.makedirs(conf_dir, exist_ok=True)

    # 1. Création des dossiers completed / incomplete sur le volume de téléchargement hôte si présent
    if downloads_dir and os.path.exists(downloads_dir):
        try:
            os.makedirs(os.path.join(downloads_dir, "completed"), exist_ok=True)
            os.makedirs(os.path.join(downloads_dir, "incomplete"), exist_ok=True)
        except Exception as e:
            print(f"Note: Impossible de créer les sous-dossiers dans {downloads_dir}: {e}")

    # 2. Calcul du hash PBKDF2 standard qBittorrent
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, 100000)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    key_b64 = base64.b64encode(key).decode("ascii")
    pbkdf2_entry = f"@ByteArray({salt_b64}:{key_b64})"

    # 3. Mise à jour de qBittorrent.conf
    existing_content = ""
    if os.path.exists(conf_path):
        with open(conf_path, "r", encoding="utf-8", errors="replace") as f:
            existing_content = f.read()

    updates = {
        "WebUI": {
            "Username": username,
            "Password_PBKDF2": f'"{pbkdf2_entry}"',
            "LocalHostAuth": "false"
        },
        "BitTorrent": {
            r"Session\DefaultSavePath": "/downloads/completed",
            r"Session\TempPath": "/downloads/incomplete",
            r"Session\TempPathEnabled": "true",
            r"Session\Interface": "tun0",
            r"Session\InterfaceName": "tun0"
        }
    }

    new_content = update_ini_sections(existing_content, updates)
    with open(conf_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"qBittorrent.conf mis à jour (WebUI credentials & save paths: /downloads/completed & incomplete).")

    # 4. Configuration du dossier surveillé (watched_folders.json)
    watched_path = os.path.join(conf_dir, "watched_folders.json")
    watched = {}
    if os.path.exists(watched_path):
        try:
            with open(watched_path, "r", encoding="utf-8") as f:
                watched = json.load(f)
        except Exception:
            watched = {}

    if watch_dir and watch_dir.strip():
        # Configuration automatique de /watch pour sauvegarder directement dans /downloads/completed
        watched["/watch"] = {
            "add_torrent_params": {
                "category": "",
                "download_limit": -1,
                "download_path": "",
                "inactive_seeding_time_limit": -2,
                "operating_mode": "AutoManaged",
                "ratio_limit": -2,
                "save_path": "/downloads/completed",
                "seed_mode": False,
                "seeding_time_limit": -2,
                "share_limit_action": "Default",
                "share_limits_mode": "Default",
                "ssl_certificate": "",
                "ssl_dh_params": "",
                "ssl_private_key": "",
                "tags": [],
                "upload_limit": -1,
                "use_auto_tmm": False
            },
            "recursive": False
        }
    else:
        watched.pop("/watch", None)

    with open(watched_path, "w", encoding="utf-8") as f:
        json.dump(watched, f, indent=4)

    print(f"watched_folders.json synchronisé avec succès.")

if __name__ == "__main__":
    main()
