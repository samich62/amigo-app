import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder=".")
CORS(app)

DATA_FILE = "historique_amigo.json"
CACHE_TTL_SEC = 12.0
FORCE_TIMEOUT_SEC = 4.5

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}

SOURCE_PRIORITY = {
    "ReducMiz": 3,
    "FDJ": 2,
    "LBN": 1,
}

_mem_lock = threading.Lock()
_mem_cache = {
    "ts": 0.0,
    "tirages": [],
    "refreshing": False,
    "last_refresh_event": threading.Event(),
}


def charger_cache():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception:
            pass
    return []


def sauvegarder_cache(tirages):
    try:
        tmp_file = f"{DATA_FILE}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(tirages[:500], f, ensure_ascii=False)
        os.replace(tmp_file, DATA_FILE)
    except Exception:
        pass


def calculer_heure_theorique(num_str):
    try:
        num = int(str(num_str).strip())
        if 1 <= num <= 250:
            total_min = (6 * 60) + (num - 1) * 5
            hh = (total_min // 60) % 24
            mm = total_min % 60
            return f"{hh:02d}:{mm:02d}"
    except Exception:
        pass
    return ""


def _parse_date_tuple(date_str):
    try:
        dt = datetime.strptime(str(date_str or "").strip(), "%d/%m/%Y")
        return (dt.year, dt.month, dt.day)
    except Exception:
        return (0, 0, 0)


def _parse_heure_tuple(heure_str):
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(heure_str or "").strip())
    if not m:
        return (-1, -1)
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return (hh, mm)
    return (-1, -1)


def _parse_numero_int(num_val):
    try:
        return int(re.sub(r"\D", "", str(num_val or "0")) or "0")
    except Exception:
        return 0


def cle_tri(t):
    return (
        _parse_date_tuple(t.get("date", "")),
        _parse_heure_tuple(t.get("heure", "")),
        _parse_numero_int(t.get("numero", "0")),
        SOURCE_PRIORITY.get(t.get("source", ""), 0),
    )


def _score_qualite(t):
    prio = SOURCE_PRIORITY.get(t.get("source", ""), 0)
    has_heure = 1 if _parse_heure_tuple(t.get("heure", "")) != (-1, -1) else 0
    return (prio, has_heure)


def _fusionner_tirages(base_items, new_items):
    merged = {}
    for item in base_items:
        if not isinstance(item, dict):
            continue
        item_id = item.get("id")
        if not item_id:
            continue
        merged[item_id] = item

    for item in new_items:
        if not isinstance(item, dict):
            continue
        item_id = item.get("id")
        if not item_id:
            continue
        existant = merged.get(item_id)
        if existant is None:
            merged[item_id] = item
            continue

        # Ne pas écraser une entrée plus complète/prioritaire par un doublon pauvre
        if _score_qualite(item) >= _score_qualite(existant):
            copie = dict(item)
            if not copie.get("heure") and existant.get("heure"):
                copie["heure"] = existant["heure"]
            merged[item_id] = copie
        elif not existant.get("heure") and item.get("heure"):
            copie = dict(existant)
            copie["heure"] = item["heure"]
            merged[item_id] = copie

    liste_finale = list(merged.values())
    liste_finale.sort(key=cle_tri, reverse=True)
    return liste_finale


def source_reducmiz():
    url = "https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&nb=100"
    r = requests.get(url, headers=HEADERS, timeout=4.5)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)

    pattern = re.compile(
        r"(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})\s+tirage\s+(\d+)\s+les\s+7\s+numéros\s+bleus\s+([\d\s]+?)\s+numéros\s+jaunes\s+([\d\s]+?)(?=\s+date/numéro|\s+#|$)",
        re.IGNORECASE,
    )
    tirages = []
    for m in pattern.finditer(texte):
        date_str, heure_str, num_tirage, bleus_str, jaunes_str = m.groups()
        bleus = [int(x) for x in bleus_str.split() if x.isdigit() and 1 <= int(x) <= 28][:7]
        jaunes = [int(x) for x in jaunes_str.split() if x.isdigit() and 1 <= int(x) <= 28][:5]
        if len(bleus) == 7 and len(jaunes) == 5:
            num_fmt = num_tirage.zfill(3)
            tirages.append({
                "id": f"{date_str}_{num_fmt}",
                "numero": num_fmt,
                "date": date_str,
                "heure": heure_str or calculer_heure_theorique(num_fmt),
                "bleus": sorted(bleus),
                "jaunes": sorted(jaunes),
                "source": "ReducMiz",
            })
    return tirages


def source_fdj():
    url = "https://www.fdj.fr/jeux-de-tirage/amigo/resultats"
    r = requests.get(url, headers=HEADERS, timeout=4.5)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)

    today_str = datetime.now().strftime("%d/%m/%Y")
    pattern = re.compile(r"Tirage\s+n°\s*(\d+)\s+(?:(\d{2}:\d{2})\s+)?((?:\d+\s+){12})")
    tirages = []
    for m in pattern.finditer(texte):
        num_fmt = m.group(1).zfill(3)
        heure_str = m.group(2) or calculer_heure_theorique(num_fmt)
        nums = [int(x) for x in m.group(3).split() if x.isdigit() and 1 <= int(x) <= 28]
        if len(nums) >= 12:
            tirages.append({
                "id": f"{today_str}_{num_fmt}",
                "numero": num_fmt,
                "date": today_str,
                "heure": heure_str,
                "bleus": sorted(nums[:7]),
                "jaunes": sorted(nums[7:12]),
                "source": "FDJ",
            })
    return tirages


def source_secretsdujeu():
    url = "https://www.lesbonsnumeros.com/amigo/resultats/"
    r = requests.get(url, headers=HEADERS, timeout=4.5)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)

    today_str = datetime.now().strftime("%d/%m/%Y")
    pattern = re.compile(r"Tirage\s*(?:n°|#)?\s*(\d{1,3})[^\d]{1,25}((?:\d{1,2}[^\d]{1,5}){12})")
    tirages = []
    for m in pattern.finditer(texte):
        num_fmt = m.group(1).zfill(3)
        nums = [int(x) for x in re.findall(r"\d+", m.group(2)) if 1 <= int(x) <= 28]
        if len(nums) >= 12:
            tirages.append({
                "id": f"{today_str}_{num_fmt}",
                "numero": num_fmt,
                "date": today_str,
                "heure": calculer_heure_theorique(num_fmt),
                "bleus": sorted(nums[:7]),
                "jaunes": sorted(nums[7:12]),
                "source": "LBN",
            })
    return tirages


def recuperer_toutes_sources():
    anciens = charger_cache()
    nouveaux = []

    sources = [source_reducmiz, source_fdj, source_secretsdujeu]
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(fn) for fn in sources]
        for future in as_completed(futures, timeout=6.5):
            try:
                res = future.result()
                if res:
                    nouveaux.extend(res)
            except Exception:
                continue

    liste_finale = _fusionner_tirages(anciens, nouveaux)
    if liste_finale:
        sauvegarder_cache(liste_finale)
    return liste_finale


def _actualiser_en_fond():
    try:
        fraiches = recuperer_toutes_sources()
        with _mem_lock:
            if fraiches:
                _mem_cache["tirages"] = _fusionner_tirages(_mem_cache["tirages"], fraiches)
            _mem_cache["ts"] = time.monotonic()
    finally:
        with _mem_lock:
            _mem_cache["refreshing"] = False
            evt = _mem_cache["last_refresh_event"]
            evt.set()


def _declencher_refresh_si_besoin():
    with _mem_lock:
        if not _mem_cache["refreshing"]:
            _mem_cache["refreshing"] = True
            evt = threading.Event()
            _mem_cache["last_refresh_event"] = evt
            threading.Thread(target=_actualiser_en_fond, daemon=True).start()
            return evt
        return _mem_cache["last_refresh_event"]


@app.route("/")
def index():
    return send_from_directory(".", "index.html")


@app.route("/ping")
def ping():
    return jsonify({"status": "ok"})


@app.route("/api/tirages", methods=["GET"])
def get_tirages():
    force = request.args.get("force") == "1"
    now = time.monotonic()

    with _mem_lock:
        if not _mem_cache["tirages"]:
            _mem_cache["tirages"] = _fusionner_tirages([], charger_cache())
        age = now - _mem_cache["ts"]
        is_empty = len(_mem_cache["tirages"])
