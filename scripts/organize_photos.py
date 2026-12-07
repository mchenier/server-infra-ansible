#!/usr/bin/env python3
"""
organize_photos.py - Outil de classement de photos & vidéos style PhotoSync
Format cible : DESTINATION/yyyy/yyyy-mm-dd/nomfichier.ext
"""

import os
import sys
import re
import shutil
import hashlib
import struct
import datetime
import argparse
from pathlib import Path

# Extensions supportées
PHOTO_EXTENSIONS = {
    '.jpg', '.jpeg', '.heic', '.heif', '.png', '.webp',
    '.dng', '.cr2', '.cr3', '.nef', '.arw', '.orf', '.rw2',
    '.tif', '.tiff', '.bmp', '.gif'
}

VIDEO_EXTENSIONS = {
    '.mp4', '.mov', '.m4v', '.avi', '.mkv', '.3gp', '.wmv', '.webm'
}

ALL_SUPPORTED_EXTENSIONS = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS

# Couleurs ANSI pour le terminal
class Colors:
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    CYAN = '\033[96m'
    BLUE = '\033[94m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'


def compute_sha256(filepath, chunk_size=65536):
    """Calcule le hash SHA-256 d'un fichier pour détecter les doublons exacts."""
    hasher = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def get_mp4_creation_time(filepath):
    """Extrait la date de création de l'atome mvhd d'un conteneur MP4/MOV."""
    try:
        with open(filepath, 'rb') as f:
            while True:
                header = f.read(8)
                if len(header) < 8:
                    break
                size, btype = struct.unpack('>I4s', header)
                if btype == b'moov':
                    # Chercher mvhd à l'intérieur de moov
                    moov_data = f.read(size - 8 if size > 8 else 65536)
                    idx = moov_data.find(b'mvhd')
                    if idx != -1:
                        ver = moov_data[idx + 4]
                        if ver == 0:
                            ctime = struct.unpack('>I', moov_data[idx + 8:idx + 12])[0]
                        else:
                            ctime = struct.unpack('>Q', moov_data[idx + 8:idx + 16])[0]
                        # Constante époque Mac (1904-01-01) vers époque Unix (1970-01-01)
                        if ctime > 2082844800:
                            unix_ts = ctime - 2082844800
                            # Convertir en heure locale
                            dt = datetime.datetime.fromtimestamp(unix_ts, tz=datetime.timezone.utc).astimezone()
                            if 1970 <= dt.year <= 2040:
                                return dt.strftime('%Y-%m-%d')
                    break
                elif size == 1:
                    size64 = struct.unpack('>Q', f.read(8))[0]
                    f.seek(size64 - 16, 1)
                elif size > 8:
                    f.seek(size - 8, 1)
                else:
                    break
    except Exception:
        pass
    return None


def get_file_creation_date(filepath, allow_file_date=True):
    """
    Détecte la date de prise de vue / création d'un fichier selon une cascade :
    1. Scan des métadonnées EXIF (DateTimeOriginal / CreateDate) dans le premier Mo
    2. Métadonnées XMP (xmp:CreateDate, photoshop:DateCreated)
    3. Atome MP4 / MOV (mvhd creation_time)
    4. Analyse du motif de date dans le nom de fichier (PXL_, IMG_, VID_, etc.)
    5. Fallback automatique : Date de dernière modification du fichier (mtime) si aucune autre métadonnée n'est trouvée.
    """
    ext = os.path.splitext(filepath)[1].lower()

    # 1. Analyse EXIF & XMP dans l'en-tête (compatible JPEG, HEIC, TIFF, RAW, PNG, DNG)
    try:
        with open(filepath, 'rb') as f:
            header = f.read(1048576)  # 1 Mo (capture les métadonnées volumineuses)
            # Motif EXIF classique : YYYY:MM:DD HH:MM:SS
            matches = re.findall(rb'(\d{4}):(\d{2}):(\d{2}) \d{2}:\d{2}:\d{2}', header)
            for m in matches:
                y, mo, d = int(m[0]), int(m[1]), int(m[2])
                if 1970 <= y <= 2040 and 1 <= mo <= 12 and 1 <= d <= 31:
                    return f"{y:04d}-{mo:02d}-{d:02d}", "exif"

            # Motif XMP / ISO : YYYY-MM-DDTHH:MM:SS
            xmp_matches = re.findall(rb'(\d{4})-(\d{2})-(\d{2})T\d{2}:\d{2}:\d{2}', header)
            for m in xmp_matches:
                y, mo, d = int(m[0]), int(m[1]), int(m[2])
                if 1970 <= y <= 2040 and 1 <= mo <= 12 and 1 <= d <= 31:
                    return f"{y:04d}-{mo:02d}-{d:02d}", "xmp"
    except Exception:
        pass

    # 2. Métadonnées vidéo QuickTime / MP4
    if ext in VIDEO_EXTENSIONS:
        vid_date = get_mp4_creation_time(filepath)
        if vid_date:
            return vid_date, "video-meta"

    # 3. Motif de date dans le nom du fichier
    fname = os.path.basename(filepath)
    # Ex: PXL_20240824_..., IMG_20231015_..., VID_20181020_..., 2024-05-12_..., 20240512_...
    pattern = re.search(r'(?:PXL_|VID_|IMG_|Screenshot_|PHOTO-|WP_|Signal-)?(\d{4})[_-]?(\d{2})[_-]?(\d{2})', fname)
    if pattern:
        y, mo, d = int(pattern.group(1)), int(pattern.group(2)), int(pattern.group(3))
        if 1970 <= y <= 2040 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}", "nom-fichier"

    # 4. Fallback automatique sur la date de dernière modification du fichier (mtime)
    if allow_file_date:
        try:
            mtime = os.path.getmtime(filepath)
            dt = datetime.datetime.fromtimestamp(mtime)
            if 1970 <= dt.year <= 2040:
                return dt.strftime('%Y-%m-%d'), "date-modification"
        except Exception:
            pass

    # Aucune information fiable trouvée
    return None, None


def build_target_filename(original_filename, date_str):
    """
    Conserve le nom original du fichier (nomfichier.ext) à l'intérieur du dossier YYYY/YYYY-mm-dd/.
    Si le fichier a été préalablement préfixé par la date (ex: YYYY-mm-dd-nomfichier.ext),
    nettoie le préfixe redondant pour retrouver nomfichier.ext.
    """
    prefix = f"{date_str}-"
    if original_filename.startswith(prefix) and len(original_filename) > len(prefix):
        candidate = original_filename[len(prefix):]
        if candidate and not candidate.startswith('.'):
            return candidate

    return original_filename


def resolve_destination_conflict(target_path, source_path):
    """
    Gère les collisions de noms :
    - Si le fichier cible a le même hash SHA-256 : doublon identique détecté -> retourne (target_path, True)
    - Si le fichier cible est différent : ajoute un suffixe _1, _2 -> retourne (new_path, False)
    """
    if not os.path.exists(target_path):
        return target_path, False

    source_hash = compute_sha256(source_path)
    target_hash = compute_sha256(target_path)

    if source_hash == target_hash:
        return target_path, True  # Doublon exact

    # Fichier différent avec le même nom : incrémenter
    parent_dir = os.path.dirname(target_path)
    stem = Path(target_path).stem
    suffix = Path(target_path).suffix

    counter = 1
    while True:
        new_name = f"{stem}_{counter}{suffix}"
        new_path = os.path.join(parent_dir, new_name)
        if not os.path.exists(new_path):
            return new_path, False
        if compute_sha256(new_path) == source_hash:
            return new_path, True
        counter += 1


def scan_files(source_dir, recursive=True):
    """Parcourt le dossier source pour trouver tous les fichiers photos et vidéos."""
    found_files = []
    if recursive:
        for root, _, files in os.walk(source_dir):
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext in ALL_SUPPORTED_EXTENSIONS:
                    found_files.append(os.path.join(root, f))
    else:
        for f in os.listdir(source_dir):
            p = os.path.join(source_dir, f)
            if os.path.isfile(p):
                ext = os.path.splitext(f)[1].lower()
                if ext in ALL_SUPPORTED_EXTENSIONS:
                    found_files.append(p)

    return sorted(found_files)


def organize(source_dir, dest_dir, move=False, dry_run=False, verbose=False, recursive=True, allow_file_date=True):
    """Exécute l'organisation des photos."""
    source_dir = os.path.abspath(source_dir)
    dest_dir = os.path.abspath(dest_dir)

    if not os.path.exists(source_dir):
        print(f"{Colors.RED}Erreur : Le dossier source n'existe pas : {source_dir}{Colors.RESET}")
        return 1

    action_name = "DÉPLACEMENT" if move else "COPIE"
    mode_tag = f" {Colors.YELLOW}[SIMULATION --dry-run]{Colors.RESET}" if dry_run else ""

    print(f"\n{Colors.BOLD}{Colors.CYAN}=== ORGANISATEUR DE PHOTOS (Style PhotoSync) ==={Colors.RESET}{mode_tag}")
    print(f"Source      : {Colors.BOLD}{source_dir}{Colors.RESET}")
    print(f"Destination : {Colors.BOLD}{dest_dir}{Colors.RESET}")
    print(f"Action      : {Colors.BOLD}{action_name}{Colors.RESET}")
    print(f"Format      : {Colors.DIM}yyyy/yyyy-mm-dd/nomfichier.ext{Colors.RESET}\n")

    files = scan_files(source_dir, recursive=recursive)
    total_files = len(files)

    if total_files == 0:
        print(f"{Colors.YELLOW}Aucune photo ou vidéo trouvée dans le dossier source.{Colors.RESET}")
        return 0

    print(f"Trouvé {Colors.BOLD}{total_files}{Colors.RESET} fichier(s) média à traiter...\n")

    stats = {
        'processed': 0,
        'duplicates_skipped': 0,
        'renamed_conflicts': 0,
        'needs_review': [],
        'errors': 0
    }

    for idx, src_path in enumerate(files, 1):
        rel_src = os.path.relpath(src_path, source_dir)
        original_filename = os.path.basename(src_path)

        # 1. Détecter la date (strictement EXIF, vidéo ou nom)
        date_str, date_source = get_file_creation_date(src_path, allow_file_date=allow_file_date)

        if not date_str:
            stats['needs_review'].append(rel_src)
            prefix_str = f"[{idx}/{total_files}]"
            print(f"{Colors.YELLOW}{prefix_str} [DATE INTROUVABLE - IGNORÉ]{Colors.RESET} {rel_src} ➔ Nécessite une vérification manuelle")
            continue

        year_str = date_str[:4]
        day_str = date_str

        # 2. Construire chemin cible : DEST/yyyy/yyyy-mm-dd/nomfichier.ext
        target_filename = build_target_filename(original_filename, date_str)
        target_day_dir = os.path.join(dest_dir, year_str, day_str)
        desired_target_path = os.path.join(target_day_dir, target_filename)

        # 3. Vérifier les collisions / doublons
        final_target_path, is_duplicate = resolve_destination_conflict(desired_target_path, src_path)

        rel_dest = os.path.relpath(final_target_path, dest_dir)

        if is_duplicate:
            stats['duplicates_skipped'] += 1
            if verbose or dry_run:
                print(f"{Colors.YELLOW}[DOUBLON DÉJÀ PRÉSENT]{Colors.RESET} {rel_src} ➔ {rel_dest} (ignoré)")
            if move and not dry_run:
                # Optionnel : si on est en move et que le fichier existe déjà à l'identique, supprimer le doublon source
                try:
                    os.remove(src_path)
                except Exception as e:
                    pass
            continue

        if final_target_path != desired_target_path:
            stats['renamed_conflicts'] += 1

        prefix_str = f"[{idx}/{total_files}]"
        date_badge = f"{Colors.DIM}(date via {date_source}){Colors.RESET}"

        if dry_run:
            print(f"{Colors.CYAN}{prefix_str} {action_name}{Colors.RESET} : {rel_src} ➔ {Colors.GREEN}{rel_dest}{Colors.RESET} {date_badge}")
            stats['processed'] += 1
            continue

        # Exécution réelle
        try:
            os.makedirs(target_day_dir, exist_ok=True)
            if move:
                shutil.move(src_path, final_target_path)
                print(f"{Colors.GREEN}{prefix_str} DÉPLACÉ{Colors.RESET} : {rel_src} ➔ {Colors.BOLD}{rel_dest}{Colors.RESET} {date_badge}")
            else:
                shutil.copy2(src_path, final_target_path)
                print(f"{Colors.GREEN}{prefix_str} COPIÉ{Colors.RESET}   : {rel_src} ➔ {Colors.BOLD}{rel_dest}{Colors.RESET} {date_badge}")
            stats['processed'] += 1
        except Exception as e:
            stats['errors'] += 1
            print(f"{Colors.RED}{prefix_str} ERREUR sur {rel_src} : {e}{Colors.RESET}")

    # Résumé
    print(f"\n{Colors.BOLD}{Colors.CYAN}=== BILAN DU CLASSEMENT ==={Colors.RESET}")
    print(f"Total analysé       : {total_files}")
    print(f"Fichiers traités    : {Colors.GREEN}{stats['processed']}{Colors.RESET}")
    print(f"Doublons ignorés    : {Colors.YELLOW}{stats['duplicates_skipped']}{Colors.RESET}")
    if stats['renamed_conflicts'] > 0:
        print(f"Conflits renommés   : {Colors.BLUE}{stats['renamed_conflicts']}{Colors.RESET}")
    if len(stats['needs_review']) > 0:
        print(f"Date introuvable    : {Colors.RED}{len(stats['needs_review'])}{Colors.RESET} (laissés intacts)")
    if stats['errors'] > 0:
        print(f"Erreurs             : {Colors.RED}{stats['errors']}{Colors.RESET}")

    if stats['needs_review']:
        print(f"\n{Colors.BOLD}{Colors.YELLOW}⚠️  FICHIERS AYANT BESOIN D'INFORMATIONS ({len(stats['needs_review'])} fichier(s)) :{Colors.RESET}")
        print(f"{Colors.DIM}Ces fichiers n'ont PAS été touchés car ils ne contiennent ni EXIF, ni date vidéo, ni date dans leur nom :{Colors.RESET}")
        for item in stats['needs_review'][:30]:
            print(f"  {Colors.YELLOW}• {item}{Colors.RESET}")
        if len(stats['needs_review']) > 30:
            print(f"  {Colors.DIM}... et {len(stats['needs_review']) - 30} autre(s) fichier(s).{Colors.RESET}")

    if dry_run:
        print(f"\n{Colors.YELLOW}Rappel : C'était une simulation (--dry-run). Aucun fichier n'a été modifié.{Colors.RESET}")
        print(f"Pour appliquer réellement, relancez sans {Colors.BOLD}--dry-run{Colors.RESET}.")

    return 0


def main():
    default_dest = '/mnt/data/Martin/Pictures/Photos' if os.path.exists('/mnt/data/Martin/Pictures/Photos') else '/home/martin/portal_data/photos'

    parser = argparse.ArgumentParser(
        description="Classe automatiquement photos et vidéos selon le format PhotoSync : yyyy/yyyy-mm-dd/nomfichier.ext",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""
Exemples d'utilisation :
  # 1. Simuler le classement (recommandé avant toute action) :
  organize-photos /chemin/dossier_a_trier --dry-run

  # 2. Copier vers le dossier photos officiel ({default_dest}) :
  organize-photos /chemin/dossier_a_trier

  # 3. Déplacer au lieu de copier vers un dossier personnalisé :
  organize-photos /cle_usb/photos --dest {default_dest} --move
        """
    )

    parser.add_argument(
        'source',
        help="Dossier source contenant les photos et vidéos à classer"
    )

    parser.add_argument(
        '--dest', '-d',
        default=default_dest,
        help=f"Dossier de destination (Défaut : {default_dest})"
    )

    parser.add_argument(
        '--move', '-m',
        action='store_true',
        help="Déplacer les fichiers au lieu de les copier (par défaut : copie sécurisée)"
    )

    parser.add_argument(
        '--dry-run', '-n',
        action='store_true',
        help="Mode simulation : affiche les opérations sans toucher aux fichiers"
    )

    parser.add_argument(
        '--no-recursive',
        action='store_true',
        help="Ne pas parcourir les sous-dossiers récursivement"
    )

    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help="Affiche le détail complet y compris tous les doublons ignorés"
    )

    parser.add_argument(
        '--no-file-date',
        action='store_true',
        help="Désactiver le repli sur la date de dernière modification du fichier (mode strict métadonnées)"
    )

    parser.add_argument(
        '--allow-file-date',
        action='store_true',
        help=argparse.SUPPRESS
    )

    args = parser.parse_args()

    sys.exit(organize(
        source_dir=args.source,
        dest_dir=args.dest,
        move=args.move,
        dry_run=args.dry_run,
        verbose=args.verbose,
        recursive=not args.no_recursive,
        allow_file_date=not args.no_file_date
    ))


if __name__ == '__main__':
    main()
