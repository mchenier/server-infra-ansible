# Guide Opérationnel Antigravity — Serveur Portal (`portal`)

Ce fichier d'instructions (`GEMINI.md`) guide l'agent Antigravity lors de toute intervention, maintenance ou déploiement sur ce serveur.

---

## 1. Identité du Serveur & Réseau

- **Nom d'hôte** : `portal`
- **Système d'exploitation** : Debian GNU/Linux, noyau Linux 6.1+
- **Utilisateur principal** : `martin` (UID `1000`, GID `1000`)
- **Adresse IP de Production** : **`192.168.0.120`** (Interface réseau `enp37s0`)
  > [!IMPORTANT]
  > L'adresse IP de production est strictement **`192.168.0.120`**.  
  > L'adresse `192.168.0.220` correspond à un serveur de test distinct : ne jamais cibler ou confondre avec le 220.
- **Adresse Tailscale** : `100.96.222.27` (`portal`)
- **Carte Graphique (GPU)** : Nvidia Quadro P4000 (Pilote 535+, NVIDIA Container Toolkit configuré pour Plex)

---

## 2. Emplacement des Fichiers & Architecture

- **Code d'Infrastructure (IaC)** : `/home/martin/server-infra-ansible` (Ansible + Docker)
- **Variables & Secrets** :
  - `/home/martin/server-infra-ansible/group_vars/all/vars.yml` (variables et toggles `enable_*`)
  - `/home/martin/server-infra-ansible/group_vars/all/secrets.yml` (mots de passe/tokens, exclu de Git via `.gitignore`)
- **Données Persistantes des Conteneurs** : `/home/martin/portal_data`
  - `/home/martin/portal_data/dashboard` : Pages HTML, assets et télémétrie du dashboard Nginx
  - `/home/martin/portal_data/marketplace_bot` : Base SQLite `deals.db` et configuration `config.json` du Deal Radar
  - `/home/martin/portal_data/plex` : Configuration et base SQLite Plex
  - `/home/martin/portal_data/homeassistant` : Configuration et intégrations Home Assistant
  - `/home/martin/portal_data/backups` : Scripts de snapshot quotidien (`backup_all.sh`)
- **Points de Montage Stockage Host** : `/mnt/`

---

## 3. Architecture des Disques & Stockage (`/mnt/`)

Tous les volumes sont montés dans `/mnt/` et partagés sur le réseau local via Samba :
1. `/mnt/data` : Miroir RAID 1 (`/dev/md0`, 1.8 To ext4, données générales et sous-dossier `/mnt/data/Martin/Pictures/Photos`)
2. `/mnt/wd6` : Disque USB NTFS 6 To (`UUID=306C9B386C9AF76C`)
3. `/mnt/seagate5` : Disque USB NTFS 5 To (`UUID=620C3A0A0C39DA0D`)
4. `/mnt/wd4` : Disque USB NTFS 4 To (`UUID=FEE2B7ADE2B768C3`)
5. `/mnt/lacie` : Disque USB NTFS 1 To (`UUID=20EAC21EEAC1EED8`)
6. `/mnt/smallwd5_1` : Disque USB NTFS 5 To (`UUID=01D8180E1C6509B0`)
7. `/mnt/smallwd5_2` : Disque USB NTFS 5 To (`UUID=B8BEBD9FBEBD563C`)

> [!NOTE]
> Les disques NTFS sont montés via `/etc/fstab` avec les options :
> `ntfs-3g uid=1000,gid=1000,umask=0002,nofail,x-systemd.automount 0 0`

---

## 4. Services Déployés & Ports d'Écoute

| Service | Port Local | URL d'accès | Rôle & Spécificités |
| :--- | :--- | :--- | :--- |
| **Aperture Dashboard** | `80` | `http://192.168.0.120` | Portail central Nginx, monitoring CPU/RAM/Disques, station radar YQB |
| **Aperture Deal Radar** | `8088` (API) | `http://192.168.0.120/deals.html` | Bot Marketplace + Gemini AI, proxy `/api/deals/`, alertes push Home Assistant `8+` (`mobile_app_pixel_8_pro`) |
| **Plex Media Server** | `32400` | `http://192.168.0.120:32400/web` | Transcodage GPU Quadro P4000 (`device_requests` Nvidia), monte `/mnt:/mnt` |
| **Home Assistant** | `8123` | `http://192.168.0.120:8123` | Mode `host`. Requiert `dns_servers: ["192.168.0.1", "1.1.1.1"]` |
| **FileShare (FileBrowser)** | `8080` / `8443` | `http://192.168.0.120:8080` | Explorateur web sécurisé avec reverse-proxy Caddy. Stockage sur `/mnt/lacie/fileshare`, DB SQLite sur SSD (`/home/martin/portal_data/fileshare/config`) |
| **Duplicati** | `8200` | `http://192.168.0.120:8200` | Sauvegardes chiffrées distantes vers Google Drive |
| **qBittorrent** | `8085` | `http://192.168.0.120:8085` | Téléchargement isolé derrière le VPN Gluetun (PIA) |
| **LuckyBackup** | `8084` | `http://192.168.0.120:8084` | Synchronisation & miroir local rsync |
| **SFTPGo** | `8083` / `2222` | `http://192.168.0.120:8083` | Serveur SFTP & Web UI. Stockage unique sur `/mnt/lacie/sftp` (dossiers privés et partage commun `shared_data` dans `data/`) |
| **Terminal Web (ttyd)** | `7681` | `http://192.168.0.120:7681` | Shell interactif bash direct dans le navigateur |
| **Sandbox Chromium** | `3000` / `3001` | `https://192.168.0.120:3001` | Navigateur jetable Selkies derrière Gluetun VPN (`SELKIES_ENABLE_SHARING=false`) |
| **Tailscale** | — | `100.96.222.27` | VPN maillé avec SSH activé |
| **Samba** | `139`/`445` | `\\192.168.0.120\<partage>` | Partages Windows vers tous les points `/mnt/*` |

---

## 5. Commandes de Déploiement & Règles de Gestion

### Déploiement Ansible
Toujours exécuter depuis le répertoire `/home/martin/server-infra-ansible` :
```bash
cd /home/martin/server-infra-ansible
ansible-playbook playbooks/site.yml --check --diff
ansible-playbook playbooks/site.yml
# Pour cibler un seul service :
ansible-playbook playbooks/site.yml --tags marketplace_bot
# Pour rebuilder une image custom (caddy, web_terminal, marketplace_bot) :
ansible-playbook playbooks/site.yml --tags marketplace_bot -e rebuild_custom_images=true
```

### Règles d'Or :
1. **Zéro Interruption en cours de transfert** :
   Avant de modifier Samba ou démonter un volume `/mnt/*`, vérifier l'activité Samba :
   ```bash
   ps aux | grep smbd
   df -h /mnt/data
   ```
2. **Priorité Absolue : Ansible > Bootstrap (Zéro Dérive / No Drift)** :
   - **Toujours passer par Ansible en priorité** : Tout ajout, modification ou suppression de service, conteneur Docker, port, montage, variable ou template doit impérativement être déclaré dans `server-infra-ansible/` (`roles/`, `group_vars/all/vars.yml`, `playbooks/site.yml`, `*.j2`) et déployé via `ansible-playbook playbooks/site.yml`.
   - **Si l'action ne peut pas être gérée par Docker/site.yml** (ex. paquets APT de l'OS hôte, pilotes GPU Nvidia, Docker Engine, CLI système `/usr/local/bin/*`, crons, préparation d'une machine neuve) : maintenir à jour `playbooks/bootstrap.yml` (et `scripts/bootstrap.sh` pour l'installation minimale d'Ansible) :
     ```bash
     sudo /home/martin/server-infra-ansible/scripts/bootstrap.sh
     ansible-playbook playbooks/bootstrap.yml --ask-become-pass
     ```
     Aucune modification manuelle ne doit être faite sur le système hôte sans être consignée dans `playbooks/bootstrap.yml` afin de garantir qu'un futur déploiement sur un serveur vierge soit 100% reproductible.
3. **Syntaxe Jinja2 dans les Templates (`.j2`)** :
   - Les variables Ansible s'écrivent `{{ var }}` (et les directives `{% ... %}`).
   - Les template literals JavaScript `${var}` s'écrivent normalement `${var}` (aucun échappement `$${var}`), mais tout literal `{{` / `}}` éventuel en HTML/JS doit être échappé ou mis dans `{% raw %}...{% endraw %}`.
   - Les handlers de redémarrage utilisent `docker restart <conteneur>` (jamais `docker_container` partiel sans ses paramètres).
4. **Permissions des Fichiers** :
   Tous les fichiers dans `/home/martin/portal_data` et `/home/martin/server-infra-ansible` doivent appartenir à `martin:martin` (`uid=1000, gid=1000`), avec `group_vars/all/secrets.yml` en `0600`.

---

## 6. Maintenance & Sauvegardes

- **Snapshots automatiques quotidiens** :
  Tâche cron active à **03:00 AM** pour l'utilisateur `martin` :
  ```bash
  0 3 * * * /home/martin/portal_data/backups/backup_all.sh >/dev/null 2>&1
  ```
  Sauvegarde à froid/snapshot des bases SQLite Plex, configurations Home Assistant, règles Samba, et configs Duplicati dans `/mnt/wd6/backups/`.
- **Historique Git** :
  Conserver les commits propres et synchronisés avec GitHub :
  ```bash
  cd /home/martin/server-infra-ansible
  git status
  git push origin main
  ```
