# Portal Homelab — Infrastructure Ansible (`server-infra-ansible`)

Infrastructure complète (IaC) du serveur **Portal** (`portal`, `192.168.0.120`) gérée par **Ansible + Docker**, sans état `.tfstate`.

---

## Structure du dépôt

- `ansible.cfg` : Configuration Ansible (inventaire, rôles, sortie YAML native)
- `requirements.yml` : Collections Ansible requises (`community.docker`, `ansible.posix`)
- `inventory/hosts.yml` : Hôte cible `portal` (`localhost` en exécution locale par défaut) et lien vers `group_vars/`
- `group_vars/all/vars.yml` : Variables globales, ports, chemins et toggles `enable_*`
- `group_vars/all/secrets.yml` : Mots de passe, clés API et tokens *(exclu de Git via `.gitignore`, droits `0600` ; voir `secrets.yml.example`)*
- `playbooks/bootstrap.yml` : Préparation d'un hôte Debian vierge (paquets APT, Docker, GPU Nvidia/Container Toolkit, liens CLI `/usr/local/bin/*`, crons)
- `playbooks/site.yml` : Déploiement des **15 rôles** Docker et du dashboard
- `roles/` : Un rôle indépendant par service (`common_dirs`, `duckdns`, `fileshare`, `plex`, `sftp`, `torrent`, `homeassistant`, `samba`, `tailscale`, `duplicati`, `dashboard`, `web_terminal`, `sandbox_browser`, `luckybackup`, `marketplace_bot`)
- `scripts/` : Bootstrap minimal (`bootstrap.sh`), montage disques (`mount_all_drives.sh`), sauvegardes (`backup_apps.sh`), maintenance (`update_system.sh`, `list_disks.sh`, `scan_sandbox.sh`, `reset_sandbox.sh`)
- `GEMINI.md` : Guide opérationnel détaillé du serveur

---

## Utilisation courante (serveur en production)

*(Note : `group_vars/all/secrets.yml` est chargé automatiquement via `inventory/group_vars`.)*

### Simuler avant d'appliquer (`--check --diff`)
```bash
cd /home/martin/server-infra-ansible
ansible-playbook playbooks/site.yml --check --diff
```

### Déployer tout ou cibler un seul service
```bash
ansible-playbook playbooks/site.yml

# Par service grâce aux tags :
ansible-playbook playbooks/site.yml --tags dashboard
ansible-playbook playbooks/site.yml --tags marketplace_bot
ansible-playbook playbooks/site.yml --tags plex
```

### Reconstruire une image locale ou mettre à jour les images distantes
```bash
# Rebuilder caddy / web_terminal / marketplace_bot :
ansible-playbook playbooks/site.yml --tags marketplace_bot -e rebuild_custom_images=true

# Forcer le pull des images Docker distantes (:latest / :stable) :
ansible-playbook playbooks/site.yml -e pull_docker_images=true
```

---

## Repartir de zéro (Réinstallation complète sur un serveur Debian vierge)

En cas de réinstallation complète du système d'exploitation sur Debian :

### 1. Cloner le dépôt
```bash
sudo apt-get update && sudo apt-get install -y git sudo
git clone https://github.com/mchenier/server-infra-ansible.git /home/martin/server-infra-ansible
cd /home/martin/server-infra-ansible
```

### 2. Remonter le RAID et les disques de données (`/mnt/*`)
Vérifie d'abord que l'array RAID (`/dev/md0` → `/mnt/data`) et les disques USB sont visibles (`lsblk -f`), puis exécute :
```bash
sudo ./scripts/mount_all_drives.sh
df -h /mnt/data /mnt/wd6 /mnt/seagate5 /mnt/wd4 /mnt/lacie /mnt/smallwd5_1 /mnt/smallwd5_2
```
*(Utilise `sudo ./scripts/setup_raid1.sh` uniquement si tu crées un tout nouveau RAID 1 sur des disques neufs.)*

### 3. Installer Ansible et préparer l'OS hôte (Docker, Nvidia, CLI, crons)
```bash
sudo ./scripts/bootstrap.sh --run
```
- Installe `ansible`, `python3-docker`, `python3-bcrypt`, les collections Galaxy, Docker Engine, les pilotes Nvidia + NVIDIA Container Toolkit (si GPU détecté), les commandes `/usr/local/bin/*` et les tâches cron (`backup_all.sh` à 03h00, redémarrage LuckyBackup à 06h00).
- **Si un pilote Nvidia vient d'être installé, redémarre le serveur** avant de continuer :
  ```bash
  sudo reboot
  ```

### 4. Configurer les secrets (`group_vars/all/secrets.yml`)
```bash
cd /home/martin/server-infra-ansible
cp group_vars/all/secrets.yml.example group_vars/all/secrets.yml
chmod 600 group_vars/all/secrets.yml
nano group_vars/all/secrets.yml
```
Remplis les secrets depuis ton gestionnaire de mots de passe (LastPass), en pensant à régénérer ces deux jetons temporaires/machines :
1. **`plex_claim_token`** : `https://plex.tv/claim` *(valide 4 minutes au premier démarrage si base Plex neuve)*
2. **`tailscale_auth_key`** : `https://login.tailscale.com/admin/settings/keys` *(si `/home/martin/portal_data/tailscale` est vide)*

> **Astuce sécurité** : Tu peux chiffrer ce fichier avec `ansible-vault encrypt group_vars/all/secrets.yml` puis exécuter `ansible-playbook` avec `--ask-vault-pass`.

### 5. Restaurer les données applicatives (`/home/martin/portal_data`) *(si réinstallation)*
Avant de démarrer les conteneurs, restaure tes configurations sauvegardées (sinon Ansible démarrera des profils neufs) :
- Depuis les snapshots locaux sur `/mnt/wd6/backups/` (Home Assistant `.tar`, `sftpgo.db` + clés SSH `id_*`, bases SQLite Plex, configs Duplicati), **ou**
- Après l'étape 6 via l'interface **Duplicati** (`http://192.168.0.120:8200`) depuis Google Drive.

*(Optionnel : recréer le lien `GEMINI.md` pour l'assistant CLI : `ln -sfn /home/martin/server-infra-ansible/GEMINI.md /home/martin/GEMINI.md`.)*

### 6. Déployer tous les conteneurs
```bash
cd /home/martin/server-infra-ansible
ansible-playbook playbooks/site.yml
```

Vérifie ensuite l'état de tous les services :
```bash
docker ps
# Dashboard : http://192.168.0.120
# Deal Radar : http://192.168.0.120/deals.html
```
