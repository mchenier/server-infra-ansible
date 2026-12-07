#!/usr/bin/env python3
"""
sync_sftp_config.py - Synchronise automatiquement les dossiers physiques,
les dossiers virtuels et les permissions de SFTPGo avec les variables de Terraform.
"""
import sys
import os
import sqlite3
import json
import subprocess

def main():
    if len(sys.argv) < 7:
        print("Usage: sync_sftp_config.py <config_dir> <storage_dir> <user_username> <additional_users_json> <has_roms> <has_switch>")
        sys.exit(1)

    config_dir = sys.argv[1]
    storage_dir = sys.argv[2]
    user_username = sys.argv[3]
    additional_users = json.loads(sys.argv[4])  # list of usernames
    has_roms = sys.argv[5].strip() == "1"
    has_switch = sys.argv[6].strip() == "1"

    all_users = [user_username] + additional_users

    # 1. Création des répertoires physiques requis
    dirs_to_create = [
        os.path.join(storage_dir, "data", "shared_data"),
    ]
    for u in all_users:
        dirs_to_create.append(os.path.join(storage_dir, "home", u))
        dirs_to_create.append(os.path.join(storage_dir, "data", u))

    for d in dirs_to_create:
        try:
            os.makedirs(d, exist_ok=True)
        except Exception as e:
            print(f"[SFTP-Sync] Avertissement lors de la création de {d}: {e}")

    # 2. Synchronisation de la base SQLite SFTPGo si existante
    db_path = os.path.join(config_dir, "sftpgo.db")
    if not os.path.exists(db_path):
        print(f"[SFTP-Sync] Database {db_path} non existante. SFTPGo initialisera via initial_users.json.")
        return

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    # Définition des dossiers virtuels requis
    expected_folders = {
        "shared_data": "/srv/sftp/data/shared_data",
    }
    for u in all_users:
        expected_folders[u] = f"/srv/sftp/data/{u}"
    if has_roms:
        expected_folders["Roms"] = "/srv/roms"
    if has_switch:
        expected_folders["Switch"] = "/srv/switch"

    # Vérification/Insertion/Mise à jour des dossiers dans la table folders
    for name, path in expected_folders.items():
        existing = cur.execute("SELECT id FROM folders WHERE name = ?", (name,)).fetchone()
        if not existing:
            cur.execute("INSERT INTO folders (name, description, path, used_quota_size, used_quota_files, last_quota_update, filesystem) VALUES (?, ?, ?, 0, 0, 0, 0)",
                        (name, f"Virtual folder {name}", path))
        else:
            cur.execute("UPDATE folders SET path = ? WHERE id = ?", (path, existing[0]))

    # Supprimer les anciens dossiers obsolètes (comme sharedData s'il a été renommé)
    cur.execute("DELETE FROM folders WHERE name NOT IN ({seq})".format(seq=",".join(["?"]*len(expected_folders))),
                list(expected_folders.keys()))

    # Recharger les dossiers avec leurs IDs
    folders_by_name = dict(cur.execute("SELECT name, id FROM folders").fetchall())

    # Utilisateurs existants en base
    users_in_db = dict(cur.execute("SELECT username, id FROM users").fetchall())

    for u in all_users:
        if u not in users_in_db:
            continue
        uid = users_in_db[u]

        # Permissions cibles
        perms = {
            "/": ["list"],
            f"/{u}": ["*"],
            "/shared_data": ["*"]
        }
        if has_roms:
            perms["/Roms"] = ["list", "download"]
        if has_switch:
            perms["/Switch"] = ["list", "download"]

        cur.execute("UPDATE users SET home_dir = ?, permissions = ? WHERE id = ?",
                    (f"/srv/sftp/home/{u}", json.dumps(perms), uid))

        # Reconstruire les mappings
        cur.execute("DELETE FROM users_folders_mapping WHERE user_id = ?", (uid,))

        # Mapping dossier privé
        if u in folders_by_name:
            cur.execute("INSERT INTO users_folders_mapping (user_id, folder_id, virtual_path, quota_size, quota_files, sort_order) VALUES (?, ?, ?, 0, 0, 0)",
                        (uid, folders_by_name[u], f"/{u}"))
        # Mapping shared_data
        if "shared_data" in folders_by_name:
            cur.execute("INSERT INTO users_folders_mapping (user_id, folder_id, virtual_path, quota_size, quota_files, sort_order) VALUES (?, ?, ?, 0, 0, 0)",
                        (uid, folders_by_name["shared_data"], "/shared_data"))
        # Mapping Roms
        if has_roms and "Roms" in folders_by_name:
            cur.execute("INSERT INTO users_folders_mapping (user_id, folder_id, virtual_path, quota_size, quota_files, sort_order) VALUES (?, ?, ?, 0, 0, 0)",
                        (uid, folders_by_name["Roms"], "/Roms"))
        # Mapping Switch
        if has_switch and "Switch" in folders_by_name:
            cur.execute("INSERT INTO users_folders_mapping (user_id, folder_id, virtual_path, quota_size, quota_files, sort_order) VALUES (?, ?, ?, 0, 0, 0)",
                        (uid, folders_by_name["Switch"], "/Switch"))

    conn.commit()
    conn.close()
    print("[SFTP-Sync] Synchronisation SQLite SFTPGo réussie avec succès.")

    # Redémarrage du conteneur pour prise en compte immédiate si actif
    try:
        res = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", "sftpgo"], capture_output=True, text=True)
        if res.returncode == 0 and "true" in res.stdout.lower():
            subprocess.run(["docker", "restart", "sftpgo"], check=True, capture_output=True)
            print("[SFTP-Sync] Conteneur sftpgo redémarré avec succès.")
    except Exception as e:
        print(f"[SFTP-Sync] Note lors du restart Docker: {e}")

if __name__ == "__main__":
    main()
