#!/usr/bin/env python3
"""
Générateur de carte satellite tactique du secteur résidentiel et couloir d'approche
Cadrage local : Entre Boulevard de l'Ormière (gauche) et Boulevard Bastien (droite)
Aperture Science Flight Corridor Reconnaissance
"""

import math
import os
import sys
import json
import time
import urllib.request
from PIL import Image, ImageDraw, ImageFont

# 1. Configuration géographique et cadrage de quartier
RADAR_LAT = float(os.environ.get('RADAR_LAT', 46.8338))     # Maison (Rue des Bois-Brûlés)
RADAR_LON = float(os.environ.get('RADAR_LON', -71.3188))

# Zoom 14 : ~9.5 mètres par pixel
# Cadrage 4 colonnes x 3 lignes (1024 x 768 px)
# Gauche : Blvd de l'Ormière (-71.367°)
# Droite : Blvd Bastien / Robert-Bourassa (-71.305°)
# Haut : Neufchâtel Nord / Bastien (46.860°)
# Bas : Chauveau / Les Saules (46.818°)
ZOOM = 14
MIN_X = 4944
MAX_X = 4947  # 4 colonnes = 1024 px
MIN_Y = 5772
MAX_Y = 5774  # 3 lignes = 768 px

CACHE_DIR = os.environ.get('TILE_CACHE_DIR', '/tmp/tile_cache')
OUTPUT_DIR = os.environ.get('OUTPUT_DIR', '/data')
HISTORY_FILE = os.environ.get('HISTORY_FILE', os.path.join(OUTPUT_DIR, 'history.json'))

os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Cache en mémoire de l'image de fond satellite assemblée
_CACHED_BASE_IMG = None

def lat_lon_to_pixels(lat, lon):
    """Convertit lat/lon en coordonnées pixels sur l'image assemblée."""
    n = 2.0 ** ZOOM
    lat_rad = math.radians(lat)
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    px = int((x - MIN_X) * 256)
    py = int((y - MIN_Y) * 256)
    return px, py

def download_tile(x, y):
    tile_file = os.path.join(CACHE_DIR, f"{ZOOM}_{y}_{x}.jpg")
    if os.path.exists(tile_file) and os.path.getsize(tile_file) > 1000:
        return Image.open(tile_file).convert('RGBA')

    url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{ZOOM}/{y}/{x}"
    req = urllib.request.Request(url, headers={'User-Agent': 'ApertureMapGenerator/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = resp.read()
            with open(tile_file, 'wb') as f:
                f.write(data)
            return Image.open(tile_file).convert('RGBA')
    except Exception as e:
        print(f"Erreur téléchargement tuile {x},{y}: {e}")
        return Image.new('RGBA', (256, 256), (15, 20, 30, 255))

def get_font(size, bold=False):
    paths = [
        f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf",
        f"/usr/share/fonts/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"
    ]
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()

def draw_house_icon(draw, cx, cy, size=28):
    """Dessine une maisonnette stylisée bien visible."""
    s = size / 2.0
    # Toit en triangle
    roof = [
        (cx, cy - s - 4),
        (cx + s + 4, cy - 2),
        (cx - s - 4, cy - 2)
    ]
    draw.polygon(roof, fill=(255, 115, 0, 255), outline=(255, 255, 255, 255))
    
    # Corps rectangulaire
    body = [
        (cx - s, cy - 2),
        (cx + s, cy - 2),
        (cx + s, cy + s + 2),
        (cx - s, cy + s + 2)
    ]
    draw.polygon(body, fill=(245, 245, 250, 255), outline=(255, 115, 0, 255))
    
    # Porte centrale
    door = [
        (cx - 3, cy + 2),
        (cx + 3, cy + 2),
        (cx + 3, cy + s + 2),
        (cx - 3, cy + s + 2)
    ]
    draw.polygon(door, fill=(255, 115, 0, 255))
    
    # Fenêtre bleue
    draw.rectangle([cx - s + 3, cy, cx - s + 7, cy + 4], fill=(0, 162, 255, 255))

def draw_airplane_icon(draw, cx, cy, track_deg=0, size=32, color=(0, 200, 255, 255)):
    """
    Dessine une silhouette d'avion orientée EXACTEMENT selon son cap réel.
    0° = Nord (vers le haut)
    90° = Est (vers la droite)
    180° = Sud (vers le bas)
    225° = Sud-Ouest (axe d'approche RWY 24)
    270° = Ouest (vers la gauche)
    """
    angle_rad = math.radians(track_deg)
    
    raw_pts = [
        (0, -15),   # Nez (pointé vers le haut / Nord à l'origine)
        (2.5, -4),  # Fuselage droit
        (15, 2),    # Bout aile droite
        (15, 5),    # Arrière aile droite
        (2.5, 3),   # Raccord aile
        (2, 10),    # Dérive arrière droite
        (6, 13),    # Aileron droit
        (6, 15),
        (0, 13.5),  # Queue
        (-6, 15),
        (-6, 13),   # Aileron gauche
        (-2, 10),   # Dérive arrière gauche
        (-2.5, 3),  # Raccord aile
        (-15, 5),   # Arrière aile gauche
        (-15, 2),   # Bout aile gauche
        (-2.5, -4), # Fuselage gauche
    ]
    
    scale = size / 30.0
    rot_pts = []
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    
    # Rotation horaire dans le plan écran (x vers la droite, y vers le bas)
    for px, py in raw_pts:
        sx = px * scale
        sy = py * scale
        rx = cx + (sx * cos_a - sy * sin_a)
        ry = cy + (sx * sin_a + sy * cos_a)
        rot_pts.append((rx, ry))
        
    draw.polygon(rot_pts, fill=color, outline=(255, 255, 255, 240))

def fetch_live_planes():
    """Tente de récupérer les avions en direct sur le serveur local."""
    url = f"http://127.0.0.1:80/api/radar/{RADAR_LAT:.4f}/{RADAR_LON:.4f}/20"
    req = urllib.request.Request(url, headers={'User-Agent': 'ApertureMap/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode('utf-8'))
                return data.get('ac', [])
    except Exception:
        pass
    return []

def get_base_satellite_image(width, height):
    """Charge ou assemble l'image satellite de fond (avec mise en cache ultra-rapide)."""
    global _CACHED_BASE_IMG
    if _CACHED_BASE_IMG is not None:
        return _CACHED_BASE_IMG.copy()
        
    base_cache_file = os.path.join(CACHE_DIR, "corridor_base_bg.png")
    if os.path.exists(base_cache_file) and os.path.getsize(base_cache_file) > 100000:
        try:
            _CACHED_BASE_IMG = Image.open(base_cache_file).convert('RGBA')
            return _CACHED_BASE_IMG.copy()
        except Exception:
            pass

    cols = MAX_X - MIN_X + 1
    rows = MAX_Y - MIN_Y + 1
    print(f"Assemblage initial des tuiles satellites ({cols}x{rows} tuiles, {width}x{height} px)...")
    base_img = Image.new('RGBA', (width, height), (10, 14, 22, 255))
    
    for cy_idx, y in enumerate(range(MIN_Y, MAX_Y + 1)):
        for cx_idx, x in enumerate(range(MIN_X, MAX_X + 1)):
            tile = download_tile(x, y)
            base_img.paste(tile, (cx_idx * 256, cy_idx * 256))
            
    # Légère atténuation pour valoriser les tracés et labels
    darkener = Image.new('RGBA', (width, height), (5, 9, 16, 40))
    base_img = Image.alpha_composite(base_img, darkener)
    
    try:
        base_img.save(base_cache_file, format='PNG')
    except Exception:
        pass
        
    _CACHED_BASE_IMG = base_img
    return _CACHED_BASE_IMG.copy()

def generate_corridor_map(output_dir=OUTPUT_DIR, cache_dir=CACHE_DIR, live_data=None):
    """
    Génère la carte du couloir avec les positions exactes des avions et leur orientation réelle.
    Peut être appelée en boucle continue par radar_recorder.
    """
    cols = MAX_X - MIN_X + 1
    rows = MAX_Y - MIN_Y + 1
    width = cols * 256
    height = rows * 256
    
    base_img = get_base_satellite_image(width, height)
    overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    
    # 2. Coordonnées de la maison
    house_x, house_y = lat_lon_to_pixels(RADAR_LAT, RADAR_LON)
    
    # 3. Couloir d'approche final RWY 24 (Axe réel cap 225°)
    corridor_p1_x, corridor_p1_y = lat_lon_to_pixels(46.862, -71.310)
    corridor_p2_x, corridor_p2_y = lat_lon_to_pixels(46.815, -71.365)
    
    # Largeur du couloir ombré (~400m de chaque côté)
    perp_dx = -(corridor_p2_y - corridor_p1_y) / 6.0
    perp_dy = (corridor_p2_x - corridor_p1_x) / 6.0
    
    corridor_poly = [
        (corridor_p1_x + perp_dx, corridor_p1_y + perp_dy),
        (corridor_p1_x - perp_dx, corridor_p1_y - perp_dy),
        (corridor_p2_x - perp_dx, corridor_p2_y - perp_dy),
        (corridor_p2_x + perp_dx, corridor_p2_y + perp_dy)
    ]
    draw.polygon(corridor_poly, fill=(0, 162, 255, 25), outline=(0, 162, 255, 90))
    
    # Ligne médiane de guidage (pointillée / fléchée)
    draw.line([corridor_p1_x, corridor_p1_y, corridor_p2_x, corridor_p2_y],
              fill=(0, 200, 255, 180), width=3)
              
    # Flèches de sens de descente le long de l'axe vers RWY 24
    arrow_pts = [(corridor_p1_x + (corridor_p2_x - corridor_p1_x) * f,
                  corridor_p1_y + (corridor_p2_y - corridor_p1_y) * f) for f in [0.25, 0.50, 0.75]]
    for ax, ay in arrow_pts:
        draw.polygon([(ax, ay), (ax - 8, ay - 14), (ax + 8, ay - 14)], fill=(0, 200, 255, 220))
        
    # Étiquette du couloir
    f_corr = get_font(12, bold=True)
    draw.text((corridor_p1_x - 140, corridor_p1_y + 40), "AXE FINAL RWY 24 (CAP 225° ➔ YQB)",
              fill=(56, 189, 248, 240), font=f_corr)
              
    # 4. Repères des grands axes routiers (Bastien & Ormière)
    f_street = get_font(13, bold=True)
    f_street_sub = get_font(10, bold=False)
    
    # Repère GAUCHE : Boulevard de l'Ormière
    ormiere_x, ormiere_y = lat_lon_to_pixels(46.845, -71.368)
    draw.rectangle([10, ormiere_y - 25, 230, ormiere_y + 25], fill=(12, 18, 28, 230),
                   outline=(0, 162, 255, 200), width=2)
    draw.text((20, ormiere_y - 20), "◄ BD DE L'ORMIÈRE", fill=(0, 210, 255, 255), font=f_street)
    draw.text((20, ormiere_y + 2), "Limite Ouest du quartier", fill=(180, 200, 225, 220), font=f_street_sub)
    draw.line([230, ormiere_y, ormiere_x, ormiere_y], fill=(0, 162, 255, 180), width=2)
    
    # Repère DROITE / HAUT : Boulevard Bastien
    bastien_x, bastien_y = lat_lon_to_pixels(46.857, -71.325)
    draw.rectangle([width - 250, bastien_y - 25, width - 10, bastien_y + 25], fill=(12, 18, 28, 230),
                   outline=(255, 115, 0, 200), width=2)
    draw.text((width - 240, bastien_y - 20), "BD BASTIEN ►", fill=(255, 160, 60, 255), font=f_street)
    draw.text((width - 240, bastien_y + 2), "Limite Est / Nord (St-André)", fill=(180, 200, 225, 220), font=f_street_sub)
    draw.line([width - 250, bastien_y, bastien_x, bastien_y], fill=(255, 115, 0, 180), width=2)

    # Repère Parc Chauveau / Rivière Saint-Charles
    chauveau_x, chauveau_y = lat_lon_to_pixels(46.837, -71.345)
    draw.text((chauveau_x - 60, chauveau_y + 30), "Rivière Saint-Charles / Chauveau",
              fill=(100, 180, 240, 170), font=get_font(11, bold=True))

    # 5. La Maison (Rue des Bois-Brûlés)
    # Cercles de distance rapprochée : 500m (~52 px) et 1 000m (~105 px)
    pix_500m = 52
    draw.ellipse([house_x - pix_500m, house_y - pix_500m, house_x + pix_500m, house_y + pix_500m],
                 outline=(255, 115, 0, 120), width=1)
    draw.text((house_x + pix_500m + 4, house_y - 8), "500 m", fill=(255, 140, 40, 160), font=get_font(11, bold=True))

    pix_1000m = 105
    draw.ellipse([house_x - pix_1000m, house_y - pix_1000m, house_x + pix_1000m, house_y + pix_1000m],
                 outline=(255, 115, 0, 80), width=1)
    draw.text((house_x + pix_1000m + 4, house_y - 8), "1 000 m (1 km)", fill=(255, 140, 40, 140), font=get_font(11, bold=True))

    # Viseur tactique sur la maison
    draw.line([house_x - 28, house_y, house_x + 28, house_y], fill=(255, 115, 0, 200), width=1)
    draw.line([house_x, house_y - 28, house_x, house_y + 28], fill=(255, 115, 0, 200), width=1)
    draw.ellipse([house_x - 18, house_y - 18, house_x + 18, house_y + 18], outline=(255, 115, 0, 240), width=2)
    
    # Icône maisonnette
    draw_house_icon(draw, house_x, house_y, size=28)
    
    # Badge MAISON (très lisible)
    f_badge = get_font(14, bold=True)
    f_sub = get_font(11, bold=False)
    
    h_bx, h_by = house_x + 25, house_y + 15
    draw.rectangle([h_bx - 6, h_by - 4, h_bx + 260, h_by + 36], fill=(10, 16, 26, 235),
                   outline=(255, 115, 0, 240), width=2)
    draw.text((h_bx, h_by), "🏠 MAISON (Bois-Brûlés)", fill=(255, 160, 60, 255), font=f_badge)
    draw.text((h_bx + 26, h_by + 19), f"Station radar • {RADAR_LAT:.4f}°N, {abs(RADAR_LON):.4f}°O",
              fill=(200, 215, 230, 240), font=f_sub)
    draw.line([house_x + 14, house_y + 8, h_bx - 6, h_by + 16], fill=(255, 115, 0, 220), width=2)

    # 6. DÉTECTION DES AVIONS RÉELS
    history_lookup = {}
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                hist_raw = json.load(f)
                for h in hist_raw:
                    fl = h.get('flight')
                    if fl and fl not in history_lookup:
                        history_lookup[fl] = h
        except Exception:
            pass

    live_raw = live_data if live_data is not None else fetch_live_planes()
    active_planes = []
    
    for p in live_raw:
        lat = p.get('lat')
        lon = p.get('lon')
        alt = p.get('alt_baro')
        if lat and lon and isinstance(alt, (int, float)) and alt <= 4500:
            px, py = lat_lon_to_pixels(lat, lon)
            if 30 <= px <= width - 30 and 60 <= py <= height - 60:
                fl = (p.get('flight') or p.get('r') or 'Vol direct').strip()
                meta = history_lookup.get(fl, {})
                orig_city = (meta.get('origin') or {}).get('city') or (meta.get('origin') or {}).get('code')
                dest_code = (meta.get('destination') or {}).get('code') or 'YQB'
                
                track_val = p.get('track')
                if track_val is None or not (0 <= track_val <= 360):
                    track_val = 225

                p_entry = {
                    'flight': fl,
                    'type': (p.get('t') or meta.get('type') or '').upper(),
                    'typeName': meta.get('typeName') or p.get('t') or 'Aéronef',
                    'airline': meta.get('airline', ''),
                    'origin': orig_city or 'En approche',
                    'dest': dest_code,
                    'alt': alt,
                    'track': track_val,
                    'lat': lat,
                    'lon': lon,
                    'is_live': True
                }
                active_planes.append((p_entry, px, py))

    # Si aucun avion n'est en direct dans le cadre en ce moment, afficher le DERNIER VOL marquant
    if not active_planes and os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                history = json.load(f)
                if history:
                    for h_item in history:
                        h_lat = h_item.get('lat')
                        h_lon = h_item.get('lon')
                        if h_lat and h_lon:
                            h_px, h_py = lat_lon_to_pixels(h_lat, h_lon)
                            if 30 <= h_px <= width - 30 and 60 <= h_py <= height - 60:
                                track_val = h_item.get('track')
                                if track_val is None or not (0 <= track_val <= 360):
                                    track_val = 225

                                p_entry = {
                                    'flight': h_item.get('flight', 'Dernier vol'),
                                    'type': h_item.get('type', ''),
                                    'typeName': h_item.get('typeName', 'Aéronef'),
                                    'airline': h_item.get('airline', ''),
                                    'origin': (h_item.get('origin') or {}).get('city') or (h_item.get('origin') or {}).get('code') or 'Région',
                                    'dest': (h_item.get('destination') or {}).get('code') or 'YQB',
                                    'alt': h_item.get('min_alt_ft') or 850,
                                    'track': track_val,
                                    'lat': h_lat,
                                    'lon': h_lon,
                                    'dist': h_item.get('closest_dist_km') or 0.8,
                                    'is_live': False
                                }
                                active_planes.append((p_entry, h_px, h_py))
                                break # UN SEUL AVION pour éviter tout empilement artificiel !
        except Exception as e:
            print(f"Erreur lecture historique: {e}")

    # Dessiner l'avion (maximum 2 s'ils sont bien distincts)
    if active_planes:
        for p_data, px, py in active_planes[:2]:
            track = p_data.get('track', 225)
            fl_code = p_data.get('flight', 'Avion')
            alt = p_data.get('alt', 850)
            is_live = p_data.get('is_live', False)
            t_name = p_data.get('typeName') or p_data.get('type') or 'Aéronef'
            orig = p_data.get('origin', 'Région')
            dest = p_data.get('dest', 'YQB')
            dist = p_data.get('dist', round(math.hypot(px - house_x, py - house_y) / 52 * 0.5, 1))

            # Ligne de mesure directe vers la maison
            draw.line([px, py, house_x, house_y], fill=(255, 115, 0, 120), width=1)
            
            # Traînée de vol arrière (s'étend derrière l'avion, opposée à sa trajectoire réelle)
            rad = math.radians(track)
            dx = math.sin(rad)
            dy = -math.cos(rad)
            trail_x = px - int(45 * dx)
            trail_y = py - int(45 * dy)
            draw.line([px, py, trail_x, trail_y], fill=(0, 220, 255, 180), width=3)
                      
            # Halo d'avion (vert si live, bleu si dernier vol)
            halo_color = (74, 222, 128, 240) if is_live else (0, 180, 255, 230)
            draw.ellipse([px - 18, py - 18, px + 18, py + 18], outline=halo_color, width=2)
            
            # Silhouette vectorielle orientée de manière mathématiquement exacte
            draw_airplane_icon(draw, px, py, track_deg=track, size=32,
                               color=(74, 222, 128, 255) if is_live else (0, 180, 255, 255))
                               
            # Étiquette de vol positionnée proprement à gauche ou à droite du couloir
            tag_x = px - 290 if px > 300 else px + 35
            tag_y = py - 20
            
            draw.rectangle([tag_x, tag_y, tag_x + 270, tag_y + 46], fill=(10, 16, 26, 240),
                           outline=halo_color, width=1)
            # Bandeau vertical d'accent
            draw.rectangle([tag_x, tag_y, tag_x + 4, tag_y + 46],
                           fill=(74, 222, 128, 255) if is_live else (255, 115, 0, 255))
            draw.line([px + (-14 if px > 300 else 14), py, tag_x + (270 if px > 300 else 0), tag_y + 23],
                       fill=halo_color, width=1)
                      
            status_prefix = "🔴 EN DIRECT : " if is_live else "Dernier passage : "
            draw.text((tag_x + 10, tag_y + 5), f"{status_prefix}✈️ {fl_code} • {alt:,} pi • Cap {int(track)}°".replace(',', ' '),
                      fill=(255, 255, 255, 255), font=get_font(12, bold=True))
            draw.text((tag_x + 10, tag_y + 25), f"{orig} ➔ {dest} • À {dist} km du domicile",
                      fill=(56, 189, 248, 255), font=get_font(11, bold=False))
    else:
        # Aucun vol actif : information claire
        f_no = get_font(12, bold=True)
        draw.rectangle([corridor_p1_x - 120, corridor_p1_y + 80, corridor_p1_x + 140, corridor_p1_y + 115],
                       fill=(10, 16, 26, 220), outline=(0, 162, 255, 160))
        draw.text((corridor_p1_x - 110, corridor_p1_y + 90), "CIEL DÉGAGÉ • AUCUN VOL ACTIF",
                  fill=(74, 222, 128, 255), font=f_no)

    # 7. Bandeau HUD supérieur avec heure d'actualisation
    cur_time = time.strftime('%H:%M:%S')
    draw.rectangle([15, 15, width - 15, 65], fill=(10, 16, 26, 240), outline=(255, 115, 0, 255), width=2)
    draw.text((30, 22), "APERTURE SCIENCE — COULOIR LOCAL NEUFCHÂTEL / BOIS-BRÛLÉS", fill=(255, 115, 0, 255), font=get_font(15, bold=True))
    draw.text((30, 44), f"CADRAGE : BD DE L'ORMIÈRE (GAUCHE) ◄──► BD BASTIEN (DROITE) • MAJ : {cur_time}",
              fill=(200, 215, 235, 230), font=get_font(11, bold=False))
              
    # Rose des vents
    compass_x = width - 45
    compass_y = 40
    draw.polygon([(compass_x, compass_y - 14), (compass_x + 6, compass_y + 8), (compass_x, compass_y + 4)], fill=(255, 115, 0, 255))
    draw.polygon([(compass_x, compass_y - 14), (compass_x - 6, compass_y + 8), (compass_x, compass_y + 4)], fill=(220, 220, 220, 255))
    draw.text((compass_x - 4, compass_y - 25), "N", fill=(255, 255, 255, 255), font=get_font(10, bold=True))

    # 8. Légende et Échelle (en bas)
    leg_y = height - 55
    draw.rectangle([15, leg_y, 490, height - 15], fill=(10, 16, 26, 235), outline=(0, 162, 255, 180), width=1)
    draw.text((25, leg_y + 6), "🏠 Maison (Bois-Brûlés)", fill=(255, 160, 60, 255), font=get_font(11, bold=True))
    draw.text((210, leg_y + 6), "✈️ Vol en approche finale", fill=(56, 189, 248, 255), font=get_font(11, bold=True))
    draw.text((25, leg_y + 22), "Cercles : 500 m & 1 km  •  Trajectoire de descente RWY 24", fill=(180, 200, 220, 200), font=get_font(10))

    # Échelle 500m (52 px)
    sc_x = width - 170
    draw.rectangle([sc_x - 10, leg_y, width - 15, height - 15], fill=(10, 16, 26, 235), outline=(100, 120, 150, 150))
    draw.line([sc_x, leg_y + 22, sc_x + 52, leg_y + 22], fill=(255, 255, 255, 255), width=3)
    draw.line([sc_x, leg_y + 17, sc_x, leg_y + 27], fill=(255, 255, 255, 255), width=2)
    draw.line([sc_x + 52, leg_y + 17, sc_x + 52, leg_y + 27], fill=(255, 255, 255, 255), width=2)
    draw.text((sc_x + 62, leg_y + 14), "500 m", fill=(220, 220, 220, 255), font=get_font(11, bold=True))

    # Fusion avec l'image satellite
    final_img = Image.alpha_composite(base_img, overlay).convert('RGB')
    
    out_path = os.path.join(output_dir, 'corridor_satellite.png')
    final_img.save(out_path, format='PNG', quality=95)
    
    thumb_path = os.path.join(output_dir, 'corridor_satellite_thumb.png')
    thumb = final_img.resize((width, height), Image.Resampling.LANCZOS)
    thumb.save(thumb_path, format='PNG', quality=95)
    return out_path

def main():
    t0 = time.time()
    out = generate_corridor_map()
    dt = time.time() - t0
    print(f"✅ Image satellite générée avec orientation exacte : {out} (en {dt:.2f}s)")

if __name__ == '__main__':
    main()
