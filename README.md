# Portal Homelab — Infrastructure Ansible (`server-infra-ansible`)

Conversion Ansible complète de l'infrastructure `server-infra` (Terraform → Ansible), sans dépendance d'état `.tfstate` ni hashes MD5 artificiels.

> **Important** : Ce dossier est prêt à l'emploi mais n'a pas encore remplacé le déploiement Terraform existant (`server-infra` n'a pas été modifié).

---

## Structure

- `ansible.cfg` : Configuration par défaut (inventaire, rôles, callback YAML)
- `requirements.yml` : Collections Ansible requises (`community.docker`, `ansible.posix`)
- `inventory/hosts.yml` : Hôte cible `portal` (`localhost` en exécution locale par défaut)
- `group_vars/all/vars.yml` : Toutes les variables globales et toggles de services (`enable_*`)
- `group_vars/all/secrets.yml` : Secrets migrés depuis `terraform.tfvars` *(exclu de Git via `.gitignore` ; voir `secrets.yml.example`)*
- `playbooks/bootstrap.yml` : Préparation d'une machine Debian vierge (paquets APT, Docker, GPU Nvidia, liens CLI, crons)
- `playbooks/site.yml` : Déploiement des 14 services/rôles Docker + dashboard
- `roles/` : Un rôle indépendant par service (`duckdns`, `fileshare`, `plex`, `sftp`, `torrent`, `homeassistant`, `samba`, `tailscale`, `duplicati`, `dashboard`, `web_terminal`, `sandbox_browser`, `luckybackup`, `marketplace_bot`)
- `scripts/` : Scripts utilitaires et de maintenance hôte

---

## Prérequis (si tu décides de basculer plus tard)

Tu peux soit exécuter le script minimal d'amorçage :
```bash
cd /home/martin/server-infra-ansible
sudo ./scripts/bootstrap.sh
```
*(Passe `--run` pour enchaîner automatiquement sur `playbooks/bootstrap.yml` sur une machine vierge.)*

Ou installer manuellement :
```bash
sudo apt-get update && sudo apt-get install -y ansible python3-docker python3-bcrypt
cd /home/martin/server-infra-ansible
ansible-galaxy collection install -r requirements.yml
```

---

## Commandes d'utilisation

### Déploiement complet
*(Note : `group_vars/all/secrets.yml` est chargé automatiquement par Ansible.)*
```bash
ansible-playbook playbooks/site.yml
```

### Déployer / mettre à jour un seul service (grâce aux tags)
```bash
ansible-playbook playbooks/site.yml --tags dashboard
ansible-playbook playbooks/site.yml --tags marketplace_bot
ansible-playbook playbooks/site.yml --tags plex
```

### Simulation sans modification (`--check --diff`)
```bash
ansible-playbook playbooks/site.yml --check --diff
```

### Bootstrap machine vierge
```bash
ansible-playbook playbooks/bootstrap.yml --ask-become-pass
```

> **Astuce sécurité** : Tu peux chiffrer `group_vars/all/secrets.yml` avec `ansible-vault encrypt group_vars/all/secrets.yml` puis lancer avec `--ask-vault-pass`.
