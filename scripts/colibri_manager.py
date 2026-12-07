#!/usr/bin/env python3
"""
Colibri AI Dashboard Manager API
Expose l'état en direct et permet la bascule de modèle à la volée pour Aperture Dashboard.
"""

import http.server
import json
import os
import subprocess
import threading
import time
import urllib.request
import urllib.error
import urllib.parse

PORT = 8008
SWITCH_SCRIPT = "/home/martin/portal_data/colibri/colibri-switch.sh"
SETUP_JSON = "/home/martin/.local/share/colibri/setup.json"

STATE = {
    "switching": False,
    "switching_target": None,
    "last_switch_time": 0,
    "last_error": None
}
LOCK = threading.Lock()

MODELS_METADATA = {
    "qwen36-35b": {
        "key": "chat",
        "name": "Qwen3.6-35B MoE",
        "badge": "Discussion & Raisonnement",
        "desc": "Modèle généraliste de pointe, mode Thinking et logique avancée.",
        "icon": "🧠",
        "size": "23.1 Go (SSD NVMe)",
        "ram": "~20 Go RAM"
    },
    "qwen3-coder-30b": {
        "key": "coder",
        "name": "Qwen3 Coder 30B",
        "badge": "Code & Administration",
        "desc": "Spécialiste en scripts Bash, Python, SQL, Docker et programmation.",
        "icon": "💻",
        "size": "19.4 Go (SSD NVMe)",
        "ram": "~18 Go RAM"
    },
    "qwen-image-2.1": {
        "key": "image",
        "name": "Qwen Image 2.1",
        "badge": "Génération d'Images",
        "desc": "Générateur d'images locales Text-to-Image haute résolution.",
        "icon": "🎨",
        "size": "33.1 Go (SSD NVMe)",
        "ram": "~18 Go RAM"
    }
}

def get_colibri_health():
    try:
        req = urllib.request.Request("http://127.0.0.1:8000/health", headers={"User-Agent": "ApertureDashboard/1.0"})
        with urllib.request.urlopen(req, timeout=1.5) as res:
            return json.loads(res.read().decode())
    except Exception:
        return None

def get_current_model_id():
    try:
        with open(SETUP_JSON, "r") as f:
            cfg = json.load(f)
            md = cfg.get("model_dir", "")
            return os.path.basename(md) if md else None
    except Exception:
        return None

def get_gpu_stats():
    try:
        cmd = ["nvidia-smi", "--query-gpu=name,temperature.gpu,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().split(",")]
            if len(parts) >= 5:
                name = parts[0]
                temp_c = float(parts[1])
                used_mb = float(parts[2])
                total_mb = float(parts[3])
                util_pct = float(parts[4])
                vram_pct = round((used_mb / total_mb) * 100, 1) if total_mb > 0 else 0.0
                return {
                    "name": name,
                    "temp_c": temp_c,
                    "vram_used_mb": used_mb,
                    "vram_total_mb": total_mb,
                    "vram_percent": vram_pct,
                    "gpu_util_pct": util_pct,
                    "online": True
                }
    except Exception:
        pass
    return None

def get_status_payload():
    health = get_colibri_health()
    active_id = get_current_model_id()
    gpu_info = get_gpu_stats()
    
    online = health is not None and health.get("status") == "ok"
    sys_info = (health or {}).get("system", {})
    effective_active_id = active_id if online else None

    models_list = []
    for mid, meta in MODELS_METADATA.items():
        models_list.append({
            "id": mid,
            "key": meta["key"],
            "name": meta["name"],
            "badge": meta["badge"],
            "desc": meta["desc"],
            "icon": meta["icon"],
            "size": meta["size"],
            "ram": meta["ram"],
            "is_active": bool(online and mid == active_id)
        })
        
    return {
        "online": online,
        "switching": STATE["switching"],
        "switching_target": STATE["switching_target"],
        "active_model_id": effective_active_id,
        "active_model_name": MODELS_METADATA.get(active_id, {}).get("name", active_id) if (online and active_id) else "Aucun (En veille - VRAM libre)",
        "engine_arch": (health or {}).get("arch", "inconnu") if online else "inactif",
        "engine_rss_gb": sys_info.get("engine_rss_gb", 0) if online else 0,
        "ram_total_gb": sys_info.get("ram_total_gb", 32),
        "ram_avail_gb": sys_info.get("ram_avail_gb", 0),
        "engine_cpu_pct": sys_info.get("engine_cpu_pct", 0) if online else 0,
        "gpu": gpu_info,
        "models": models_list,
        "last_error": STATE["last_error"]
    }

def perform_switch(target_key):
    with LOCK:
        STATE["switching"] = True
        STATE["switching_target"] = target_key
        STATE["last_error"] = None
        
    def worker():
        try:
            cmd = [SWITCH_SCRIPT, target_key]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if res.returncode != 0:
                with LOCK:
                    STATE["last_error"] = f"Échec de la commande ({res.returncode}): {res.stderr}"
            else:
                if target_key in ("stop", "unload", "off", "veille"):
                    time.sleep(1.0)
                else:
                    for _ in range(90):
                        time.sleep(1.0)
                        h = get_colibri_health()
                        if h and h.get("status") == "ok":
                            break
        except Exception as e:
            with LOCK:
                STATE["last_error"] = str(e)
        finally:
            with LOCK:
                STATE["switching"] = False
                STATE["switching_target"] = None
                STATE["last_switch_time"] = time.time()

    t = threading.Thread(target=worker, daemon=True)
    t.start()

class ColibriHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Silencieux pour ne pas encombrer les logs

    def send_cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_cors()
        self.end_headers()

    def do_GET(self):
        clean_path = urllib.parse.urlparse(self.path).path
        if clean_path in ("/status", "/api/colibri/status", "/"):
            payload = get_status_payload()
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_cors()
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        clean_path = urllib.parse.urlparse(self.path).path
        if clean_path in ("/switch", "/api/colibri/switch"):
            if STATE["switching"]:
                self.send_response(409)
                self.send_cors()
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Bascule déjà en cours"}).encode())
                return

            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                data = json.loads(body)
                target = data.get("target") or data.get("model")
                if target not in ("chat", "coder", "image", "qwen", "code", "img", "stop", "unload", "off", "veille"):
                    self.send_response(400)
                    self.send_cors()
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": f"Modèle inconnu: {target}"}).encode())
                    return

                perform_switch(target)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_cors()
                self.end_headers()
                self.wfile.write(json.dumps({"status": "switching", "target": target}).encode())
            except Exception as e:
                self.send_response(500)
                self.send_cors()
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
        else:
            self.send_response(404)
            self.end_headers()

def main():
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), ColibriHandler)
    server.serve_forever()

if __name__ == "__main__":
    main()
