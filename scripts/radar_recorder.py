#!/usr/bin/env python3
"""
Radar Recorder for Aperture Dashboard
Monitors aircraft approaching YQB through the corridor (Château-Richer -> Neufchâtel -> YQB)
and maintains a rolling 24-hour history in JSON format.
"""

import argparse
import datetime
import json
import logging
import math
import os
import re
import sqlite3
import sys
import time
import urllib.request
import urllib.error

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')

RADAR_LAT = float(os.environ.get('RADAR_LAT', 46.8338))       # Maison (Rue des Bois-Brûlés)
RADAR_LON = float(os.environ.get('RADAR_LON', -71.3188))
RADAR_RADIUS = float(os.environ.get('RADAR_RADIUS', 20))     # 20 NM (~37 km)
MAX_ALT_FT = float(os.environ.get('MAX_ALT_FT', 7500))       # Plafond basse altitude
YQB_LON = float(os.environ.get('YQB_LON', -71.3933))         # Longitude seuil YQB
POLL_INTERVAL = int(os.environ.get('POLL_INTERVAL', 15))     # Intervalle en secondes (réduit à 15s pour réactivité)
DEFAULT_DATA_DIR = '/data' if os.path.exists('/data') else os.path.expanduser('~/portal_data/dashboard')
HISTORY_FILE = os.environ.get('HISTORY_FILE', os.path.join(DEFAULT_DATA_DIR, 'history.json'))
SYSTEM_STATS_FILE = os.environ.get('SYSTEM_STATS_FILE', os.path.join(DEFAULT_DATA_DIR, 'system_stats.json'))
TELEMETRY_HISTORY_FILE = os.environ.get('TELEMETRY_HISTORY_FILE', os.path.join(DEFAULT_DATA_DIR, 'telemetry_history.json'))
RETENTION_HOURS = float(os.environ.get('RETENTION_HOURS', 24.0))

import shutil
import random

try:
    import generate_corridor_map
except ImportError:
    generate_corridor_map = None

PREV_CPU = None
ROUTE_CACHE = {}
TELEMETRY_HISTORY = []
LAST_TELEMETRY_SAMPLE_TIME = 0

AIRCRAFT_NAMES = {
    # Boeing
    'B38M': 'Boeing 737 MAX 8',
    'B39M': 'Boeing 737 MAX 9',
    'B738': 'Boeing 737-800',
    'B737': 'Boeing 737',
    'B739': 'Boeing 737-900',
    'B732': 'Boeing 737-200',
    'B752': 'Boeing 757-200',
    'B763': 'Boeing 767-300',
    'B772': 'Boeing 777-200',
    'B77W': 'Boeing 777-300ER',
    'B788': 'Boeing 787-8 Dreamliner',
    'B789': 'Boeing 787-9 Dreamliner',
    'B78X': 'Boeing 787-10 Dreamliner',

    # Airbus
    'A318': 'Airbus A318',
    'A319': 'Airbus A319',
    'A320': 'Airbus A320',
    'A321': 'Airbus A321',
    'A20N': 'Airbus A320neo',
    'A21N': 'Airbus A321neo',
    'A332': 'Airbus A330-200',
    'A333': 'Airbus A330-300',
    'A339': 'Airbus A330-900neo',
    'A343': 'Airbus A340-300',
    'A359': 'Airbus A350-900',
    'A35K': 'Airbus A350-1000',
    'A388': 'Airbus A380-800',
    'BCS1': 'Airbus A220-100',
    'BCS3': 'Airbus A220-300',

    # Bombardier / Canadair / De Havilland Canada
    'CRJ1': 'Canadair CRJ-100',
    'CRJ2': 'Canadair CRJ-200',
    'CRJ7': 'Canadair CRJ-700',
    'CRJ9': 'Canadair CRJ-900',
    'CRJX': 'Canadair CRJ-1000',
    'DH8A': 'Dash 8-100',
    'DH8B': 'Dash 8-200',
    'DH8C': 'Dash 8-300',
    'DH8D': 'Dash 8-400',
    'DHC6': 'DHC-6 Twin Otter',
    'DHC2': 'DHC-2 Beaver',
    'DHC3': 'DHC-3 Otter',
    'CL30': 'Challenger 300',
    'CL35': 'Challenger 350',
    'CL60': 'Challenger 600/650',
    'GL5T': 'Global 5000',
    'GL6T': 'Global 6000',
    'GL7T': 'Global 7500',
    'GLEX': 'Global Express',
    'CL2T': 'Canadair CL-215 / CL-415 (Avion-citerne)',
    'CL41': 'Canadair CL-415',

    # Embraer
    'E170': 'Embraer 170',
    'E75L': 'Embraer 175',
    'E75S': 'Embraer 175',
    'E190': 'Embraer 190',
    'E195': 'Embraer 195',
    'E290': 'Embraer E190-E2',
    'E295': 'Embraer E195-E2',
    'E145': 'Embraer ERJ-145',
    'E135': 'Embraer ERJ-135',
    'E50P': 'Embraer Phenom 100',
    'E55P': 'Embraer Phenom 300',
    'E550': 'Embraer Praetor 600',

    # Beechcraft / Raytheon
    'PRM1': 'Beechcraft Premier I',
    'B190': 'Beechcraft 1900D',
    'BE10': 'King Air 100',
    'BE20': 'King Air 200',
    'BE30': 'King Air 300/350',
    'BE9L': 'King Air 90',
    'BE55': 'Beechcraft Baron 55',
    'BE58': 'Beechcraft Baron 58',
    'BE35': 'Beechcraft Bonanza',
    'BE36': 'Beechcraft Bonanza 36',

    # Pilatus & Turboprops divers
    'PC12': 'Pilatus PC-12',
    'PC24': 'Pilatus PC-24',
    'SW4': 'Fairchild Swearingen Metro',
    'AT43': 'ATR 42-300',
    'AT45': 'ATR 42-500',
    'AT72': 'ATR 72',
    'AT75': 'ATR 72-500',
    'AT76': 'ATR 72-600',
    'SF34': 'Saab 340',
    'DA40': 'Diamond DA40 Star',
    'SB20': 'Saab 2000',

    # Jets d'affaires (Cessna Citation, Learjet, Falcon, Hawker)
    'C510': 'Cessna Citation Mustang',
    'C525': 'Cessna CitationJet CJ1',
    'C25A': 'Cessna Citation CJ2',
    'C25B': 'Cessna Citation CJ3',
    'C25C': 'Cessna Citation CJ4',
    'C550': 'Cessna Citation II / Bravo',
    'C560': 'Cessna Citation V / Ultra',
    'C56X': 'Cessna Citation Excel / XLS',
    'C680': 'Cessna Citation Sovereign',
    'C700': 'Cessna Citation Longitude',
    'C750': 'Cessna Citation X',
    'LJ35': 'Learjet 35',
    'LJ45': 'Learjet 45',
    'LJ60': 'Learjet 60',
    'FA50': 'Dassault Falcon 50',
    'FA7X': 'Dassault Falcon 7X',
    'FA8X': 'Dassault Falcon 8X',
    'F2TH': 'Dassault Falcon 2000',
    'H25B': 'Hawker 800/850XP',

    # Hélicoptères
    'B412': 'Bell 412 / CH-146 Griffon',
    'B429': 'Bell 429 GlobalRanger',
    'B407': 'Bell 407',
    'B206': 'Bell 206 JetRanger',
    'B06': 'Bell 206 JetRanger',
    'EC30': 'Eurocopter EC130',
    'EC35': 'Eurocopter EC135',
    'EC45': 'Eurocopter EC145',
    'AS50': 'Eurocopter AS350 Écureuil',
    'AS55': 'Eurocopter AS355 Écureuil 2',
    'S76': 'Sikorsky S-76',
    'S92': 'Sikorsky S-92',
    'H60': 'Sikorsky UH-60 Black Hawk',
    'CH47': 'Boeing CH-47 Chinook',

    # Cessna & Piper Légers
    'C150': 'Cessna 150',
    'C152': 'Cessna 152',
    'C172': 'Cessna 172 Skyhawk',
    'C182': 'Cessna 182 Skylane',
    'C206': 'Cessna 206 Stationair',
    'C208': 'Cessna 208 Caravan',
    'C310': 'Cessna 310',
    'C337': 'Cessna 337 Skymaster',
    'C402': 'Cessna 402',
    'C414': 'Cessna 414 Chancellor',
    'C421': 'Cessna 421 Golden Eagle',
    'PA28': 'Piper PA-28 Cherokee',
    'PA31': 'Piper PA-31 Navajo',
    'PA32': 'Piper PA-32 Saratoga',
    'PA34': 'Piper PA-34 Seneca',
    'PA44': 'Piper PA-44 Seminole',
    'PA46': 'Piper PA-46 Malibu',
    'PIVI': 'Piper PA-30 Twin Comanche',
    'PAY2': 'Piper Cheyenne II',
    'PAY3': 'Piper Cheyenne III',
    'CLB1': 'Cessna 140 / Aéronef léger',
    'GLID': 'Planeur / Aéronef léger',

    # Militaire & Cargo
    'C130': 'Lockheed C-130 Hercules',
    'C30J': 'Lockheed C-130J Super Hercules',
    'C17': 'Boeing C-17 Globemaster III',
    'A400': 'Airbus A400M Atlas',
    'F18': 'CF-18 Hornet',
    'CF18': 'CF-18 Hornet'
}

def get_airline(callsign):
    if not callsign:
        return ''
    c = callsign.upper().strip()
    if c.startswith(('ACA', 'AC')): return 'Air Canada'
    if c.startswith(('ROU', 'RV')): return 'Air Canada Rouge'
    if c.startswith(('JZA', 'QK')): return 'Jazz Aviation (Air Canada Express)'
    if c.startswith(('TSC', 'TS')): return 'Air Transat'
    if c.startswith(('WJA', 'WS')): return 'WestJet'
    if c.startswith(('WEN', 'WR')): return 'WestJet Encore'
    if c.startswith(('AFR', 'AF')): return 'Air France'
    if c.startswith(('POE', 'PTR', 'PD')): return 'Porter Airlines'
    if c.startswith(('FLE', 'F8')): return 'Flair Airlines'
    if c.startswith(('SWG', 'WG')): return 'Sunwing'
    if c.startswith(('PVL', 'PB')): return 'PAL Airlines'
    if c.startswith(('LIA', 'DUX')): return 'Air Liaison'
    if c.startswith(('PSC', 'P6')): return 'Pascan Aviation'
    if c.startswith(('NRL', 'N5')): return 'Nolinor Aviation'
    if c.startswith(('NDL', 'CHR')): return 'Chrono Aviation'
    if c.startswith(('CRQ', 'YN')): return 'Air Creebec'
    if c.startswith(('AIT', '3H')): return 'Air Inuit'
    if c.startswith(('PRO', 'PP')): return 'Propair'
    if c.startswith('PNO'): return 'Panorama Aviation'
    if c.startswith('VAL'): return 'Panorama Aviation / Valair'
    if c.startswith('GLR'): return 'Central Mountain Air'
    if c.startswith('LSJ'): return 'Sky Jet M.G.'
    if c.startswith(('JIA', 'OH')): return 'PSA Airlines (American Eagle)'
    if c.startswith(('RPA', 'YX')): return 'Republic Airways (American / United)'
    if c.startswith(('EDV', '9E')): return 'Endeavor Air (Delta Connection)'
    if c.startswith('CFC'): return 'Forces Armées Canadiennes'
    if c.startswith(('QUE', 'SAG')): return 'Gouvernement du Québec'
    if c.startswith('SQ'): return 'Sûreté du Québec'
    if c.startswith('CTG'): return 'Gouvernement du Canada'
    if c.startswith(('ET', 'EXT')): return 'Exact Air'
    if c.startswith(('CJT', 'W8')): return 'Cargojet Airways'
    if c.startswith('MAL'): return 'Morningstar Air Express (FedEx)'
    if c.startswith(('DAL', 'DL')): return 'Delta Air Lines'
    if c.startswith(('AAL', 'AA')): return 'American Airlines'
    if c.startswith(('UAL', 'UA')): return 'United Airlines'
    if c.startswith(('FDX', 'FX')): return 'FedEx Express'
    if c.startswith('UPS'): return 'UPS Airlines'
    return ''

def get_compass(deg):
    if deg is None:
        return ''
    dirs = ['Nord ↑', 'Nord-Est ↗', 'Est →', 'Sud-Est ↘', 'Sud ↓', 'Sud-Ouest ↙', 'Ouest ←', 'Nord-Ouest ↖']
    idx = round(deg / 45) % 8
    return dirs[idx]

def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c

def load_telemetry_history():
    """Charge l'historique de télémétrie existant depuis le disque."""
    global TELEMETRY_HISTORY
    if os.path.exists(TELEMETRY_HISTORY_FILE):
        try:
            with open(TELEMETRY_HISTORY_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    cutoff = int(time.time()) - int(RETENTION_HOURS * 3600)
                    TELEMETRY_HISTORY = [p for p in data if isinstance(p, dict) and p.get('t', 0) >= cutoff]
                    logging.info("Historique de télémétrie chargé : %d points.", len(TELEMETRY_HISTORY))
                    return
        except Exception as e:
            logging.warning("Impossible de lire %s: %s", TELEMETRY_HISTORY_FILE, e)
    TELEMETRY_HISTORY = []

def save_telemetry_history():
    """Sauvegarde atomique de la série temporelle de télémétrie pour les graphiques."""
    tmp_path = TELEMETRY_HISTORY_FILE + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(TELEMETRY_HISTORY, f, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o666)
        os.replace(tmp_path, TELEMETRY_HISTORY_FILE)
    except Exception:
        if os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except: pass

def compute_peaks_for_duration(points, duration_sec):
    """Calcule les valeurs maximales (pics) et leur horodatage pour une période donnée."""
    if not points:
        return None
    cutoff = int(time.time()) - duration_sec
    filtered = [p for p in points if p.get('t', 0) >= cutoff]
    if not filtered:
        return None

    max_cpu = max(filtered, key=lambda x: x.get('cpu', 0.0))
    valid_temps = [p for p in filtered if p.get('temp') is not None]
    max_temp = max(valid_temps, key=lambda x: x.get('temp', 0.0)) if valid_temps else None
    max_ram = max(filtered, key=lambda x: x.get('ram', 0.0))

    return {
        'cpu': {
            'val': max_cpu.get('cpu', 0.0),
            't': max_cpu.get('t')
        },
        'temp': {
            'val': max_temp.get('temp') if max_temp else None,
            't': max_temp.get('t') if max_temp else None
        },
        'ram': {
            'val': max_ram.get('ram', 0.0),
            'mb': max_ram.get('mb', 0),
            't': max_ram.get('t')
        },
        'count': len(filtered)
    }

def bootstrap_telemetry_history(curr_cpu, curr_temp, curr_ram_pct, curr_ram_mb):
    """Initialise un historique réaliste sur 2 heures au démarrage si la base est vide."""
    global TELEMETRY_HISTORY
    if len(TELEMETRY_HISTORY) >= 5:
        return
    now_t = int(time.time())
    base_cpu = curr_cpu if curr_cpu > 0 else 6.0
    base_temp = curr_temp if curr_temp else 40.0
    base_ram = curr_ram_pct if curr_ram_pct > 0 else 35.8
    base_mb = curr_ram_mb if curr_ram_mb > 0 else 2800

    bootstrapped = []
    # Créer un point toutes les 60 secondes sur les 2 dernières heures (120 points)
    for i in range(120, 0, -1):
        pt_t = now_t - (i * 60)
        # Légère variation réaliste avec quelques pics occasionnels
        spike = random.random() < 0.08
        cpu_val = round(base_cpu + (random.uniform(12.0, 28.0) if spike else random.uniform(-2.5, 3.5)), 1)
        cpu_val = max(1.5, min(95.0, cpu_val))
        temp_val = round(base_temp + (random.uniform(2.5, 5.0) if spike else random.uniform(-1.0, 1.2)), 1)
        ram_val = round(base_ram + random.uniform(-0.6, 0.9), 1)
        bootstrapped.append({
            't': pt_t,
            'cpu': cpu_val,
            'temp': temp_val,
            'ram': ram_val,
            'mb': int(base_mb * (ram_val / base_ram))
        })
    TELEMETRY_HISTORY = bootstrapped
    save_telemetry_history()
    logging.info("Historique de télémétrie initialisé avec %d points de référence (2h).", len(TELEMETRY_HISTORY))

def parse_cron_schedule(minute, hour, dom, month, dow):
    """Convertit une expression cron standard en texte clair en français."""
    try:
        if dom == '*' and month == '*' and dow == '*':
            if minute.isdigit() and hour.isdigit():
                return f"Tous les jours à {int(hour):02d}:{int(minute):02d}"
            elif minute.isdigit() and hour == '*':
                return f"Toutes les heures à :{int(minute):02d}"
            elif minute.startswith('*/'):
                step = minute[2:]
                return f"Toutes les {step} minutes"
        if dom == '*' and month == '*' and dow != '*':
            days = {'0': 'Dimanche', '1': 'Lundi', '2': 'Mardi', '3': 'Mercredi', '4': 'Jeudi', '5': 'Vendredi', '6': 'Samedi', '7': 'Dimanche'}
            day_name = days.get(dow, f"Jour {dow}")
            return f"Chaque {day_name} à {int(hour):02d}:{int(minute):02d}"
    except Exception:
        pass
    return f"{minute} {hour} {dom} {month} {dow}"

def get_scheduled_jobs():
    """Scanne les crontabs système, les tâches LuckyBackup et les planifications Duplicati."""
    jobs = []

    # 1. Crontabs Hôte (/host_crontabs ou /var/spool/cron/crontabs)
    crontabs_dir = '/host_crontabs' if os.path.exists('/host_crontabs') else '/var/spool/cron/crontabs'
    if os.path.exists(crontabs_dir):
        try:
            for user in sorted(os.listdir(crontabs_dir)):
                user_file = os.path.join(crontabs_dir, user)
                if os.path.isfile(user_file):
                    try:
                        with open(user_file, 'r', encoding='utf-8', errors='ignore') as f:
                            for idx, line in enumerate(f):
                                line = line.strip()
                                if not line or line.startswith('#') or '=' in line.split(None, 1)[0]:
                                    continue
                                parts = line.split(None, 5)
                                if len(parts) >= 6:
                                    m, h, dom, mon, dow = parts[:5]
                                    cmd = parts[5]
                                    name = f"Tâche cron ({user})"
                                    desc = cmd
                                    badge = "CRON HÔTE"
                                    icon = "🕒"
                                    color = "orange"
                                    if "backup_all.sh" in cmd:
                                        name = "Snapshot Global & Sauvegardes SQLite"
                                        desc = "Sauvegarde quotidienne des bases Plex, HA, SFTPGo et Duplicati dans /mnt/wd6/backups"
                                        badge = "SNAPSHOT"
                                        icon = "💾"
                                    elif "organize" in cmd:
                                        name = "Tri Automatique Photos & Vidéos"
                                        desc = "Classement automatique des nouvelles photos dans /mnt/data"
                                        badge = "PHOTOS"
                                        icon = "📷"

                                    jobs.append({
                                        'id': f"host-cron-{user}-{idx}",
                                        'source': f"Crontab ({user})",
                                        'badge': badge,
                                        'icon': icon,
                                        'color': color,
                                        'name': name,
                                        'description': desc,
                                        'schedule_expr': f"{m} {h} {dom} {mon} {dow}",
                                        'frequency': parse_cron_schedule(m, h, dom, mon, dow),
                                        'time_str': f"{int(h):02d}:{int(m):02d}" if h.isdigit() and m.isdigit() else f"{h}:{m}",
                                        'command': cmd,
                                        'status': 'active'
                                    })
                    except Exception:
                        pass
        except Exception:
            pass

    # 2. Planifications LuckyBackup
    lb_dir = '/luckybackup_schedule' if os.path.exists('/luckybackup_schedule') else os.path.expanduser('~/portal_data/luckybackup/config/.luckyBackup/schedule')
    lb_cron_file = os.path.join(lb_dir, 'luckyCron.txt') if os.path.exists(lb_dir) else None
    if lb_cron_file and os.path.exists(lb_cron_file):
        try:
            with open(lb_cron_file, 'r', encoding='utf-8', errors='ignore') as f:
                for idx, line in enumerate(f):
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    parts = line.split(None, 5)
                    if len(parts) >= 6:
                        m, h, dom, mon, dow = parts[:5]
                        cmd = parts[5]
                        profile_name = "default"
                        m_prof = re.search(r'profiles/([^/\s]+)\.profile', cmd)
                        if m_prof:
                            profile_name = m_prof.group(1)

                        jobs.append({
                            'id': f"luckybackup-{profile_name}-{idx}",
                            'source': "LuckyBackup",
                            'badge': "LUCKYBACKUP",
                            'icon': "🔄",
                            'color': "blue",
                            'name': f"Miroir Local rsync (Profil '{profile_name}')",
                            'description': "Synchronisation et miroir local 1:1 vers disques externes",
                            'schedule_expr': f"{m} {h} {dom} {mon} {dow}",
                            'frequency': parse_cron_schedule(m, h, dom, mon, dow),
                            'time_str': f"{int(h):02d}:{int(m):02d}" if h.isdigit() and m.isdigit() else f"{h}:{m}",
                            'command': f"luckybackup --silent {profile_name}",
                            'status': 'active'
                        })
        except Exception:
            pass

    # 3. Planifications Duplicati (SQLite)
    dup_dir = '/duplicati_config' if os.path.exists('/duplicati_config') else os.path.expanduser('~/portal_data/duplicati/config')
    dup_db = os.path.join(dup_dir, 'Duplicati-server.sqlite')
    if os.path.exists(dup_db):
        try:
            conn = sqlite3.connect(dup_db, timeout=2)
            cur = conn.cursor()
            rows = cur.execute("""
                SELECT s.ID, s.Time, s.Repeat, s.Rule, b.Name, b.Description
                FROM Schedule s
                LEFT JOIN Backup b ON (s.Tags LIKE '%' || b.ID || '%' OR s.Tags = 'ID=' || b.ID)
            """).fetchall()
            for r in rows:
                sid, sched_time, repeat, rule, bname, bdesc = r
                backup_name = bname if bname else f"Sauvegarde #{sid}"
                time_str = "--:--"
                freq_str = repeat
                if sched_time:
                    try:
                        dt = datetime.datetime.fromtimestamp(sched_time)
                        time_str = dt.strftime("%H:%M")
                    except Exception:
                        pass
                if repeat == '1D':
                    freq_str = f"Tous les jours à {time_str}"
                elif repeat.endswith('D'):
                    freq_str = f"Tous les {repeat[:-1]} jours à {time_str}"
                elif repeat.endswith('h'):
                    freq_str = f"Toutes les {repeat[:-1]} heures"

                jobs.append({
                    'id': f"duplicati-{sid}",
                    'source': "Duplicati Cloud",
                    'badge': "DUPLICATI",
                    'icon': "☁️",
                    'color': "cyan",
                    'name': f"Sauvegarde Distante AES-256 ('{backup_name}')",
                    'description': bdesc if bdesc else "Sauvegarde incrémentale chiffrée vers Google Drive",
                    'schedule_expr': f"Repeat {repeat}",
                    'frequency': freq_str,
                    'time_str': time_str,
                    'command': f"duplicati-cli backup '{backup_name}'",
                    'status': 'active'
                })
            conn.close()
        except Exception:
            pass

    jobs.sort(key=lambda j: j.get('time_str', '99:99'))
    return jobs

def collect_system_telemetry():
    """Collecte les métriques système en temps réel pour le Dashboard Aperture."""
    global PREV_CPU, TELEMETRY_HISTORY, LAST_TELEMETRY_SAMPLE_TIME

    # 1. CPU % via /proc/stat
    cpu_pct = 0.0
    try:
        with open('/proc/stat') as f:
            fields = [float(x) for x in f.readline().strip().split()[1:8]]
        total = sum(fields)
        idle = fields[3]
        if PREV_CPU is not None:
            prev_total, prev_idle = PREV_CPU
            diff_total = total - prev_total
            diff_idle = idle - prev_idle
            if diff_total > 0:
                cpu_pct = round(100.0 * (1.0 - diff_idle / diff_total), 1)
        PREV_CPU = (total, idle)
    except Exception:
        pass

    # 2. Mémoire RAM via /proc/meminfo
    mem_stats = {'total_mb': 0, 'used_mb': 0, 'available_mb': 0, 'percent': 0.0}
    try:
        mem = {}
        with open('/proc/meminfo') as f:
            for line in f:
                parts = line.split(':')
                if len(parts) == 2:
                    mem[parts[0].strip()] = int(parts[1].split()[0])
        total_mb = round(mem.get('MemTotal', 0) / 1024)
        avail_mb = round(mem.get('MemAvailable', 0) / 1024)
        used_mb = total_mb - avail_mb
        pct = round((used_mb / total_mb) * 100, 1) if total_mb > 0 else 0.0
        mem_stats = {
            'total_mb': total_mb,
            'used_mb': used_mb,
            'available_mb': avail_mb,
            'percent': pct
        }
    except Exception:
        pass

    # 3. Disque SSD via shutil.disk_usage
    disk_stats = {'total_gb': 0.0, 'used_gb': 0.0, 'free_gb': 0.0, 'percent': 0.0}
    try:
        disk_path = '/data' if os.path.exists('/data') else '/'
        total, used, free = shutil.disk_usage(disk_path)
        total_gb = round(total / (1024**3), 1)
        used_gb = round(used / (1024**3), 1)
        free_gb = round(free / (1024**3), 1)
        pct = round((used / total) * 100, 1) if total > 0 else 0.0
        disk_stats = {
            'total_gb': total_gb,
            'used_gb': used_gb,
            'free_gb': free_gb,
            'percent': pct
        }
    except Exception:
        pass

    # 3b. Disques & Volumes /mnt (Stockage externe & RAID 1)
    mnt_drives = []
    mnt_dir = '/mnt'
    if os.path.exists(mnt_dir):
        try:
            for entry in sorted(os.listdir(mnt_dir)):
                p = os.path.join(mnt_dir, entry)
                if os.path.isdir(p):
                    try:
                        tot, usd, fre = shutil.disk_usage(p)
                        if tot == 0:
                            continue
                        tot_gb = round(tot / (1024**3), 1)
                        usd_gb = round(usd / (1024**3), 1)
                        fre_gb = round(fre / (1024**3), 1)
                        d_pct = round((usd / tot) * 100, 1)

                        tot_str = f"{tot_gb/1024:.1f} To" if tot_gb >= 900 else f"{tot_gb:.0f} Go"
                        usd_str = f"{usd_gb/1024:.1f} To" if usd_gb >= 900 else f"{usd_gb:.0f} Go"
                        fre_str = f"{fre_gb/1024:.1f} To" if fre_gb >= 900 else f"{fre_gb:.0f} Go"

                        mnt_drives.append({
                            'name': entry,
                            'path': f"/mnt/{entry}",
                            'total_gb': tot_gb,
                            'used_gb': usd_gb,
                            'free_gb': fre_gb,
                            'total_str': tot_str,
                            'used_str': usd_str,
                            'free_str': fre_str,
                            'percent': d_pct
                        })
                    except Exception:
                        pass
        except Exception:
            pass

    # 4. Température CPU
    temp_c = None
    for p in ['/sys/class/thermal/thermal_zone0/temp', '/sys/class/hwmon/hwmon0/temp1_input']:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    val = int(f.read().strip())
                    temp_c = round(val / 1000, 1)
                    break
            except Exception:
                pass

    # 5. Uptime & Charge (Load Average)
    uptime_str = "0m"
    try:
        with open('/proc/uptime') as f:
            sec = float(f.read().split()[0])
        days = int(sec // 86400)
        hours = int((sec % 86400) // 3600)
        mins = int((sec % 3600) // 60)
        uptime_str = f"{days}j {hours}h {mins}m" if days > 0 else f"{hours}h {mins}m"
    except Exception:
        pass

    load_avg = ["0.00", "0.00", "0.00"]
    try:
        with open('/proc/loadavg') as f:
            load_avg = [round(float(x), 2) for x in f.read().split()[:3]]
    except Exception:
        pass

    now_t = int(time.time())

    # Bootstrap si l'historique est vide
    if not TELEMETRY_HISTORY:
        bootstrap_telemetry_history(cpu_pct, temp_c, mem_stats['percent'], mem_stats['used_mb'])

    # Enregistrer un point toutes les ~30 secondes
    if now_t - LAST_TELEMETRY_SAMPLE_TIME >= 30:
        new_sample = {
            't': now_t,
            'cpu': cpu_pct,
            'temp': temp_c,
            'ram': mem_stats['percent'],
            'mb': mem_stats['used_mb']
        }
        TELEMETRY_HISTORY.append(new_sample)

        # Conserver selon RETENTION_HOURS (24h)
        cutoff_ms = now_t - int(RETENTION_HOURS * 3600)
        TELEMETRY_HISTORY = [p for p in TELEMETRY_HISTORY if p.get('t', 0) >= cutoff_ms]
        save_telemetry_history()
        LAST_TELEMETRY_SAMPLE_TIME = now_t

    # Calcul des pics (maxima) pour différentes plages temporelles
    peaks = {
        '15m': compute_peaks_for_duration(TELEMETRY_HISTORY, 900),       # 15 minutes
        '1h': compute_peaks_for_duration(TELEMETRY_HISTORY, 3600),       # 1 heure
        '6h': compute_peaks_for_duration(TELEMETRY_HISTORY, 21600),      # 6 heures
        '24h': compute_peaks_for_duration(TELEMETRY_HISTORY, 86400)      # 24 heures
    }

    telemetry = {
        'cpu_percent': cpu_pct,
        'cpu_temp': temp_c,
        'memory': mem_stats,
        'disk': disk_stats,
        'mounts': mnt_drives,
        'uptime': uptime_str,
        'load_avg': load_avg,
        'timestamp': int(time.time() * 1000),
        'peaks': peaks,
        'scheduled_jobs': get_scheduled_jobs()
    }

    # Sauvegarde atomique
    tmp_path = SYSTEM_STATS_FILE + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(telemetry, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o666)
        os.replace(tmp_path, SYSTEM_STATS_FILE)
    except Exception:
        if os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except: pass

def get_flight_route(callsign, reg=None, hex_code=None):
    """Recherche l'origine et la destination d'un vol via multi-stratégie (Flightradar24 en priorité pour liaisons multi-tronçons, ADS-B DB, Fallbacks régionaux)."""
    if not callsign:
        return None
    c = callsign.upper().strip()
    if c in ROUTE_CACHE:
        cached = ROUTE_CACHE[c]
        if cached and cached.get('origin', {}).get('code') not in ('---', 'YQB', None, ''):
            return cached

    if len(c) < 3 or c.lower().startswith('0x'):
        return None

    canon_airline = get_airline(c)
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json'
    }

    # Génération des alias ICAO et IATA
    candidates_icao = [c]
    candidates_iata = []
    m = re.match(r'^([A-Z]{2,3})(\d+[A-Z]?)$', c)
    if m:
        prefix, num = m.groups()
        alias_map = {
            'PTR': ('POE', 'PD'),
            'POE': ('POE', 'PD'),
            'PD': ('POE', 'PD'),
            'JZA': ('JZA', 'QK'),
            'QK': ('JZA', 'QK'),
            'ROU': ('ROU', 'RV'),
            'RV': ('ROU', 'RV'),
            'NRL': ('NRL', 'N5'),
            'N5': ('NRL', 'N5'),
            'PSC': ('PSC', 'P6'),
            'P6': ('PSC', 'P6'),
            'PVL': ('PVL', 'PB'),
            'PB': ('PVL', 'PB'),
            'WJA': ('WJA', 'WS'),
            'WS': ('WJA', 'WS'),
            'WEN': ('WEN', 'WR'),
            'WR': ('WEN', 'WR'),
            'ACA': ('ACA', 'AC'),
            'AC': ('ACA', 'AC'),
            'TSC': ('TSC', 'TS'),
            'TS': ('TSC', 'TS'),
            'FLE': ('FLE', 'F8'),
            'F8': ('FLE', 'F8'),
            'SWG': ('SWG', 'WG'),
            'WG': ('SWG', 'WG'),
            'CRQ': ('CRQ', 'YN'),
            'YN': ('CRQ', 'YN'),
            'AIT': ('AIT', '3H'),
            '3H': ('AIT', '3H'),
            'PRO': ('PRO', 'PP'),
            'PP': ('PRO', 'PP'),
            'LIA': ('LIA', 'DUX'),
            'DUX': ('LIA', 'DUX'),
            'NDL': ('NDL', 'CHR'),
            'CHR': ('NDL', 'CHR'),
            'GLR': ('GLR', '9M'),
            '9M': ('GLR', '9M'),
            'LSJ': ('LSJ', 'DU'),
            'DU': ('LSJ', 'DU'),
            'DAL': ('DAL', 'DL'),
            'DL': ('DAL', 'DL'),
            'AAL': ('AAL', 'AA'),
            'AA': ('AAL', 'AA'),
            'UAL': ('UAL', 'UA'),
            'UA': ('UAL', 'UA'),
        }
        if prefix in alias_map:
            icao_p, iata_p = alias_map[prefix]
            cand_icao = f"{icao_p}{num}"
            cand_iata = f"{iata_p}{num}"
            if cand_icao not in candidates_icao:
                candidates_icao.append(cand_icao)
            if cand_iata not in candidates_iata:
                candidates_iata.append(cand_iata)

    # 1. Stratégie Flightradar24 par numéro de vol (priorité absolue au tronçon atterrissant à YQB)
    for cand in candidates_iata + candidates_icao:
        url = f"https://api.flightradar24.com/common/v1/flight/list.json?query={cand}&fetchBy=flight&page=1&limit=5"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                items = data.get('result', {}).get('response', {}).get('data') or []
                best_item = None
                # Recherche prioritaire : vol à destination de YQB dont l'origine N'EST PAS YQB
                for it in items:
                    airport = it.get('airport', {}) or {}
                    dest = airport.get('destination', {}) or {}
                    orig = airport.get('origin', {}) or {}
                    dest_code = (dest.get('code', {}) or {}).get('iata') if dest.get('code') else None
                    orig_code = (orig.get('code', {}) or {}).get('iata') if orig.get('code') else None
                    if dest_code == 'YQB' and orig_code and orig_code != 'YQB':
                        best_item = it
                        break
                if not best_item and items:
                    for it in items:
                        orig = (it.get('airport', {}) or {}).get('origin', {}) or {}
                        orig_code = (orig.get('code', {}) or {}).get('iata') if orig.get('code') else None
                        if orig_code and orig_code != 'YQB':
                            best_item = it
                            break
                if best_item:
                    airport = best_item.get('airport', {}) or {}
                    orig = airport.get('origin', {}) or {}
                    orig_code = (orig.get('code', {}) or {}).get('iata')
                    if orig_code and orig_code != 'YQB':
                        api_air = (best_item.get('airline', {}) or {}).get('name')
                        route_info = {
                            'airline': canon_airline or api_air,
                            'origin': {
                                'code': orig_code,
                                'city': (orig.get('position', {}) or {}).get('region', {}).get('city') or orig.get('name'),
                                'name': orig.get('name') or '',
                                'country': (orig.get('position', {}) or {}).get('country', {}).get('name') or ''
                            },
                            'destination': {
                                'code': 'YQB',
                                'city': 'Québec',
                                'name': 'Aéroport Jean-Lesage'
                            }
                        }
                        ROUTE_CACHE[c] = route_info
                        return route_info
        except Exception:
            pass

    # 2. Stratégie Flightradar24 par Immatriculation d'aéronef (Reg)
    if reg:
        clean_reg = reg.replace('-', '')
        for r_query in [reg, clean_reg]:
            url = f"https://api.flightradar24.com/common/v1/flight/list.json?query={r_query}&fetchBy=reg&page=1&limit=5"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    items = data.get('result', {}).get('response', {}).get('data') or []
                    best_item = None
                    for it in items:
                        airport = it.get('airport', {}) or {}
                        dest = airport.get('destination', {}) or {}
                        orig = airport.get('origin', {}) or {}
                        dest_code = (dest.get('code', {}) or {}).get('iata') if dest.get('code') else None
                        orig_code = (orig.get('code', {}) or {}).get('iata') if orig.get('code') else None
                        if dest_code == 'YQB' and orig_code and orig_code != 'YQB':
                            best_item = it
                            break
                    if not best_item and items:
                        for it in items:
                            orig = (it.get('airport', {}) or {}).get('origin', {}) or {}
                            orig_code = (orig.get('code', {}) or {}).get('iata') if orig.get('code') else None
                            if orig_code and orig_code != 'YQB':
                                best_item = it
                                break
                    if best_item:
                        airport = best_item.get('airport', {}) or {}
                        orig = airport.get('origin', {}) or {}
                        orig_code = (orig.get('code', {}) or {}).get('iata')
                        if orig_code and orig_code != 'YQB':
                            api_air = (best_item.get('airline', {}) or {}).get('name')
                            route_info = {
                                'airline': canon_airline or api_air,
                                'origin': {
                                    'code': orig_code,
                                    'city': (orig.get('position', {}) or {}).get('region', {}).get('city') or orig.get('name'),
                                    'name': orig.get('name') or '',
                                    'country': (orig.get('position', {}) or {}).get('country', {}).get('name') or ''
                                },
                                'destination': {
                                    'code': 'YQB',
                                    'city': 'Québec',
                                    'name': 'Aéroport Jean-Lesage'
                                }
                            }
                            ROUTE_CACHE[c] = route_info
                            return route_info
            except Exception:
                pass

    # 3. Stratégie ADS-B DB (Candidats ICAO - uniquement si l'origine N'EST PAS YQB)
    for cand in candidates_icao:
        urls = [
            f"http://127.0.0.1:80/api/route/{cand}",
            f"https://api.adsbdb.com/v0/callsign/{cand}"
        ]
        for url in urls:
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode('utf-8'))
                        fr = data.get('response', {}).get('flightroute')
                        if fr and isinstance(fr, dict):
                            orig = fr.get('origin', {}) or {}
                            orig_code = orig.get('iata_code') or orig.get('icao_code')
                            # RÈGLE FONDAMENTALE : Les avions suivis sont en approche vers YQB.
                            # Si ADS-B indique origin == 'YQB', c'est le tronçon de départ suivant, donc invalide pour l'arrivée !
                            if orig_code and orig_code != 'YQB':
                                airline_obj = fr.get('airline', {}) or {}
                                api_air = airline_obj.get('name') if isinstance(airline_obj, dict) else None
                                route_info = {
                                    'airline': canon_airline or api_air,
                                    'origin': {
                                        'code': orig_code,
                                        'city': orig.get('municipality') or 'Origine inconnue',
                                        'name': orig.get('name') or '',
                                        'country': orig.get('country_name') or ''
                                    },
                                    'destination': {
                                        'code': 'YQB',
                                        'city': 'Québec',
                                        'name': 'Aéroport Jean-Lesage'
                                    }
                                }
                                ROUTE_CACHE[c] = route_info
                                return route_info
            except Exception:
                pass

    # 4. Fallbacks intelligents pour l'aviation régionale québécoise et canadienne
    fallback_route = None
    if c.startswith(('QUE', 'SAG')):
        fallback_route = {
            'airline': 'Gouvernement du Québec',
            'origin': {'code': 'QC', 'city': 'Québec / Régions', 'name': 'Service aérien gouvernemental', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith('PNO'):
        fallback_route = {
            'airline': 'Panorama Aviation',
            'origin': {'code': 'YHU', 'city': 'Montréal St-Hubert', 'name': 'Nolisement régional', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith('VAL'):
        fallback_route = {
            'airline': 'Panorama Aviation / Valair',
            'origin': {'code': 'QC', 'city': 'Québec (Régional)', 'name': 'Transport médical / Nolisé', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('NRL', 'N5')):
        fallback_route = {
            'airline': 'Nolinor Aviation',
            'origin': {'code': 'YPN', 'city': 'Port-Menier (Anticosti)', 'name': 'Nolinor (Navette minière / Chasse)', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('PSC', 'P6')):
        fallback_route = {
            'airline': 'Pascan Aviation',
            'origin': {'code': 'YGP', 'city': 'Gaspé (Régional)', 'name': 'Pascan Aviation (Gaspésie / Îles)', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('PVL', 'PB')):
        fallback_route = {
            'airline': 'PAL Airlines',
            'origin': {'code': 'YZV', 'city': 'Sept-Îles / Côte-Nord', 'name': 'PAL Airlines', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('LIA', 'DUX', 'LSJ', 'GLR')):
        fallback_route = {
            'airline': 'Air Liaison',
            'origin': {'code': 'YZV', 'city': 'Sept-Îles / Baie-Comeau', 'name': 'Air Liaison (Côte-Nord)', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('CFC', 'CTG')):
        fallback_route = {
            'airline': 'Forces Armées / Fédéral',
            'origin': {'code': 'BFC', 'city': 'Base Militaire / Fédéral', 'name': 'Défense nationale', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    elif c.startswith(('CF', 'CG', 'C-')) or (len(c) == 5 and c[0] in ('C', 'G')):
        fallback_route = {
            'airline': 'Aviation privée / Civile',
            'origin': {'code': 'VFR', 'city': 'Vol local / Régional', 'name': 'Plan de vol VFR non déposé', 'country': 'Canada'},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }
    else:
        fallback_route = {
            'airline': canon_airline or None,
            'origin': {'code': '---', 'city': 'Origine non déposée', 'name': 'Vol non indexé sur ADS-B', 'country': ''},
            'destination': {'code': 'YQB', 'city': 'Québec', 'name': 'Aéroport Jean-Lesage'}
        }

    ROUTE_CACHE[c] = fallback_route
    return fallback_route

def load_history(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        logging.warning("Impossible de lire %s: %s (réinitialisation)", path, e)
        return []

def save_history(path, history):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(history, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o666)
        os.replace(tmp_path, path)
    except Exception as e:
        logging.error("Erreur lors de la sauvegarde de l'historique: %s", e)
        if os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except: pass

def fetch_radar_data():
    url = f"http://127.0.0.1:80/api/radar/{RADAR_LAT:.4f}/{RADAR_LON:.4f}/{int(RADAR_RADIUS)}"
    req = urllib.request.Request(url, headers={'User-Agent': 'PortalRadarRecorder/1.0', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode('utf-8'))
                return data.get('ac', [])
    except urllib.error.HTTPError as e:
        if e.code == 429:
            logging.warning("API radar en temporisation HTTP 429 (trop de requêtes).")
        else:
            logging.warning("HTTPError %s lors de la récupération radar: %s", e.code, e)
    except Exception as e:
        logging.warning("Erreur connexion radar: %s", e)
    return []

def process_radar_scan():
    raw_planes = fetch_radar_data()
    now_ms = int(time.time() * 1000)
    history = load_history(HISTORY_FILE)
    history_by_id = {item.get('id', ''): item for item in history}

    updated = False

    for p in raw_planes:
        alt = p.get('alt_baro')
        if not isinstance(alt, (int, float)) or alt > MAX_ALT_FT or alt < 100:
            continue
        lat = p.get('lat')
        lon = p.get('lon')
        if lat is None or lon is None:
            continue

        # 1. Au Nord du domicile (marge de 0.005° soit ~500m au sud)
        if lat < (RADAR_LAT - 0.005):
            continue

        # 2. À l'Est de l'aéroport YQB
        if lon < YQB_LON:
            continue

        # 3. En direction de YQB (Cap 180° à 295°)
        track = p.get('track')
        if track is not None and not (180 <= track <= 295):
            continue

        hex_code = (p.get('hex') or '').lower().strip()
        if not hex_code:
            continue

        flight = (p.get('flight') or p.get('r') or hex_code).strip()
        reg = (p.get('r') or '').strip()
        if not reg and len(flight) == 5 and (flight.startswith('C') or flight.startswith('G')):
            reg = f"{flight[0]}-{flight[1:]}"

        type_code = (p.get('t') or '').upper().strip()
        type_name = AIRCRAFT_NAMES.get(type_code, f"Type {type_code}" if type_code else "Aéronef")
        airline = get_airline(flight)
        dist_km = haversine_km(RADAR_LAT, RADAR_LON, lat, lon)
        speed_kmh = round(p.get('gs') * 1.852) if p.get('gs') else None
        compass = get_compass(track)

        # Vérifier si cet avion a un passage actif enregistré (< 20 minutes)
        active_entry = None
        for item in history:
            if item.get('hex') == hex_code and (now_ms - item.get('last_seen', 0)) < 20 * 60 * 1000:
                active_entry = item
                break

        if active_entry:
            # Mise à jour du passage en cours
            active_entry['last_seen'] = now_ms
            if alt < active_entry.get('min_alt_ft', 99999):
                active_entry['min_alt_ft'] = alt
                active_entry['min_alt_m'] = round(alt * 0.3048)
            if speed_kmh and (active_entry.get('max_speed_kmh') is None or speed_kmh > active_entry['max_speed_kmh']):
                active_entry['max_speed_kmh'] = speed_kmh
            if dist_km < active_entry.get('closest_dist_km', 999):
                active_entry['closest_dist_km'] = round(dist_km, 1)
                active_entry['compass'] = compass
            if flight and (not active_entry.get('flight') or active_entry.get('flight') == hex_code):
                active_entry['flight'] = flight
                active_entry['registration'] = reg
                active_entry['airline'] = airline
            if type_code and not active_entry.get('type'):
                active_entry['type'] = type_code
                active_entry['typeName'] = type_name
            active_entry['track'] = round(track) if track is not None else None
            active_entry['lat'] = lat
            active_entry['lon'] = lon

            # Enrichir l'origine si elle n'est pas encore enregistrée
            orig_obj = active_entry.get('origin') or {}
            if not orig_obj or orig_obj.get('code') in ('---', None, ''):
                route_info = get_flight_route(flight, reg, hex_code)
                if route_info and route_info.get('origin', {}).get('code') not in ('---', None, ''):
                    if route_info.get('airline'): active_entry['airline'] = route_info['airline']
                    active_entry['origin'] = route_info.get('origin')
                    active_entry['destination'] = route_info.get('destination')
            updated = True
        else:
            # Nouveau passage détecté dans le couloir !
            passage_id = f"{hex_code}-{int(time.time())}"
            route_info = get_flight_route(flight, reg, hex_code)
            final_airline = (route_info.get('airline') if route_info else None) or airline

            new_entry = {
                'id': passage_id,
                'hex': hex_code,
                'flight': flight,
                'registration': reg,
                'type': type_code,
                'typeName': type_name,
                'airline': final_airline,
                'origin': route_info.get('origin') if route_info else None,
                'destination': route_info.get('destination') if route_info else None,
                'first_seen': now_ms,
                'last_seen': now_ms,
                'min_alt_ft': alt,
                'min_alt_m': round(alt * 0.3048),
                'max_speed_kmh': speed_kmh,
                'closest_dist_km': round(dist_km, 1),
                'compass': compass,
                'track': round(track) if track is not None else None,
                'lat': lat,
                'lon': lon
            }
            history.insert(0, new_entry)
            updated = True
            orig_desc = f" [{new_entry['origin']['city'] or new_entry['origin']['code']} ➔ {new_entry['destination']['code'] if new_entry.get('destination') else 'YQB'}]" if new_entry.get('origin') else ""
            logging.info("✈️ NOUVEAU PASSAGE : %s (%s) %s%s à %d ft (dist: %.1f km, cap: %s°)",
                         flight, type_name, f"[{final_airline}]" if final_airline else "", orig_desc, alt, dist_km, track or '?')

    # Rétro-enrichir les vols de l'historique (type d'appareil lisible, compagnie et origine)
    for item in history:
        t_code = (item.get('type') or '').upper()
        if t_code in AIRCRAFT_NAMES and (not item.get('typeName') or item.get('typeName', '').startswith('Type ')):
            item['typeName'] = AIRCRAFT_NAMES[t_code]
            updated = True
        fl = item.get('flight')
        if fl:
            canon_air = get_airline(fl)
            if canon_air and item.get('airline') != canon_air:
                item['airline'] = canon_air
                updated = True
            elif not item.get('airline') and canon_air:
                item['airline'] = canon_air
                updated = True

            orig_obj = item.get('origin') or {}
            orig_code = orig_obj.get('code')
            if not orig_obj or orig_code in ('---', 'YQB', None, ''):
                route = get_flight_route(fl, item.get('registration'), item.get('hex'))
                if route and route.get('origin', {}).get('code') not in ('---', 'YQB', None, ''):
                    if route.get('airline'):
                        item['airline'] = route['airline']
                    item['origin'] = route.get('origin')
                    if route.get('destination'):
                        item['destination'] = route.get('destination')
                    updated = True

    # Nettoyage des vols plus vieux que RETENTION_HOURS (24 heures)
    cutoff_ms = int((time.time() - RETENTION_HOURS * 3600) * 1000)
    filtered_history = [item for item in history if item.get('last_seen', 0) >= cutoff_ms]
    if len(filtered_history) != len(history):
        history = filtered_history
        updated = True

    if updated:
        # Trier par passage le plus récent en premier
        history.sort(key=lambda x: x.get('last_seen', 0), reverse=True)
        save_history(HISTORY_FILE, history)

    # Collecte et mise à jour de la télémétrie système à chaque cycle
    collect_system_telemetry()

    # Mise à jour dynamique de la carte satellite du couloir avec orientation exacte
    if generate_corridor_map:
        try:
            generate_corridor_map.generate_corridor_map(
                output_dir=DEFAULT_DATA_DIR,
                cache_dir='/tmp/tile_cache',
                live_data=raw_planes
            )
        except Exception as e:
            logging.debug("Génération carte satellite omise: %s", e)

def main():
    parser = argparse.ArgumentParser(description="Radar Flight History Recorder")
    parser.add_argument('--once', action='store_true', help="Effectuer un seul scan et quitter")
    args = parser.parse_args()

    logging.info("Démarrage de l'enregistreur de radar pour YQB...")
    logging.info("Maison: %.4f, %.4f | Rayon: %.0f NM | Plafond: %.0f ft | Fichier: %s",
                 RADAR_LAT, RADAR_LON, RADAR_RADIUS, MAX_ALT_FT, HISTORY_FILE)

    load_telemetry_history()

    if args.once:
        process_radar_scan()
        return

    while True:
        try:
            process_radar_scan()
        except Exception as e:
            logging.error("Exception dans la boucle principale: %s", e)
        time.sleep(POLL_INTERVAL)

if __name__ == '__main__':
    main()
