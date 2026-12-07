#!/usr/bin/env python3
"""
manage_drives.py - Homelab USB Drive Manager for Samba / Terraform
Allows listing, adding, and safely removing USB drives for Windows file sharing.
"""

import sys
import os
import re
import json
import subprocess

TFVARS_PATH = os.path.expanduser("/home/martin/server-infra/terraform.tfvars")
SERVER_INFRA_DIR = os.path.expanduser("/home/martin/server-infra")

def run_cmd(cmd, check=True):
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if check and res.returncode != 0:
        print(f"Error executing: {cmd}\n{res.stderr.strip()}")
        sys.exit(res.returncode)
    return res.stdout.strip()

def get_block_devices():
    out = run_cmd("lsblk -J -o NAME,SIZE,FSTYPE,LABEL,UUID,TRAN,RM,TYPE")
    data = json.loads(out)
    partitions = []
    
    def walk(devs):
        for d in devs:
            # We want partitions or whole disks with filesystem
            if d.get("uuid") and d.get("fstype") and d.get("fstype") != "swap":
                partitions.append(d)
            if "children" in d:
                walk(d["children"])
    
    walk(data.get("blockdevices", []))
    return partitions

def read_tfvars_shares():
    if not os.path.exists(TFVARS_PATH):
        return {}
    with open(TFVARS_PATH, "r") as f:
        content = f.read()
    
    m = re.search(r"usb_shares\s*=\s*\{", content)
    if not m:
        return {}
    start = m.end()
    depth = 1
    end = start
    for i in range(start, len(content)):
        if content[i] == '{':
            depth += 1
        elif content[i] == '}':
            depth -= 1
            if depth == 0:
                end = i
                break
    block = content[start:end]
    shares = {}
    share_matches = re.finditer(r'["\']?([a-zA-Z0-9_\-]+)["\']?\s*=\s*\{([^}]+)\}', block)
    for sm in share_matches:
        name = sm.group(1)
        body = sm.group(2)
        uuid_m = re.search(r'uuid\s*=\s*["\']([^"\']+)["\']', body)
        fstype_m = re.search(r'fstype\s*=\s*["\']([^"\']+)["\']', body)
        comment_m = re.search(r'comment\s*=\s*["\']([^"\']+)["\']', body)
        shares[name] = {
            "uuid": uuid_m.group(1) if uuid_m else "",
            "fstype": fstype_m.group(1) if fstype_m else "auto",
            "comment": comment_m.group(1) if comment_m else ""
        }
    return shares

def read_tfvars_local_shares():
    if not os.path.exists(TFVARS_PATH):
        return {}
    with open(TFVARS_PATH, "r") as f:
        content = f.read()
    m = re.search(r"samba_local_shares\s*=\s*\{", content)
    if not m:
        return {}
    start = m.end()
    depth = 1
    end = start
    for i in range(start, len(content)):
        if content[i] == '{':
            depth += 1
        elif content[i] == '}':
            depth -= 1
            if depth == 0:
                end = i
                break
    block = content[start:end]
    shares = {}
    share_matches = re.finditer(r'["\']?([a-zA-Z0-9_\-]+)["\']?\s*=\s*\{([^}]+)\}', block)
    for sm in share_matches:
        name = sm.group(1)
        body = sm.group(2)
        path_m = re.search(r'path\s*=\s*["\']([^"\']+)["\']', body)
        comment_m = re.search(r'comment\s*=\s*["\']([^"\']+)["\']', body)
        shares[name] = {
            "path": path_m.group(1) if path_m else "",
            "comment": comment_m.group(1) if comment_m else ""
        }
    return shares

def write_tfvars_shares(shares):
    local_shares = read_tfvars_local_shares()
    # Exclure les disques déjà gérés en montage local (comme wd6)
    shares = {k: v for k, v in shares.items() if k not in local_shares and v.get("uuid") != "160840210840026B"}
    with open(TFVARS_PATH, "r") as f:
        content = f.read()
    
    shares_str = "usb_shares = {\n"
    for name, data in shares.items():
        shares_str += f'  "{name}" = {{\n'
        shares_str += f'    uuid    = "{data["uuid"]}"\n'
        shares_str += f'    fstype  = "{data["fstype"]}"\n'
        shares_str += f'    options = "uid=1000,gid=1000,umask=000,force"\n'
        comment = data.get("comment") or name
        shares_str += f'    comment = "{comment}"\n'
        shares_str += f'  }},\n'
    if shares_str.endswith(",\n"):
        shares_str = shares_str[:-2] + "\n"
    shares_str += "}"
    
    m = re.search(r"usb_shares\s*=\s*\{", content)
    if m:
        start = m.start()
        depth = 0
        end = start
        for i in range(m.end() - 1, len(content)):
            if content[i] == '{':
                depth += 1
            elif content[i] == '}':
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        new_content = content[:start] + shares_str + content[end:]
    else:
        new_content = content + "\n\n" + shares_str + "\n"
    
    with open(TFVARS_PATH, "w") as f:
        f.write(new_content)

def cmd_list():
    devs = get_block_devices()
    configured = read_tfvars_shares()
    configured_uuids = {v["uuid"]: k for k, v in configured.items()}
    local_shares = read_tfvars_local_shares()
    
    print("\n" + "="*70)
    print(" 📂 GESTION DES DISQUES USB - SAMBA")
    print("="*70)
    print(f"{'PARTITION':<12} {'TAILLE':<8} {'FORMAT':<8} {'UUID':<22} {'STATUT SAMBA'}")
    print("-"*70)
    
    for d in devs:
        name = f"/dev/{d['name']}"
        size = d.get("size", "")
        fstype = d.get("fstype", "")
        uuid = d.get("uuid", "")
        
        label = (d.get("label") or "").lower()
        known_map = {
            "wd6": "160840210840026B",
            "seagate5": "149271F59271DBA4",
            "wd4": "F63E69C33E697D8D",
            "lacie": "B6D2A475D2A43B8D",
            "smallwd5_1": "DA3EB3C93EB39D47",
            "smallwd5_2": "F096CF2696CEEC62"
        }
        if uuid in configured_uuids:
            share_name = configured_uuids[uuid]
            status = f"🟢 Partagé (\\\\192.168.0.120\\{share_name})"
        elif any(k in local_shares and (label == k.lower() or uuid == v) for k, v in known_map.items()):
            matched_name = next(k for k, v in known_map.items() if k in local_shares and (label == k.lower() or uuid == v))
            status = f"🟢 Partagé (/mnt/{matched_name} -> \\\\192.168.0.120\\{matched_name})"
        elif d.get("rm") or d.get("tran") == "usb":
            status = "⚪ Non configuré (Prêt à ajouter)"
        else:
            status = "🔒 Disque système interne"
        
        print(f"{name:<12} {size:<8} {fstype:<8} {uuid:<22} {status}")
    print("="*70 + "\n")

def cmd_add(share_name=None, uuid=None):
    devs = get_block_devices()
    configured = read_tfvars_shares()
    configured_uuids = {v["uuid"]: k for k, v in configured.items()}
    local_shares = read_tfvars_local_shares()
    
    available = [
        d for d in devs
        if d.get("uuid") not in configured_uuids
        and d.get("uuid") != "160840210840026B"
        and d.get("uuid")
    ]
    
    if not available and not uuid:
        print("❌ Aucun nouveau disque USB détecté. Branchez votre disque et réessayez.")
        return
    
    selected_dev = None
    if uuid:
        for d in devs:
            if d.get("uuid") == uuid:
                selected_dev = d
                break
        if not selected_dev:
            print(f"❌ Disque avec l'UUID {uuid} introuvable.")
            return
    elif len(available) == 1:
        selected_dev = available[0]
        print(f"Disque détecté automatiquement : /dev/{selected_dev['name']} ({selected_dev.get('size')}, {selected_dev.get('fstype')})")
    else:
        print("\nDisques disponibles :")
        for i, d in enumerate(available, 1):
            print(f"  [{i}] /dev/{d['name']} - {d.get('size')} - {d.get('fstype')} - UUID: {d.get('uuid')}")
        choice = input("\nChoisissez le numéro du disque à ajouter : ").strip()
        try:
            selected_dev = available[int(choice) - 1]
        except (ValueError, IndexError):
            print("❌ Choix invalide.")
            return

    if not share_name:
        default_name = re.sub(r'[^a-zA-Z0-9_-]', '_', selected_dev.get("label") or selected_dev['name']).lower()
        entered = input(f"Nom du partage Windows souhaité (défaut: '{default_name}') : ").strip()
        share_name = entered if entered else default_name

    share_name = re.sub(r'[^a-zA-Z0-9_-]', '_', share_name)
    fstype = selected_dev.get("fstype", "auto")
    if fstype == "ntfs":
        fstype = "ntfs3"
    uuid = selected_dev.get("uuid")
    comment = f"Disque USB {selected_dev.get('size')}"
    
    print(f"\nAjout du partage '{share_name}' (UUID: {uuid}, Format: {fstype})...")
    configured[share_name] = {
        "uuid": uuid,
        "fstype": fstype,
        "comment": comment
    }
    write_tfvars_shares(configured)
    
    print("Application de la configuration via Terraform...")
    run_cmd(f"cd {SERVER_INFRA_DIR} && sg docker -c 'terraform init'")
    run_cmd(f"cd {SERVER_INFRA_DIR} && sg docker -c 'terraform apply -auto-approve'")
    run_cmd("sg docker -c 'docker restart samba-server'", check=False)
    
    print("\n" + "="*60)
    print(f"✅ Disque ajouté avec succès !")
    print(f"👉 Accès Windows : \\\\192.168.0.120\\{share_name}")
    print("="*60 + "\n")

def cmd_remove(share_name=None):
    configured = read_tfvars_shares()
    if not configured:
        print("❌ Aucun partage USB configuré actuellement.")
        return
    
    if not share_name:
        print("\nPartages actuels :")
        names = list(configured.keys())
        for i, n in enumerate(names, 1):
            print(f"  [{i}] {n} (UUID: {configured[n]['uuid']})")
        choice = input("\nNuméro du partage à retirer en toute sécurité : ").strip()
        try:
            share_name = names[int(choice) - 1]
        except (ValueError, IndexError):
            print("❌ Choix invalide.")
            return

    if share_name not in configured:
        print(f"❌ Partage '{share_name}' introuvable.")
        return

    print(f"\nRetrait sécurisé du partage '{share_name}'...")
    del configured[share_name]
    write_tfvars_shares(configured)
    
    print("Mise à jour de Terraform et libération du disque...")
    run_cmd(f"cd {SERVER_INFRA_DIR} && sg docker -c 'terraform init'")
    run_cmd(f"cd {SERVER_INFRA_DIR} && sg docker -c 'terraform apply -auto-approve'")
    run_cmd("sg docker -c 'docker restart samba-server'", check=False)
    
    print("\n" + "="*60)
    print(f"✅ Disque retiré proprement !")
    print("👉 Vous pouvez maintenant débrancher le câble USB en toute sécurité.")
    print("="*60 + "\n")

def main():
    if len(sys.argv) < 2:
        cmd_list()
        print("Usage:")
        print("  manage_drives.sh list               # Liste les disques et partages")
        print("  manage_drives.sh add [nom]          # Ajoute un nouveau disque USB")
        print("  manage_drives.sh remove [nom]       # Retire un disque en toute sécurité")
        return
    
    cmd = sys.argv[1].lower()
    if cmd in ("list", "ls", "status"):
        cmd_list()
    elif cmd in ("add", "new"):
        name = sys.argv[2] if len(sys.argv) > 2 else None
        cmd_add(name)
    elif cmd in ("remove", "rm", "delete"):
        name = sys.argv[2] if len(sys.argv) > 2 else None
        cmd_remove(name)
    else:
        print(f"Commande inconnue: {cmd}")
        sys.exit(1)

if __name__ == "__main__":
    main()
