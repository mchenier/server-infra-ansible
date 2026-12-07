#!/usr/bin/env python3
"""
portal-marketplace-bot
Surveillance Facebook Marketplace avec évaluation des deals par Google Gemini
Support de rayons ajustables par recherche et API REST de configuration intégrée
"""

import os
import sys
import json
import time
import random
import sqlite3
import re
import threading
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SEARCH_QUERY = os.environ.get("SEARCH_QUERY", "laptop").strip()
SEARCH_CITY = os.environ.get("SEARCH_CITY", "quebec").strip()
SEARCH_RADIUS_KM = int(os.environ.get("SEARCH_RADIUS_KM", "40"))
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", "600"))
BOT_PORT = int(os.environ.get("BOT_PORT", "8088"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
DASHBOARD_DIR = os.environ.get("DASHBOARD_DIR", "/dashboard")
HA_URL = os.environ.get("HA_URL", "http://192.168.0.120:8123").strip().rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "").strip()
HA_NOTIFY_SERVICE = os.environ.get("HA_NOTIFY_SERVICE", "mobile_app_pixel_8_pro").strip()
try:
    HA_NOTIFY_MIN_SCORE = int(os.environ.get("HA_NOTIFY_MIN_SCORE") or "8")
except (TypeError, ValueError):
    HA_NOTIFY_MIN_SCORE = 8

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DB_PATH = os.path.join(DATA_DIR, "deals.db")
COOKIES_PATH = os.path.join(DATA_DIR, "cookies.json")
DEALS_JSON_PATH = os.path.join(DASHBOARD_DIR, "deals.json")

# Modèle ultra-économique Google Gemini 3.1 Flash-Lite (strict, sans fallback)
GEMINI_MODELS = [
    "gemini-3.1-flash-lite"
]

MAX_NEW_EVALS_PER_SEARCH = 20

IGNORED_PHRASES = {
    "annonces récentes", "aujourd'hui", "nouveau", "nouveautés", "nouveauté",
    "sponsorisé", "en vedette", "marketplace", "livraison", "expédié",
    "résultats", "suggestions", "tous les articles", "filtres", "articles sponsorisés"
}

def normalize_price_bound(val):
    if val is None or val == "":
        return None
    try:
        num = int(float(val))
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


def is_obvious_noise_listing(title):
    """Élimine uniquement les entrées sans texte ou entêtes évidentes de l'interface Facebook."""
    if not title or len(title.strip()) < 3:
        return True, "Titre vide ou trop court"
    if title.lower() in IGNORED_PHRASES:
        return True, f"Libellé d'entête Facebook ignoré : '{title}'"
    return False, ""

def is_obvious_mismatch(title, query, search_name):
    """Pré-filtrage par mots-clés pour éviter de gaspiller des appels API sur des annonces manifestement hors-sujet."""
    t_lower = (title or "").lower()
    q_lower = (f"{query} {search_name}").lower()

    # Rachat ou recherche (non-vendeur)
    if any(k in t_lower for k in ["cherche", "recherche", "wanted", "looking for", "achat cash", "achat comptant", "on achète", "we buy"]):
        return True, "Annonce de recherche ou rachat (non-vendeur)"

    # Accessoires génériques ou composants isolés hors-sujets (évite les appels API inutiles)
    if any(w in t_lower for w in ["imprimante 3d", "bambu lab", "3d printer", "filament", "tablette", "tablet", "bureau gamer", "chaise gaming", "fauteuil", "alimentation pc", "power supply", "bloc d'alimentation"]):
        return True, f"Article hors-sujet évident ({title})"

    # Mémoire vive (RAM) vendue seule
    if any(w in t_lower for w in ["barrette", "so-dimm", "sodimm", "ddr4 3200", "ddr5 4800", "ddr5 5600", "ddr5 6000", "ram ddr4", "ram ddr5", "kingston hyperx"]):
        if not any(dev in t_lower for dev in ["laptop", "ordinateur", "portable", "pc", "macbook"]):
            return True, f"Composant mémoire seul ({title})"

    # Moniteurs/écrans externes seuls
    if any(w in t_lower for w in ["moniteur", "écran externe", "ecran externe", "écran portable", "ecran portable", "écran 24", "écran 27", "écran 32"]):
        if not any(dev in t_lower for dev in ["laptop", "portable", "macbook"]):
            return True, f"Moniteur seul ({title})"

    # Consoles et appareils mobiles
    if any(w in t_lower for w in ["steam deck", "switch oled", "nintendo switch", "ps4", "ps5", "xbox", "msi claw", "rog ally"]):
        if not any(dev in t_lower for dev in ["laptop", "ordinateur", "portable"]):
            return True, f"Console de jeux ({title})"

    # Recherche MacBook
    if "macbook" in q_lower:
        if any(w in t_lower for w in ["chromebook", "imac", "mac mini", "mac pro", "ipad", "dell", "hp", "lenovo", "thinkpad", "asus", "acer aspire", "switch nintendo", "ps5", "xbox"]):
            if "macbook" not in t_lower:
                return True, f"Hors-sujet pour MacBook ({title})"

    # Recherche Carte graphique
    if "carte graphique" in q_lower or "gpu" in q_lower:
        if any(w in t_lower for w in ["souris", "clavier gaming", "casque gamer", "chaise gaming", "bureau gamer", "tapis de souris", "carte mère", "motherboard", "serveur rack"]):
            if not any(g in t_lower for g in ["rtx", "gtx", "radeon", "rx"]):
                return True, f"Accessoire hors-sujet pour GPU ({title})"

    return False, ""


# Événement pour déclencher un scan immédiat (ex: lors d'un changement de rayon ou clic bouton)
scan_trigger_event = threading.Event()
current_bot_status = "initializing"
current_bot_message = "Initialisation du bot de surveillance..."
last_scan_time = None

DEMO_DEALS = [
    {
        "id": "demo_1",
        "title": "Lenovo ThinkPad T14 Gen 2 - i7 11e gén / 16GB / 512GB SSD",
        "price": "240 $",
        "location": "Sainte-Foy, QC",
        "url": "https://www.facebook.com/marketplace",
        "image_url": "https://images.unsplash.com/photo-1588872657578-7efd1f1555ed?w=600&auto=format&fit=crop&q=80",
        "score": 9,
        "verdict": "Excellente aubaine",
        "estimated_specs": "Intel Core i7-1165G7, 16 Go DDR4, SSD NVMe 512 Go, écran FHD IPS",
        "market_comparison": "Environ 40% sous la valeur normale de revente (valeur ~400 $)",
        "highlights": [
            "Gamme professionnelle ThinkPad réputée pour sa fiabilité et robustesse",
            "Configuration très confortable pour télétravail, multitâche et programmation",
            "Prix exceptionnel sous la barre des 250 $"
        ],
        "search_query": "laptop",
        "search_radius": 40,
        "created_at": "Il y a 25 min",
        "seller_name": "Martin L.",
        "seller_join_date": "Sur Facebook depuis 2012",
        "seller_year": 2012,
        "seller_rating": "5.0 ★"
    },
    {
        "id": "demo_2",
        "title": "Dell XPS 13 9305 4K Touch - i7 16GB RAM 512GB",
        "price": "380 $",
        "location": "Lévis, QC",
        "url": "https://www.facebook.com/marketplace",
        "image_url": "https://images.unsplash.com/photo-1593642632823-8f785ba67e45?w=600&auto=format&fit=crop&q=80",
        "score": 8,
        "verdict": "Très bon prix",
        "estimated_specs": "Intel Core i7, 16 Go RAM, SSD 512 Go, superbe écran 4K InfinityEdge",
        "market_comparison": "Environ 30% sous le prix moyen du marché",
        "highlights": [
            "Châssis premium ultra-fin en aluminium et fibre de carbone",
            "Écran tactile 4K haute fidélité très recherché",
            "Vérifier l'usure de la batterie avant l'achat"
        ],
        "search_query": "laptop",
        "search_radius": 40,
        "created_at": "Il y a 1h",
        "seller_name": "Alex Tremblay",
        "seller_join_date": "Sur Facebook depuis 2018",
        "seller_year": 2018,
        "seller_rating": "(8)"
    },
    {
        "id": "demo_3",
        "title": "MacBook Air M1 (2020) Gris Cosmique - 8GB / 256GB - État Neuf",
        "price": "490 $",
        "location": "Québec, QC",
        "url": "https://www.facebook.com/marketplace",
        "image_url": "https://images.unsplash.com/photo-1611186871348-b1ce696e52c9?w=600&auto=format&fit=crop&q=80",
        "score": 8,
        "verdict": "Bonne affaire",
        "estimated_specs": "Puce Apple Silicon M1, 8 Go mémoire unifiée, 256 Go SSD",
        "market_comparison": "Se vend habituellement entre 550 $ et 650 $ au Québec",
        "highlights": [
            "Excellente autonomie (15h+) et silence absolu (fanless)",
            "Très populaire et conserve une excellente valeur de revente",
            "Vérifier le nombre de cycles de la batterie (Idéal < 250 cycles)"
        ],
        "search_query": "laptop",
        "search_radius": 25,
        "created_at": "Il y a 2h",
        "seller_name": "Sophie Gagnon",
        "seller_join_date": "Sur Facebook depuis 2025",
        "seller_year": 2025,
        "seller_rating": None
    }
]

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def get_default_config():
    return {
        "searches": [
            {
                "id": "search_1",
                "name": "Recherche principale",
                "query": SEARCH_QUERY or "article",
                "city": SEARCH_CITY,
                "radius_km": SEARCH_RADIUS_KM,
                "min_price": None,
                "max_price": None,
                "instruction": "",
                "enabled": True
            }
        ],
        "check_interval": CHECK_INTERVAL,
        "min_score": 7
    }

def load_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isfile(CONFIG_PATH):
        cfg = get_default_config()
        save_config(cfg)
        return cfg
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "searches" not in data or not isinstance(data["searches"], list):
            data["searches"] = get_default_config()["searches"]
        # Validation & correction des valeurs
        for idx, s in enumerate(data["searches"]):
            if "radius_km" not in s or not isinstance(s["radius_km"], (int, float)):
                s["radius_km"] = SEARCH_RADIUS_KM
            s["radius_km"] = int(max(5, min(250, s["radius_km"])))
            if "query" not in s or not s["query"]:
                s["query"] = SEARCH_QUERY or "article"
            if "city" not in s or not s["city"]:
                s["city"] = SEARCH_CITY
            if "enabled" not in s:
                s["enabled"] = True
            if "id" not in s:
                s["id"] = f"search_{idx+1}"
            if "name" not in s:
                s["name"] = s["query"].capitalize()
            if "instruction" not in s:
                s["instruction"] = ""
            s["min_price"] = normalize_price_bound(s.get("min_price"))
            s["max_price"] = normalize_price_bound(s.get("max_price"))
            if s["min_price"] is not None and s["max_price"] is not None and s["min_price"] > s["max_price"]:
                s["min_price"], s["max_price"] = s["max_price"], s["min_price"]
        return data
    except Exception as e:
        log(f"Erreur chargement config.json ({e}), restauration défauts.")
        cfg = get_default_config()
        save_config(cfg)
        return cfg

def save_config(cfg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)
        return True
    except Exception as e:
        log(f"Erreur sauvegarde config.json: {e}")
        return False

def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DASHBOARD_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            id TEXT PRIMARY KEY,
            title TEXT,
            price TEXT,
            location TEXT,
            url TEXT,
            image_url TEXT,
            score INTEGER,
            verdict TEXT,
            estimated_specs TEXT,
            market_comparison TEXT,
            highlights TEXT,
            gemini_raw TEXT,
            search_query TEXT,
            search_radius INTEGER,
            is_demo INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Migration progressive si les colonnes n'existaient pas
    existing_cols = {r[1] for r in cur.execute("PRAGMA table_info(deals)").fetchall()}
    columns_to_ensure = [
        ("search_id", "TEXT"),
        ("search_name", "TEXT"),
        ("search_query", "TEXT"),
        ("search_radius", "INTEGER"),
        ("search_instruction", "TEXT"),
        ("seller_name", "TEXT"),
        ("seller_join_date", "TEXT"),
        ("seller_year", "INTEGER"),
        ("seller_rating", "TEXT"),
        ("description", "TEXT"),
        ("needs_retry", "INTEGER DEFAULT 0"),
        ("retry_count", "INTEGER DEFAULT 0"),
        ("is_deleted", "INTEGER DEFAULT 0"),
        ("fb_item_id", "TEXT"),
        ("notified_at", "TEXT")
    ]
    for col, ctype in columns_to_ensure:
        try:
            cur.execute(f"ALTER TABLE deals ADD COLUMN {col} {ctype}")
        except Exception:
            pass
    if "notified_at" not in existing_cols:
        cur.execute("UPDATE deals SET notified_at = COALESCE(created_at, 'migrated') WHERE notified_at IS NULL")
    cur.execute("UPDATE deals SET fb_item_id = id WHERE fb_item_id IS NULL")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_deals_search_fb ON deals(search_id, fb_item_id)")
    conn.commit()
    conn.close()


def upsert_deal(
    cur, row_id, fb_item_id, title, price, location, full_url, img_url,
    score, verdict, estimated_specs="", market_comparison="", highlights_json="[]",
    gemini_raw="", search_id="search_1", search_name="", search_query="",
    search_radius=40, search_instruction="", seller_name=None,
    seller_join_date=None, seller_year=None, seller_rating=None,
    description="", needs_retry=0, retry_count=0, is_deleted=0
):
    cur.execute("""
        INSERT INTO deals
        (id, fb_item_id, title, price, location, url, image_url, score, verdict,
         estimated_specs, market_comparison, highlights, gemini_raw,
         search_id, search_name, search_query, search_radius, search_instruction,
         seller_name, seller_join_date, seller_year, seller_rating, description,
         is_demo, needs_retry, retry_count, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            fb_item_id = excluded.fb_item_id,
            title = excluded.title,
            price = excluded.price,
            location = excluded.location,
            url = excluded.url,
            image_url = excluded.image_url,
            score = excluded.score,
            verdict = excluded.verdict,
            estimated_specs = excluded.estimated_specs,
            market_comparison = excluded.market_comparison,
            highlights = excluded.highlights,
            gemini_raw = excluded.gemini_raw,
            search_id = excluded.search_id,
            search_name = excluded.search_name,
            search_query = excluded.search_query,
            search_radius = excluded.search_radius,
            search_instruction = excluded.search_instruction,
            seller_name = excluded.seller_name,
            seller_join_date = excluded.seller_join_date,
            seller_year = excluded.seller_year,
            seller_rating = excluded.seller_rating,
            description = excluded.description,
            is_demo = 0,
            needs_retry = excluded.needs_retry,
            retry_count = excluded.retry_count,
            is_deleted = excluded.is_deleted,
            updated_at = CURRENT_TIMESTAMP
    """, (
        row_id, fb_item_id, title, price, location, full_url, img_url, score, verdict,
        estimated_specs, market_comparison, highlights_json, gemini_raw,
        search_id, search_name, search_query, search_radius, search_instruction,
        seller_name, seller_join_date, seller_year, seller_rating, description,
        needs_retry, retry_count, is_deleted
    ))


def send_ha_notification(title, message, target_url="", image_url="", tag="deal-radar"):
    if not HA_TOKEN or not HA_NOTIFY_SERVICE:
        return False, "HA_TOKEN non configuré"
    endpoint = f"{HA_URL}/api/services/notify/{HA_NOTIFY_SERVICE}"
    dest_url = target_url or "http://192.168.0.120/deals.html"
    data_payload = {
        "channel": "Deal Radar",
        "importance": "high",
        "group": "deal-radar",
        "tag": str(tag),
        "clickAction": dest_url,
        "url": dest_url,
    }
    if image_url and str(image_url).startswith("http"):
        data_payload["image"] = image_url
    body = json.dumps({
        "title": str(title)[:120],
        "message": str(message)[:500],
        "data": data_payload,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Authorization": f"Bearer {HA_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except Exception as e:
        return False, str(e)


def maybe_notify_deal(row_id, title, price, location, full_url, img_url, score, verdict, search_name):
    if not HA_TOKEN or not HA_NOTIFY_SERVICE:
        return False
    try:
        score_int = int(score or 0)
    except (TypeError, ValueError):
        return False
    if score_int < HA_NOTIFY_MIN_SCORE:
        return False

    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT notified_at, COALESCE(is_deleted, 0) FROM deals WHERE id = ?",
        (row_id,)
    ).fetchone()
    if not row or row[0] is not None or row[1]:
        conn.close()
        return False

    label = (search_name or "Deal Radar").strip()
    icon = "🏆" if score_int >= 9 else "💎"
    price_txt = f" — {price}" if price else ""
    notif_title = f"{icon} Pépite [{label}] ({score_int}/10){price_txt}"
    parts = [title or "Nouvelle aubaine"]
    if location:
        parts.append(f"📍 {location}")
    if verdict:
        parts.append(verdict)
    notif_msg = "\n".join(parts)

    ok, info = send_ha_notification(
        title=notif_title,
        message=notif_msg,
        target_url=full_url,
        image_url=img_url,
        tag=f"deal_{row_id}",
    )
    if ok:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE deals SET notified_at = ? WHERE id = ?", (now_str, row_id))
        conn.commit()
        log(f"📱 Notification envoyée ({HA_NOTIFY_SERVICE}) : {notif_title}")
    else:
        log(f"⚠️ Échec notification Home Assistant ({info}) pour {row_id}")
    conn.close()
    return ok

def extract_seller_and_details(detail_page, url):
    """Extrait l'ancienneté Facebook du vendeur, son nom, sa note et la description de l'annonce."""
    try:
        detail_page.goto(url, wait_until="domcontentloaded", timeout=20000)
        detail_page.wait_for_timeout(2000)
        text = detail_page.inner_text("body")
        lines = [l.strip() for l in text.split("\n") if l.strip()]

        # 1. Date d'arrivée du vendeur sur Facebook
        join_match = re.search(r'(?:Sur Facebook depuis|A rejoint Facebook en|Membre depuis|Joined Facebook in)\s*(\d{4})', text, re.IGNORECASE)
        seller_join_date = join_match.group(0) if join_match else None
        seller_year = int(join_match.group(1)) if join_match else None

        # 2. Nom et évaluation du vendeur
        seller_name = None
        seller_rating = None

        for i, line in enumerate(lines):
            if any(h in line.lower() for h in ['renseignements sur le vendeur', 'seller information', 'détails sur le vendeur']):
                sub_lines = lines[i+1:i+6]
                for sl in sub_lines:
                    if sl.lower() in ['renseignements sur le vendeur', 'seller information', 'détails sur le vendeur']:
                        continue
                    if any(k in sl.lower() for k in ['sur facebook depuis', 'a rejoint', 'joined']):
                        continue
                    if re.match(r'^\(\d+\)$', sl) or 'noté' in sl.lower() or '★' in sl:
                        seller_rating = sl
                        continue
                    if not seller_name and len(sl) > 1 and len(sl) < 50:
                        seller_name = sl
                break

        # 3. Description
        desc_lines = []
        in_desc = False
        for line in lines:
            if line.lower() in ['état', 'nouveau', 'd’occasion – comme neuf', 'd’occasion – bon état'] or 'renseignements' in line.lower():
                in_desc = True
                continue
            if in_desc:
                if any(h in line.lower() for h in ['renseignements sur le vendeur', 'seller information', 'détails sur le vendeur', 'le lieu est approximatif']):
                    break
                desc_lines.append(line)
        description = "\n".join(desc_lines[:6]).strip()

        return {
            "seller_name": seller_name,
            "seller_join_date": seller_join_date,
            "seller_year": seller_year,
            "seller_rating": seller_rating,
            "description": description
        }
    except Exception as e:
        log(f"Erreur extraction profil vendeur ({url}): {e}")
        return {
            "seller_name": None,
            "seller_join_date": None,
            "seller_year": None,
            "seller_rating": None,
            "description": ""
        }

def evaluate_deal_with_gemini(
    title, price, location, image_url,
    instruction="", search_name="", search_query="",
    seller_name="", seller_join_date="", seller_year=None, seller_rating="", description=""
):
    if not GEMINI_API_KEY:
        log("Pas de clé API Gemini configurée, évaluation par défaut.")
        return {
            "is_match": True,
            "score": 7,
            "verdict": "Non évalué (clé API manquante)",
            "estimated_specs": "Non déterminé",
            "market_comparison": "Comparaison non disponible",
            "highlights": ["Clé API Gemini non définie dans la configuration."]
        }

    target_object = search_name or search_query or "Article recherché"
    user_instruction = instruction.strip() if instruction and instruction.strip() else "Trouve les meilleures affaires pour ce sujet selon le marché québécois usagé."
    seller_info = f"{seller_name or 'Non spécifié'} (Sur Facebook : {seller_join_date or 'Non précisé'} | Évaluation : {seller_rating or 'Aucune'})"

    prompt = f"""Tu es un assistant expert qui évalue les annonces d'occasion sur Facebook Marketplace au Québec.

RECHERCHE DE L'UTILISATEUR :
- Sujet recherché : {target_object} (terme Marketplace : {search_query})
- Consignes et critères de l'utilisateur :
\"\"\"{user_instruction}\"\"\"

ANNONCE ANALYSÉE :
- Titre : {title}
- Prix affiché : {price}
- Lieu : {location}
- Vendeur : {seller_info}
- Description fournie : {description or 'Aucune description détaillée'}

DIRECTIVES :
1. Les consignes de l'utilisateur ci-dessus sont ta priorité absolue : adapte ton analyse, tes filtres et ta notation en fonction de ce qu'il a demandé.
2. Pertinence : si l'article est manifestement hors-sujet (ex: un spam, une offre de rachat de matériel, ou un accessoire seul sans le produit principal), ou s'il contredit directement ce que l'utilisateur a demandé d'exclure : indique "is_match": false et "score": 0.
3. Notation sur 10 de l'aubaine (selon les critères de l'utilisateur et le marché d'occasion au Québec) :
   - 9-10 : Excellente opportunité (très bon prix, répond parfaitement aux attentes)
   - 7-8 : Bon deal (bon rapport qualité/prix, conforme)
   - 5-6 : Prix standard du marché
   - 1-4 : Moins intéressant, trop cher ou éloigné des souhaits de l'utilisateur
4. Rédige un avis clair et concis, estime les caractéristiques techniques réelles, compare au marché usagé local et fournis 2 à 3 points d'attention utiles pour l'acheteur (incluant la vérification du profil vendeur si pertinent).

Réponds STRICTEMENT au format JSON sans texte autour :
{{
  "is_match": true,
  "score": 8,
  "verdict": "Très bon prix",
  "estimated_specs": "Caractéristiques principales de l'article",
  "market_comparison": "Comparaison avec la valeur d'occasion habituelle au Québec",
  "highlights": ["point 1", "point 2", "point 3"]
}}
"""

    for model_name in GEMINI_MODELS:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "responseMimeType": "application/json",
                    "maxOutputTokens": 700,
                    "thinkingConfig": {
                        "thinkingBudget": 0
                    }
                }
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=25) as res:
                data = json.loads(res.read().decode())
                cand = data.get("candidates", [])[0]
                text_content = cand.get("content", {}).get("parts", [])[0].get("text", "")
                parsed = json.loads(text_content.strip())
                if isinstance(parsed, dict):
                    parsed["evaluator"] = f"Gemini ({model_name})"
                return parsed
        except urllib.error.HTTPError as e:
            if e.code == 429:
                log(f"Gemini {model_name} HTTP 429 (Quota atteint / indisponible). Passage au modèle suivant...")
            else:
                log(f"Gemini {model_name} HTTP {e.code}: {e.reason}")
            continue
        except Exception as e:
            log(f"Erreur analyse Gemini ({model_name}): {e}")
            continue

    log(f"Gemini indisponible (quota ou 503) pour : {title}")
    return None

def evaluate_deal(
    title, price, location, image_url,
    instruction="", search_name="", search_query="",
    seller_name="", seller_join_date="", seller_year=None, seller_rating="", description=""
):
    # Évaluation IA exclusive Google Gemini API (aucun secours local Colibri)
    if GEMINI_API_KEY:
        gemini_res = evaluate_deal_with_gemini(
            title=title, price=price, location=location, image_url=image_url,
            instruction=instruction, search_name=search_name, search_query=search_query,
            seller_name=seller_name, seller_join_date=seller_join_date, seller_year=seller_year,
            seller_rating=seller_rating, description=description
        )
        if gemini_res:
            log(f"Évaluation réussie par Gemini ({gemini_res.get('evaluator')}) pour : {title[:40]} -> Score {gemini_res.get('score')}/10")
            return gemini_res

    # Si Gemini est indisponible : mise en file d'attente pour réessai (pas de secours local)
    log(f"Gemini indisponible pour : {title[:40]}")
    return {
        "is_match": True,
        "score": -1,
        "verdict": "En attente d'évaluation IA (Gemini)",
        "estimated_specs": "",
        "market_comparison": "",
        "highlights": ["Évaluation planifiée au prochain passage"],
        "evaluator": "En attente IA",
        "needs_retry": True
    }

def get_db_deals():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT * FROM deals 
        WHERE score >= 1 AND COALESCE(is_deleted, 0) = 0
        ORDER BY score DESC, created_at DESC 
        LIMIT 150
    """)
    rows = cur.fetchall()
    conn.close()

    deals = []
    for r in rows:
        try:
            highlights = json.loads(r["highlights"]) if r["highlights"] else []
        except Exception:
            highlights = [r["highlights"]] if r["highlights"] else []

        evaluator = "Gemini"
        if "gemini_raw" in r.keys() and r["gemini_raw"]:
            try:
                g_raw = json.loads(r["gemini_raw"])
                if isinstance(g_raw, dict) and g_raw.get("evaluator"):
                    cand = g_raw["evaluator"]
                    if "heuristique" not in str(cand).lower():
                        evaluator = cand
            except Exception:
                pass

        deals.append({
            "id": r["id"],
            "title": r["title"],
            "price": r["price"],
            "location": r["location"],
            "url": r["url"],
            "image_url": r["image_url"],
            "score": r["score"],
            "verdict": r["verdict"],
            "evaluator": evaluator,
            "estimated_specs": r["estimated_specs"],
            "market_comparison": r["market_comparison"],
            "highlights": highlights,
            "search_id": r["search_id"] if "search_id" in r.keys() and r["search_id"] else "search_1",
            "search_name": r["search_name"] if "search_name" in r.keys() and r["search_name"] else (r["search_query"].upper() if "search_query" in r.keys() else "LAPTOP"),
            "search_query": r["search_query"] if "search_query" in r.keys() else "laptop",
            "search_radius": r["search_radius"] if "search_radius" in r.keys() else 40,
            "search_instruction": r["search_instruction"] if "search_instruction" in r.keys() else "",
            "seller_name": r["seller_name"] if "seller_name" in r.keys() else None,
            "seller_join_date": r["seller_join_date"] if "seller_join_date" in r.keys() else None,
            "seller_year": r["seller_year"] if "seller_year" in r.keys() else None,
            "seller_rating": r["seller_rating"] if "seller_rating" in r.keys() else None,
            "description": r["description"] if "description" in r.keys() else "",
            "created_at": r["created_at"],
            "is_demo": bool(r["is_demo"])
        })
    return deals

def update_deals_json(status_code=None, status_message=None):
    global current_bot_status, current_bot_message, last_scan_time

    if status_code:
        current_bot_status = status_code
    if status_message:
        current_bot_message = status_message

    cfg = load_config()
    searches = cfg.get("searches", [])
    active_searches = [s for s in searches if s.get("enabled", True)]

    deals = get_db_deals()

    # Si la base est encore vide, injecter les démos pour un rendu visuel immédiat
    if not deals:
        deals = DEMO_DEALS
        has_real_deals = False
    else:
        has_real_deals = any(not d.get("is_demo") for d in deals)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    good_deals = sum(1 for d in deals if (d.get("score") or 0) >= 7)

    # Infos synthèse
    primary_query = active_searches[0]["query"] if active_searches else "laptop"
    primary_city = active_searches[0]["city"] if active_searches else "quebec"
    primary_radius = active_searches[0]["radius_km"] if active_searches else 40
    primary_instruction = active_searches[0].get("instruction", "") if active_searches else ""

    # Compter les annonces en attente de réessai
    pending_retries_count = 0
    try:
        conn_retry = sqlite3.connect(DB_PATH)
        c_retry = conn_retry.cursor()
        c_retry.execute("SELECT COUNT(*) FROM deals WHERE needs_retry = 1")
        pending_retries_count = c_retry.fetchone()[0]
        conn_retry.close()
    except Exception:
        pass

    payload = {
        "updated_at": now_str,
        "query": primary_query,
        "city": primary_city.capitalize(),
        "radius_km": primary_radius,
        "instruction": primary_instruction,
        "searches": searches,
        "bot_status": current_bot_status,
        "status_message": current_bot_message,
        "total_analyzed": len(deals),
        "good_deals_count": good_deals,
        "pending_retries_count": pending_retries_count,
        "has_real_deals": has_real_deals,
        "deals": deals
    }

    try:
        tmp_path = DEALS_JSON_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, DEALS_JSON_PATH)
    except Exception as e:
        log(f"Erreur écriture deals.json: {e}")

def load_cookies():
    if not os.path.isfile(COOKIES_PATH):
        return None
    try:
        with open(COOKIES_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)

        if isinstance(raw, dict) and "cookies" in raw:
            return raw["cookies"]

        if isinstance(raw, list):
            valid_cookies = []
            for c in raw:
                if isinstance(c, dict) and "name" in c and "value" in c:
                    valid_cookies.append({
                        "name": c["name"],
                        "value": str(c["value"]),
                        "domain": c.get("domain", ".facebook.com"),
                        "path": c.get("path", "/"),
                        "secure": c.get("secure", True)
                    })
            return valid_cookies
    except Exception as e:
        log(f"Erreur lecture cookies.json: {e}")
    return None

def process_pending_retries():
    """Réessaie d'analyser les annonces qui n'ont pas pu être évaluées à cause d'une indisponibilité temporaire d'API."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("""
            SELECT id, title, price, location, url, image_url, description, 
                   seller_name, seller_join_date, seller_year, seller_rating,
                   search_id, search_name, search_query, search_instruction,
                   COALESCE(retry_count, 0)
            FROM deals 
            WHERE needs_retry = 1 AND COALESCE(retry_count, 0) < 5
            ORDER BY created_at ASC
            LIMIT 10
        """)
        rows = cur.fetchall()
        conn.close()

        if not rows:
            return 0

        log(f"[File de Réessai] Tentative de ré-évaluation pour {len(rows)} annonce(s) en attente...")
        resolved_count = 0

        for r in rows:
            item_id, title, price, loc, full_url, img, desc, s_name, s_join, s_year, s_rating, s_id, s_name_cfg, s_query, s_inst, retry_cnt = r

            analysis = evaluate_deal(
                title=title, price=price, location=loc, image_url=img,
                instruction=s_inst, search_name=s_name_cfg, search_query=s_query,
                seller_name=s_name, seller_join_date=s_join, seller_year=s_year, seller_rating=s_rating,
                description=desc
            )

            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()

            # Si l'évaluation n'a pas pu aboutir (IA indisponible)
            if analysis.get("score") == -1:
                conn.close()
                log(f"  [Réessai] IA toujours indisponible pour : {title} (maintien de la note provisoire)")
                continue

            # Évaluation IA réussie
            if not analysis.get("is_match", True) or analysis.get("score", 0) <= 0:
                log(f"  [Réessai Résolu] Rejeté par l'IA : {title} ({analysis.get('verdict')})")
                c.execute("DELETE FROM deals WHERE id = ?", (item_id,))
            else:
                log(f"  [Réessai Résolu] VALIDÉ PAR L'IA ({analysis.get('evaluator', 'Gemini')}) [Score {analysis.get('score')}/10] : {title}")
                c.execute("""
                    UPDATE deals 
                    SET score = ?, verdict = ?, estimated_specs = ?, market_comparison = ?, 
                        highlights = ?, gemini_raw = ?, needs_retry = 0, retry_count = retry_count + 1
                    WHERE id = ?
                """, (
                    analysis.get("score", 5),
                    analysis.get("verdict", "Validé"),
                    analysis.get("estimated_specs", ""),
                    analysis.get("market_comparison", ""),
                    json.dumps(analysis.get("highlights", []), ensure_ascii=False),
                    json.dumps(analysis, ensure_ascii=False),
                    item_id
                ))
                resolved_count += 1

            conn.commit()
            conn.close()
            if analysis.get("is_match", True) and analysis.get("score", 0) >= HA_NOTIFY_MIN_SCORE:
                maybe_notify_deal(
                    row_id=item_id,
                    title=title,
                    price=price,
                    location=loc,
                    full_url=full_url,
                    img_url=img,
                    score=analysis.get("score", 0),
                    verdict=analysis.get("verdict", "Validé"),
                    search_name=s_name_cfg,
                )
            time.sleep(4.0)  # Pause pour respecter la limite Free Tier de 15 requêtes/min

        return resolved_count
    except Exception as e:
        log(f"Erreur process_pending_retries: {e}")
        return 0

def scrape_marketplace():
    global last_scan_time
    cookies = load_cookies()
    if not cookies:
        log("Fichier cookies.json absent ou vide dans /data. En attente de session Facebook.")
        update_deals_json(
            status_code="need_cookies",
            status_message="En attente de session Facebook (déposez cookies.json dans /home/martin/portal_data/marketplace_bot/)"
        )
        return

    cfg = load_config()
    searches = [s for s in cfg.get("searches", []) if s.get("enabled", True)]
    if not searches:
        log("Aucune recherche active dans la configuration.")
        update_deals_json(status_code="idle", status_message="Aucune recherche active configurée.")
        return

    update_deals_json(status_code="scanning", status_message=f"Analyse de {len(searches)} recherche(s) avec rayons ajustés...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled"
            ]
        )
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            locale="fr-CA"
        )

        try:
            context.add_cookies(cookies)
        except Exception as e:
            log(f"Avertissement injection cookies: {e}")

        page = context.new_page()

        try:
            total_new_deals = 0

            for s in searches:
                search_id = s.get("id", "search_1")
                query = s.get("query", "laptop")
                city = s.get("city", "quebec")
                radius = int(s.get("radius_km", 40))
                search_name = s.get("name", query)
                instruction = s.get("instruction", "")
                min_price = normalize_price_bound(s.get("min_price"))
                max_price = normalize_price_bound(s.get("max_price"))

                price_params = ""
                price_parts = []
                if min_price is not None and min_price > 0:
                    price_params += f"&minPrice={min_price}"
                    price_parts.append(f"min {min_price}$")
                elif min_price == 0:
                    price_parts.append("min 0$")
                if max_price is not None and max_price > 0:
                    price_params += f"&maxPrice={max_price}"
                    price_parts.append(f"max {max_price}$")
                price_log = f", {', '.join(price_parts)}" if price_parts else ""

                encoded_query = urllib.parse.quote(query)

                # Scan Hybride : 1) Récents (pour capturer les nouveaux ajouts) + 2) Pertinence (tri FB natif pour les meilleures affaires actives)
                scan_modes = [
                    ("Récents", f"https://www.facebook.com/marketplace/{city}/search/?query={encoded_query}&radius={radius}{price_params}&deliveryMethod=local_pick_up&sortBy=creation_time_descend"),
                    ("Pertinence", f"https://www.facebook.com/marketplace/{city}/search/?query={encoded_query}&radius={radius}{price_params}&deliveryMethod=local_pick_up")
                ]

                candidate_links = []
                seen_item_ids = set()

                for mode_label, search_url in scan_modes:
                    log(f"Scan [{search_name} - {mode_label}] : {query} à {city} (rayon {radius} km{price_log})")
                    try:
                        page.goto(search_url, wait_until="networkidle", timeout=30000)
                        page.wait_for_timeout(2500)
                        page.mouse.wheel(0, 800)
                        page.wait_for_timeout(1500)

                        content = page.content()
                        soup = BeautifulSoup(content, "html.parser")

                        links = soup.find_all("a", href=re.compile(r"/marketplace/item/\d+"))
                        log(f"[{search_name} - {mode_label}] {len(links)} annonce(s) détectée(s)")

                        if len(links) == 0:
                            if "login" in page.url or "checkpoint" in page.url:
                                log("Session Facebook expirée ou demande de ré-authentification.")
                                update_deals_json(
                                    status_code="need_cookies",
                                    status_message="Session Facebook expirée. Veuillez rafraîchir cookies.json"
                                )
                                browser.close()
                                return

                        for link in links:
                            href = link.get("href", "")
                            m = re.search(r"/marketplace/item/(\d+)", href)
                            if m:
                                item_id = m.group(1)
                                if item_id not in seen_item_ids:
                                    seen_item_ids.add(item_id)
                                    candidate_links.append((item_id, link))
                    except Exception as e_scan:
                        log(f"Erreur scan mode [{mode_label}] pour [{search_name}]: {e_scan}")

                log(f"[{search_name}] Total annonces uniques récoltées (Récents + Pertinence): {len(candidate_links)}")

                conn = sqlite3.connect(DB_PATH)
                cur = conn.cursor()

                new_for_this_search = 0

                for item_id, link in candidate_links:
                    row_id = f"{search_id}__{item_id}"
                    # Vérifier si déjà évalué POUR CETTE RECHERCHE (isole chaque recherche)
                    cur.execute(
                        "SELECT id FROM deals WHERE search_id = ? AND (fb_item_id = ? OR id = ? OR id = ?)",
                        (search_id, item_id, item_id, row_id)
                    )
                    if cur.fetchone():
                        continue

                    # Respect strict du quota Free Tier : limiter à MAX_NEW_EVALS_PER_SEARCH par cycle
                    if new_for_this_search >= MAX_NEW_EVALS_PER_SEARCH:
                        log(f"[{search_name}] Plafond Free Tier atteint ({MAX_NEW_EVALS_PER_SEARCH} nouvelles annonces). Les suivantes seront analysées au prochain scan.")
                        break

                    full_url = f"https://www.facebook.com/marketplace/item/{item_id}/"

                    # Extraire texte et image
                    img_tag = link.find("img")
                    img_url = img_tag.get("src", "") if img_tag else ""

                    card_text = link.get_text(separator="\n").strip()
                    lines = [l.strip() for l in card_text.split("\n") if l.strip()]

                    # Nettoyer les lignes inutiles ou entêtes Facebook
                    useful_lines = []
                    for l in lines:
                        cl = l.strip()
                        if not cl or cl.lower() in IGNORED_PHRASES:
                            continue
                        useful_lines.append(cl)

                    price = "Prix non spécifié"
                    for line in useful_lines:
                        if "$" in line:
                            price = line
                            break

                    other_lines = [
                        l for l in useful_lines
                        if l != price and len(l) > 1 and not re.match(r'^[\d\s\u00a0\u202f.,]+(?:C?\$|\$)$', l)
                    ]
                    title = other_lines[0] if other_lines else f"Article ({query})"
                    location = other_lines[1] if len(other_lines) > 1 else f"{city.capitalize()}, QC"

                    log(f"Annonce Marketplace découverte [{search_name} - {radius}km] : {title} | {price} ({location})")

                    # 1. Pré-filtrage générique : éliminer les titres vides ou entêtes d'interface
                    is_bad, bad_reason = is_obvious_noise_listing(title)
                    if is_bad:
                        log(f"  -> Ignoré : {title} ({bad_reason})")
                        upsert_deal(
                            cur, row_id, item_id, title, price, location, full_url, img_url,
                            score=0, verdict=bad_reason,
                            search_id=search_id, search_name=search_name, search_query=query,
                            search_radius=radius, is_deleted=1
                        )
                        conn.commit()
                        continue

                    # 1b. Pré-filtrage intelligent hors-sujet : préserve les quotas d'appels API
                    is_mismatch, mismatch_reason = is_obvious_mismatch(title, query, search_name)
                    if is_mismatch:
                        log(f"  -> Ignoré hors-sujet : {title} ({mismatch_reason})")
                        upsert_deal(
                            cur, row_id, item_id, title, price, location, full_url, img_url,
                            score=0, verdict=mismatch_reason,
                            search_id=search_id, search_name=search_name, search_query=query,
                            search_radius=radius, is_deleted=1
                        )
                        conn.commit()
                        continue

                    # 2. Extraction du profil vendeur et de la description (onglet secondaire)
                    seller_info = {"seller_name": None, "seller_join_date": None, "seller_year": None, "seller_rating": None, "description": ""}
                    try:
                        detail_page = context.new_page()
                        seller_info = extract_seller_and_details(detail_page, full_url)
                        detail_page.close()
                    except Exception as e_detail:
                        log(f"Erreur inspection annonce {full_url}: {e_detail}")

                    # 3. Évaluation approfondie par IA (Google Gemini exclusif)
                    analysis = evaluate_deal(
                        title, price, location, img_url, 
                        instruction=instruction, search_name=search_name, search_query=query,
                        seller_name=seller_info.get("seller_name"),
                        seller_join_date=seller_info.get("seller_join_date"),
                        seller_year=seller_info.get("seller_year"),
                        seller_rating=seller_info.get("seller_rating"),
                        description=seller_info.get("description")
                    )

                    # 4. Filtrage : si non conforme ou note insuffisante
                    if not analysis.get("is_match", True) or analysis.get("score", 0) <= 0:
                        log(f"  -> Rejeté : {title} ({analysis.get('verdict')})")
                        # Mémoriser le rejet en base pour ne plus JAMAIS gaspiller d'appel API dessus
                        upsert_deal(
                            cur, row_id, item_id, title, price, location, full_url, img_url,
                            score=0, verdict=analysis.get("verdict", "Non conforme"),
                            gemini_raw=json.dumps(analysis, ensure_ascii=False),
                            search_id=search_id, search_name=search_name, search_query=query,
                            search_radius=radius, search_instruction=instruction,
                            seller_name=seller_info.get("seller_name"),
                            seller_join_date=seller_info.get("seller_join_date"),
                            seller_year=seller_info.get("seller_year"),
                            seller_rating=seller_info.get("seller_rating"),
                            description=seller_info.get("description"),
                            is_deleted=1
                        )
                        conn.commit()
                        continue

                    needs_retry_val = 1 if analysis.get("needs_retry") else 0
                    score_val = analysis.get("score", 7)

                    seller_summary_log = f" [Vendeur: {seller_info.get('seller_name') or 'Inconnu'} | {seller_info.get('seller_join_date') or 'Ancienneté N/A'}]"
                    log(f"  -> VALIDÉ [{search_name}] [{analysis.get('evaluator', 'Gemini')}]{seller_summary_log} [Score {score_val}/10] : {title} ({analysis.get('verdict')})")

                    upsert_deal(
                        cur, row_id, item_id, title, price, location, full_url, img_url,
                        score=score_val,
                        verdict=analysis.get("verdict", "Non évalué"),
                        estimated_specs=analysis.get("estimated_specs", ""),
                        market_comparison=analysis.get("market_comparison", ""),
                        highlights_json=json.dumps(analysis.get("highlights", []), ensure_ascii=False),
                        gemini_raw=json.dumps(analysis, ensure_ascii=False),
                        search_id=search_id, search_name=search_name, search_query=query,
                        search_radius=radius, search_instruction=instruction,
                        seller_name=seller_info.get("seller_name"),
                        seller_join_date=seller_info.get("seller_join_date"),
                        seller_year=seller_info.get("seller_year"),
                        seller_rating=seller_info.get("seller_rating"),
                        description=seller_info.get("description"),
                        needs_retry=needs_retry_val,
                        is_deleted=0
                    )
                    conn.commit()
                    if not needs_retry_val and score_val >= HA_NOTIFY_MIN_SCORE:
                        maybe_notify_deal(
                            row_id=row_id,
                            title=title,
                            price=price,
                            location=location,
                            full_url=full_url,
                            img_url=img_url,
                            score=score_val,
                            verdict=analysis.get("verdict", "Non évalué"),
                            search_name=search_name,
                        )
                    new_for_this_search += 1
                    total_new_deals += 1
                    time.sleep(4.0)  # Pause de 4s (garantit max 15 requêtes/min pour le Free Tier)

                conn.close()
                log(f"[{search_name}] {new_for_this_search} nouvelle(s) annonce(s) évaluée(s).")
                time.sleep(2.0)  # Pause entre les recherches

            # Exécuter la file de réessai pour les annonces ayant échoué
            retried_count = process_pending_retries()

            last_scan_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log(f"Cycle de scan complet terminé. {total_new_deals} nouvelle(s) annonce(s) traitée(s), {retried_count} réessai(s) résolu(s).")
            update_deals_json(
                status_code="active",
                status_message=f"Actif ({total_new_deals} nouvelles annonces analysées, {retried_count} réessais résolus)"
            )

        except Exception as e:
            log(f"Erreur durant l'exécution Playwright: {e}")
            update_deals_json(
                status_code="error",
                status_message=f"Erreur lors du scan : {str(e)[:80]}"
            )
        finally:
            browser.close()

def reevaluate_deals_for_search(target_search_id=None):
    """Ré-évalue les annonces existantes en base avec la consigne actuelle et supprime celles devenues non-conformes."""
    global current_bot_status, current_bot_message
    log(f"Démarrage de la ré-évaluation des annonces existantes (search_id: {target_search_id or 'toutes'})...")
    cfg = load_config()
    searches_by_id = {s.get("id"): s for s in cfg.get("searches", [])}

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if target_search_id:
        c.execute("SELECT id, title, price, location, image_url, description, seller_name, seller_join_date, seller_year, seller_rating, search_id, search_name, search_query FROM deals WHERE search_id = ? AND COALESCE(is_deleted, 0) = 0 ORDER BY id DESC", (target_search_id,))
    else:
        c.execute("SELECT id, title, price, location, image_url, description, seller_name, seller_join_date, seller_year, seller_rating, search_id, search_name, search_query FROM deals WHERE COALESCE(is_deleted, 0) = 0 ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()

    total = len(rows)
    deleted = 0
    updated = 0
    log(f"Total annonces à ré-évaluer : {total}")

    for idx, r in enumerate(rows):
        item_id, title, price, location, img_url, desc, s_name, s_join, s_year, s_rating, s_id, s_name_cfg, s_query = r
        s_cfg = searches_by_id.get(s_id, {})
        instruction = s_cfg.get("instruction", "")

        msg = f"Ré-évaluation IA en cours ({idx+1}/{total}) : {title[:30]}..."
        update_deals_json(status_code="reevaluating", status_message=msg)

        analysis = evaluate_deal(
            title=title, price=price, location=location, image_url=img_url,
            instruction=instruction, search_name=s_name_cfg, search_query=s_query,
            seller_name=s_name, seller_join_date=s_join, seller_year=s_year, seller_rating=s_rating,
            description=desc
        )

        # Protection stricte : si l'API est indisponible (score == -1), conserver intacte pour réessai
        if analysis.get("score") == -1:
            log(f"  [{idx+1}/{total}] Re-évaluation reportée (IA indisponible) : conservation de {title[:35]}")
            time.sleep(0.5)
            continue

        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        if not analysis.get("is_match", True) or analysis.get("score", 0) <= 0:
            log(f"  [{idx+1}/{total}] Re-évaluation : rejet de {title[:35]} (non-conforme: {analysis.get('verdict')[:40]})")
            cur.execute("""
                UPDATE deals 
                SET score = 0, is_deleted = 1, verdict = ?, gemini_raw = ?
                WHERE id = ?
            """, (analysis.get("verdict", "Non conforme"), json.dumps(analysis, ensure_ascii=False), item_id))
            deleted += 1
        else:
            log(f"  [{idx+1}/{total}] Re-évaluation réussie : {title[:35]} -> Score {analysis.get('score')}/10")
            cur.execute("""
                UPDATE deals 
                SET score = ?, verdict = ?, estimated_specs = ?, market_comparison = ?, highlights = ?, gemini_raw = ?, search_instruction = ?
                WHERE id = ?
            """, (
                analysis.get("score", 5),
                analysis.get("verdict", "Avis"),
                analysis.get("estimated_specs", ""),
                analysis.get("market_comparison", ""),
                json.dumps(analysis.get("highlights", []), ensure_ascii=False),
                json.dumps(analysis, ensure_ascii=False),
                instruction,
                item_id
            ))
            updated += 1
        conn.commit()
        conn.close()

        # Rafraîchir deals.json tous les 5 items pour mise à jour visuelle en direct
        if (idx + 1) % 5 == 0 or (idx + 1) == total:
            update_deals_json()

        time.sleep(0.3)

    update_deals_json(status_code="idle", status_message="En veille. Prochain scan programmé dans 10 min...")
    log(f"Ré-évaluation terminée : {deleted} annonce(s) purgée(s), {updated} annonce(s) mise(s) à jour.")

# -----------------------------------------------------------------------------
# API HTTP REST INTERNE (Port BOT_PORT / 8088)
# Permet au Dashboard Nginx de configurer le rayon, les recherches et forcer un scan
# -----------------------------------------------------------------------------
class BotApiHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Ne pas polluer les logs avec chaque requête de télémétrie
        pass

    def send_json(self, status_code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path in ("", "/status", "/api/status"):
            cfg = load_config()
            self.send_json(200, {
                "bot_status": current_bot_status,
                "status_message": current_bot_message,
                "last_scan": last_scan_time,
                "searches": cfg.get("searches", [])
            })
        elif path in ("/config", "/api/config"):
            cfg = load_config()
            self.send_json(200, cfg)
        else:
            self.send_json(404, {"error": "Not Found"})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path in ("/config", "/api/config"):
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8")
                payload = json.loads(body)

                current_cfg = load_config()
                old_names = {
                    s.get("id"): s.get("name", "")
                    for s in current_cfg.get("searches", [])
                    if isinstance(s, dict)
                }

                # Mise à jour des recherches ou du rayon
                if "searches" in payload and isinstance(payload["searches"], list):
                    for s in payload["searches"]:
                        if isinstance(s, dict):
                            if "name" in s:
                                clean_name = str(s["name"]).strip()
                                if clean_name:
                                    s["name"] = clean_name
                                elif old_names.get(s.get("id")):
                                    s["name"] = old_names[s.get("id")]
                            s["min_price"] = normalize_price_bound(s.get("min_price"))
                            s["max_price"] = normalize_price_bound(s.get("max_price"))
                            if s["min_price"] is not None and s["max_price"] is not None and s["min_price"] > s["max_price"]:
                                s["min_price"], s["max_price"] = s["max_price"], s["min_price"]
                    current_cfg["searches"] = payload["searches"]
                # Mise à jour rapide des paramètres d'une recherche ciblée (par search_id ou la première par défaut)
                elif any(k in payload for k in ("name", "radius_km", "query", "city", "instruction", "min_price", "max_price")):
                    target_id = payload.get("search_id")
                    target_s = None
                    if target_id:
                        for s in current_cfg.get("searches", []):
                            if s.get("id") == target_id:
                                target_s = s
                                break
                    if not target_s and current_cfg.get("searches"):
                        target_s = current_cfg["searches"][0]

                    if target_s:
                        if "name" in payload:
                            clean_name = str(payload["name"]).strip()
                            if clean_name:
                                target_s["name"] = clean_name
                        if "radius_km" in payload: target_s["radius_km"] = max(5, min(250, int(payload["radius_km"])))
                        if "query" in payload: target_s["query"] = str(payload["query"]).strip()
                        if "city" in payload: target_s["city"] = str(payload["city"]).strip()
                        if "instruction" in payload: target_s["instruction"] = str(payload["instruction"]).strip()
                        if "min_price" in payload: target_s["min_price"] = normalize_price_bound(payload["min_price"])
                        if "max_price" in payload: target_s["max_price"] = normalize_price_bound(payload["max_price"])
                        if target_s.get("min_price") is not None and target_s.get("max_price") is not None and target_s["min_price"] > target_s["max_price"]:
                            target_s["min_price"], target_s["max_price"] = target_s["max_price"], target_s["min_price"]

                if "check_interval" in payload:
                    current_cfg["check_interval"] = int(payload["check_interval"])

                renamed = []
                for s in current_cfg.get("searches", []):
                    if isinstance(s, dict):
                        sid = s.get("id")
                        new_name = str(s.get("name", "")).strip()
                        if sid and new_name and old_names.get(sid) != new_name:
                            renamed.append((new_name, sid))
                if renamed:
                    conn = sqlite3.connect(DB_PATH)
                    for new_name, sid in renamed:
                        conn.execute("UPDATE deals SET search_name = ? WHERE search_id = ?", (new_name, sid))
                    conn.commit()
                    conn.close()

                save_config(current_cfg)
                if payload.get("skip_scan"):
                    log("Configuration (nom/ordre) mise à jour via l'API REST.")
                    update_deals_json()
                else:
                    log("Configuration mise à jour via l'API REST. Déclenchement d'un scan immédiat.")
                    update_deals_json(status_message="Paramètres et consignes mis à jour. Scan en cours...")
                    scan_trigger_event.set()

                self.send_json(200, {"success": True, "config": current_cfg})
            except Exception as e:
                log(f"Erreur POST /config : {e}")
                self.send_json(400, {"error": str(e)})

        elif path in ("/reevaluate", "/api/reevaluate", "/api/deals/reevaluate"):
            log("Ré-évaluation manuelle demandée via l'API REST.")
            threading.Thread(target=reevaluate_deals_for_search, daemon=True).start()
            self.send_json(200, {"success": True, "message": "Ré-évaluation en arrière-plan lancée"})

        elif path in ("/scan", "/api/scan"):
            log("Scan forcé demandé via l'API REST.")
            scan_trigger_event.set()
            self.send_json(200, {"success": True, "message": "Scan immédiat déclenché"})

        elif path in ("/notify/test", "/api/notify/test"):
            ok, info = send_ha_notification(
                title="💎 Test Deal Radar (8+/10)",
                message="Les notifications Home Assistant sont actives sur votre Pixel 8 Pro !",
                target_url="http://192.168.0.120/deals.html",
                tag="deal_radar_test",
            )
            status_code = 200 if ok else 400
            self.send_json(status_code, {"success": ok, "detail": info, "service": HA_NOTIFY_SERVICE, "min_score": HA_NOTIFY_MIN_SCORE})

        elif path in ("/delete", "/api/delete", "/api/deals/delete"):
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8")
                payload = json.loads(body)
                deal_id = payload.get("id")
                if not deal_id:
                    self.send_json(400, {"error": "Paramètre 'id' manquant"})
                    return

                conn = sqlite3.connect(DB_PATH)
                c = conn.cursor()
                c.execute("UPDATE deals SET is_deleted = 1 WHERE id = ?", (str(deal_id),))
                updated = c.rowcount
                conn.commit()
                conn.close()

                update_deals_json()
                log(f"Annonce {deal_id} masquée/effacée par l'utilisateur.")
                self.send_json(200, {"success": True, "deleted_id": deal_id, "updated": updated})
            except Exception as e:
                log(f"Erreur suppression annonce: {e}")
                self.send_json(500, {"error": str(e)})
        else:
            self.send_json(404, {"error": "Not Found"})

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        query_params = urllib.parse.parse_qs(parsed.query)

        deal_id = None
        if "id" in query_params:
            deal_id = query_params["id"][0]
        else:
            parts = path.split("/")
            if len(parts) >= 2 and parts[-2] in ("delete", "deals"):
                deal_id = parts[-1]

        if not deal_id:
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 0:
                    body = self.rfile.read(length).decode("utf-8")
                    payload = json.loads(body)
                    deal_id = payload.get("id")
            except Exception:
                pass

        if not deal_id:
            self.send_json(400, {"error": "Paramètre 'id' manquant"})
            return

        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("UPDATE deals SET is_deleted = 1 WHERE id = ?", (str(deal_id),))
            updated = c.rowcount
            conn.commit()
            conn.close()

            update_deals_json()
            log(f"Annonce {deal_id} supprimée via DELETE.")
            self.send_json(200, {"success": True, "deleted_id": deal_id, "updated": updated})
        except Exception as e:
            log(f"Erreur DELETE annonce: {e}")
            self.send_json(500, {"error": str(e)})

def run_api_server():
    server = HTTPServer(("0.0.0.0", BOT_PORT), BotApiHandler)
    log(f"API HTTP interne du bot active sur le port {BOT_PORT}")
    server.serve_forever()

def main():
    log("Démarrage du bot Facebook Marketplace // Radar de Deals Aperture")
    init_db()
    load_config()

    # Lancement du serveur API HTTP en tâche de fond
    api_thread = threading.Thread(target=run_api_server, daemon=True)
    api_thread.start()

    # Initialisation immédiate de deals.json avec les démos si absent
    update_deals_json(
        status_code="active",
        status_message="Initialisation du bot de surveillance..."
    )

    while True:
        try:
            scrape_marketplace()
        except Exception as e:
            log(f"Erreur boucle principale: {e}")

        cfg = load_config()
        interval = cfg.get("check_interval", CHECK_INTERVAL)
        sleep_sec = interval + random.randint(-15, 15)
        log(f"En veille. Prochain scan programmé dans {sleep_sec // 60} min ({sleep_sec}s)...")

        # Attente interruptible par l'API REST si l'utilisateur change le rayon ou clique sur 'Scanner'
        triggered = scan_trigger_event.wait(timeout=max(30, sleep_sec))
        if triggered:
            log("Signal de scan immédiat reçu !")
            scan_trigger_event.clear()

if __name__ == "__main__":
    main()
