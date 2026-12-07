#!/bin/bash
set -e

MODELS_DIR="/home/martin/portal_data/colibri/models"
COLI="/home/martin/.local/share/colibri/runtime/colibri-v2.1.0/coli"
SETUP_JSON="/home/martin/.local/share/colibri/setup.json"

show_help() {
    echo "Usage: colibri-switch <modele>"
    echo ""
    echo "Modèles disponibles :"
    echo "  chat     | qwen     : Qwen3.6-35B-A3B (Discussion, raisonnement)"
    echo "  coder    | code     : Qwen3-Coder-30B-A3B (Programmation, scripts)"
    echo "  image    | img      : Qwen-Image-2.1 (Génération d'images)"
    echo "  stop     | unload   : Décharge le modèle et libère 100% de la VRAM GPU pour Plex"
    echo "  status   | current  : Affiche le modèle actuellement en cours d'exécution"
    echo ""
}

case "$1" in
    chat|qwen|35b)
        TARGET="qwen36-35b"
        NAME="Qwen3.6-35B-A3B"
        FAMILY="qwen36"
        ENGINE="/home/martin/colibri/c/qwen36"
        ;;
    coder|code|30b)
        TARGET="qwen3-coder-30b"
        NAME="Qwen3-Coder-30B-A3B"
        FAMILY="qwen36"
        ENGINE="/home/martin/colibri/c/qwen36"
        ;;
    stop|unload|off|veille)
        echo "=== Arrêt du serveur Colibri et libération complète de la VRAM & RAM ==="
        /home/martin/colibri/c/coli stop || true
        pkill -f "/home/martin/colibri/c/" || true
        echo "VRAM et RAM libérées avec succès pour Plex !"
        exit 0
        ;;
    image|img)
        TARGET="qwen-image-2.1"
        NAME="Qwen-Image-2.1"
        FAMILY="qwen_image"
        ENGINE="/home/martin/colibri/c/qwenimage"
        ;;
    status|current|list)
        echo "=== Modèles installés sur le serveur ==="
        for d in "$MODELS_DIR"/*; do
            if [ -d "$d" ] || [ -L "$d" ]; then
                b=$(basename "$d")
                echo " - $b ($(du -sh "$d" 2>/dev/null | cut -f1))"
            fi
        done
        echo ""
        echo "=== Modèle actuellement actif ==="
        CURRENT=$(ps aux | grep "coli web" | grep -v grep | sed -n 's/.*--model \([^ ]*\).*/\1/p' | xargs basename 2>/dev/null || echo "Aucun")
        echo "Actif: $CURRENT"
        exit 0
        ;;
    *)
        show_help
        exit 1
        ;;
esac

TARGET_PATH="$MODELS_DIR/$TARGET"
if [ ! -d "$TARGET_PATH" ] && [ ! -L "$TARGET_PATH" ]; then
    echo "Erreur: Le modèle '$TARGET' n'existe pas dans $MODELS_DIR"
    exit 1
fi

echo "[*] Arrêt du modèle Colibri actuel..."
$COLI stop >/dev/null 2>&1 || true
pkill -f "$COLI web" >/dev/null 2>&1 || true
pkill -f "/home/martin/colibri/c/qwen36" >/dev/null 2>&1 || true
pkill -f "/home/martin/colibri/c/deepseek_v4" >/dev/null 2>&1 || true
pkill -f "/home/martin/colibri/c/qwenimage" >/dev/null 2>&1 || true
sleep 2

echo "[*] Mise à jour de la configuration vers: $NAME ($TARGET)..."
python3 - << PYEOF
import json
with open("$SETUP_JSON", "r") as f:
    cfg = json.load(f)
cfg["model_dir"] = "$TARGET_PATH"
cfg["family"] = "$FAMILY"
cfg["engine"] = "$ENGINE"
cfg["launcher"] = "$COLI"
cfg["status"] = "ready"
cfg["model"]["id"] = "$TARGET"
cfg["model"]["name"] = "$NAME"
cfg["model"]["repo"] = None
cfg["model"]["revision"] = None
cfg["backend"] = "vulkan"
if "env" not in cfg:
    cfg["env"] = {}
cfg["env"]["COLI_ALLOW_INSECURE_BIND"] = "1"
cfg["env"]["COLI_ALLOWED_HOSTS"] = "*"
cfg["env"]["COLI_VULKAN"] = "1"
cfg["env"]["COLI_VK_TIER_GB"] = "2.0"
cfg["args"] = [
    "web",
    "--model",
    "$TARGET_PATH",
    "--host",
    "0.0.0.0",
    "--port",
    "8000",
    "--allowed-host",
    "*",
    "--auto-tier"
]
with open("$SETUP_JSON", "w") as f:
    json.dump(cfg, f, indent=2)
PYEOF

echo "[*] Démarrage du modèle $NAME en arrière-plan (Accélération GPU Vulkan)..."
COLI_ALLOW_INSECURE_BIND=1 COLI_ALLOWED_HOSTS=* COLI_VULKAN=1 COLI_VK_TIER_GB=2.0 $COLI start --background --no-browser

echo ""
echo "[✓] Colibri est maintenant actif avec : $NAME !"
echo "    Accès Web UI : http://192.168.0.120:8000/"
