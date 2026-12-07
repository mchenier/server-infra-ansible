#!/bin/bash
# Script execute au demarrage du conteneur LuckyBackup (ich777/luckybackup)
# Resout le probleme d'authentification X11 (No protocol specified / qt.qpa.xcb) pour les taches cron

# 1. Lien symbolique vers le fichier .Xauthority cree par TurboVNC dans /luckybackup
ln -sf /luckybackup/.Xauthority /root/.Xauthority

# 2. Variable XAUTHORITY pour l'environnement PAM / cron
if ! grep -q "XAUTHORITY" /etc/environment 2>/dev/null; then
    echo "XAUTHORITY=/luckybackup/.Xauthority" >> /etc/environment
fi
