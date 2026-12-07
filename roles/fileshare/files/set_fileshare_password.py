#!/usr/bin/env python3
"""
set_fileshare_password.py - Synchronise les mots de passe et permissions de FileBrowser Quantum
avec les variables de Terraform (terraform.tfvars).
"""
import sys
import os
import sqlite3
import json
import subprocess

try:
    import bcrypt
except ImportError:
    # Si bcrypt n'est pas installé dans l'environnement Python host, tenter l'installation ou fallback CLI
    bcrypt = None

def hash_password(password: str) -> str:
    if bcrypt:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    # Fallback via python bcrypt standard si disponible
    raise RuntimeError("Le module python 'bcrypt' est requis pour générer le hash.")

def main():
    if len(sys.argv) < 4:
        print("Usage: set_fileshare_password.py <config_dir> <admin_user> <admin_password>")
        sys.exit(1)

    config_dir = sys.argv[1]
    admin_user = sys.argv[2]
    admin_password = sys.argv[3]

    db_path = os.path.join(config_dir, "filebrowser.sqlite")
    if not os.path.exists(db_path):
        print(f"[FileShare] Database {db_path} n'existe pas encore. Elle sera créée au premier démarrage.")
        return

    # Si le conteneur filebrowser-quantum tourne, on peut aussi appeler le CLI filebrowser
    container_running = False
    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", "filebrowser-quantum"],
            capture_output=True,
            text=True
        )
        if res.returncode == 0 and "true" in res.stdout.lower():
            container_running = True
    except Exception:
        pass

    users_to_configure = [admin_user]
    if "martin" not in users_to_configure:
        users_to_configure.append("martin")

    # Si le conteneur est en marche, utiliser son CLI natif en priorité
    if container_running:
        for u in users_to_configure:
            cmd = [
                "docker", "exec", "filebrowser-quantum",
                "filebrowser", "user", "set", u,
                f"--password={admin_password}", "-a"
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            print(f"[FileShare CLI] user set {u}: {r.stdout.strip() or r.stderr.strip()}")

    # Appliquer dans SQLite pour s'assurer que requirePasswordChange = False et que les scopes sont complets
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    # Vérifier que la table 'users' existe
    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    if "users" not in tables:
        print("[FileShare] Table 'users' absente de SQLite.")
        conn.close()
        return

    pwd_hash = hash_password(admin_password)

    for u in users_to_configure:
        row = cur.execute("SELECT user_id, user_data FROM users WHERE username = ?", (u,)).fetchone()
        if row:
            uid, raw_data = row
            data = json.loads(raw_data)
            data["password"] = pwd_hash
            if "profile" in data and "account" in data["profile"]:
                data["profile"]["account"]["requirePasswordChange"] = False
                data["profile"]["account"]["permissions"] = {
                    "api": True,
                    "admin": True,
                    "share": True,
                    "realtime": False
                }
            if "requirePasswordChange" in data:
                data["requirePasswordChange"] = False
            data["backendScopes"] = [
                {
                    "path": "/srv/shared_files",
                    "scope": "/",
                    "permissions": {
                        "view": True,
                        "download": True,
                        "modify": True,
                        "delete": True,
                        "create": True
                    }
                }
            ]
            data["backendSourcePermissions"] = {
                "/srv/shared_files": {
                    "view": True,
                    "download": True,
                    "modify": True,
                    "delete": True,
                    "create": True
                }
            }
            data["share"] = True

            cur.execute(
                "UPDATE users SET perm_admin = 1, perm_api = 1, user_data = ? WHERE user_id = ?",
                (json.dumps(data), uid)
            )
            print(f"[FileShare DB] Mis à jour utilisateur '{u}' avec droits admin complets et requirePasswordChange=False.")

    conn.commit()
    conn.close()

if __name__ == "__main__":
    main()
