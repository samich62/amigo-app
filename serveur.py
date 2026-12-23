import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder=".")
CORS(app)

PARIS_TZ = ZoneInfo("Europe/Paris")
DATA_FILE = "historique_amigo.json"
CACHE_TTL_SEC = 8.0

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}

SOURCE_PRIORITY = {
    "Manuel": 4,
    "FDJ": 3,
    "ReducMiz": 2,
    "LBN": 1,
}

_mem_lock = threading.Lock()
_mem_cache = {
    "ts": 0.0,
    "tirages": [],
    "refreshing": False,
}


def now_paris():
    return datetime.now(PARIS_TZ)


def normaliser_num(num_val):
    digits = re.sub(r"\D", "", str(num_val or ""))
    if not digits:
        return "000"
    return str(int(digits)).zfill(3)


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
            json.dump(tirages[:1000], f, ensure_ascii=False)
        os.replace(tmp_file, DATA_FILE)
    except Exception:
        pass


def calculer_heure_theorique(num_str):
    try:
        num = int(normaliser_num(num_str))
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


def cle_tri(t):
    return (
        _parse_date_tuple(t.get("date", "")),
        int(normaliser_num(t.get("numero", "0"))),
        _parse_heure_tuple(t.get("heure", "")),
        SOURCE_PRIORITY.get(t.get("source", ""), 0),
    )


def _score_qualite(t):
    prio = SOURCE_PRIORITY.get(t.get("source", ""), 0)
    has_heure = 1 if _parse_heure_tuple(t.get("heure", "")) != (-1, -1) else 0
    return (prio, has_heure)


def _normaliser_item(item):
    if not isinstance(item, dict):
        return None
    date_str = str(item.get("date") or "").strip()
    num_fmt = normaliser_num(item.get("numero"))
    if not date_str or num_fmt == "000":
        return None
    copie = dict(item)
    copie["numero"] = num_fmt
    copie["id"] = f"{date_str}_{num_fmt}"
    if not copie.get("heure"):
        copie["heure"] = calculer_heure_theorique(num_fmt)
    return copie


def _fusionner_tirages(base_items, new_items):
    merged = {}
    for raw in base_items:
        item = _normaliser_item(raw)
        if item:
            merged[item["id"]] = item

    for raw in new_items:
        item = _normaliser_item(raw)
        if not item:
            continue
        item_id = item["id"]
        existant = merged.get(item_id)
        if existant is None:
            merged[item_id] = item
            continue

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


def detecter_trous_serveur(tirages):
    dates_manquantes = set()
    for i in range(len(tirages) - 1):
        cur = tirages[i]
        prev = tirages[i + 1]
        if not cur.get("date") or cur.get("date") != prev.get("date"):
            continue
        n_cur = int(normaliser_num(cur.get("numero")))
        n_prev = int(normaliser_num(prev.get("numero")))
        if n_cur > 0 and n_prev > 0 and (n_cur - n_prev) > 1:
            dates_manquantes.add(cur["date"])
    return sorted(dates_manquantes)


def _parser_html_reducmiz(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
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
            num_fmt = normaliser_num(num_tirage)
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


def source_reducmiz(nb_tirages=300):
    ts = int(time.time())
    url = f"https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&nb={nb_tirages}&_={ts}"
    timeout_req = 12.0 if nb_tirages > 400 else 6.5
    r = requests.get(url, headers=HEADERS, timeout=timeout_req)
    r.raise_for_status()
    return _parser_html_reducmiz(r.text)


def source_reducmiz_date(date_fr):
    try:
        dt = datetime.strptime(date_fr, "%d/%m/%Y")
        date_iso = dt.strftime("%Y-%m-%d")
    except Exception:
        return []

    ts = int(time.time())
    urls = [
        f"https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&date={date_iso}&_={ts}",
        f"https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&date={date_fr}&_={ts}",
    ]
    resultats = []
    for u in urls:
        try:
            r = requests.get(u, headers=HEADERS, timeout=8.0)
            if r.status_code == 200:
                trouves = _parser_html_reducmiz(r.text)
                filtres = [t for t in trouves if t.get("date") == date_fr]
                if filtres:
                    resultats.extend(filtres)
                    break
        except Exception:
            continue
    return resultats


def source_fdj():
    ts = int(time.time())
    url = f"https://www.fdj.fr/jeux-de-tirage/amigo/resultats?_={ts}"
    r = requests.get(url, headers=HEADERS, timeout=5.0)
    r.raise_for_status()

    today_str = now_paris().strftime("%d/%m/%Y")
    tirages = []

    soup = BeautifulSoup(r.text, "html.parser")
    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        raw_json = next_script.string
        for m in re.finditer(r'"drawNumber"\s*:\s*"?(\d{1,3})"?.*?"numbers"\s*:\s*\[([^\]]+)\]', raw_json):
            num_fmt = normaliser_num(m.group(1))
            nums = [int(x) for x in re.findall(r"\d+", m.group(2)) if 1 <= int(x) <= 28]
            if len(nums) >= 12:
                tirages.append({
                    "id": f"{today_str}_{num_fmt}",
                    "numero": num_fmt,
                    "date": today_str,
                    "heure": calculer_heure_theorique(num_fmt),
                    "bleus": sorted(nums[:7]),
                    "jaunes": sorted(nums[7:12]),
                    "source": "FDJ",
                })

    if not tirages:
        texte = soup.get_text(" ", strip=True)
        pattern = re.compile(r"Tirage\s+n°\s*(\d+)\s+(?:(\d{2}:\d{2})\s+)?((?:\d+\s+){12})")
        for m in pattern.finditer(texte):
            num_fmt = normaliser_num(m.group(1))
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
    ts = int(time.time())
    url = f"https://www.lesbonsnumeros.com/amigo/resultats/?_={ts}"
    r = requests.get(url, headers=HEADERS, timeout=5.0)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)

    today_str = now_paris().strftime("%d/%m/%Y")
    pattern = re.compile(r"Tirage\s*(?:n°|#)?\s*(\d{1,3})[^\d]{1,30}((?:\d{1,2}[^\d]{1,6}){12})")
    tirages = []
    for m in pattern.finditer(texte):
        num_fmt = normaliser_num(m.group(1))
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


def recuperer_toutes_sources(dates_manquantes=None):
    anciens = charger_cache()
    nouveaux = []

    dates_cibles = set(dates_manquantes or [])
    dates_cibles.update(detecter_trous_serveur(anciens))

    mode_rattrapage = len(dates_cibles) > 0
    nb_reduc = 1000 if mode_rattrapage else 300

    tasks = [
        lambda: source_fdj(),
        lambda: source_reducmiz(nb_reduc),
        lambda: source_secretsdujeu(),
    ]

    for d_str in sorted(dates_cibles)[:4]:
        tasks.append(lambda d=d_str: source_reducmiz_date(d))

    with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as executor:
        futures = [executor.submit(fn) for fn in tasks]
        try:
            for future in as_completed(futures, timeout=14.0):
                try:
                    res = future.result()
                    if res:
                        nouveaux.extend(res)
                except Exception:
                    continue
        except Exception:
            pass

    liste_finale = _fusionner_tirages(anciens, nouveaux)
    if liste_finale:
        sauvegarder_cache(liste_finale)
    return liste_finale


def _actualiser_maintenant(dates_manquantes=None):
    with _mem_lock:
        if _mem_cache["refreshing"]:
            return _mem_cache["tirages"]
        _mem_cache["refreshing"] = True

    try:
        fraiches = recuperer_toutes_sources(dates_manquantes=dates_manquantes)
        with _mem_lock:
            if fraiches:
                _mem_cache["tirages"] = _fusionner_tirages(_mem_cache["tirages"], fraiches)
            elif not _mem_cache["tirages"]:
                _mem_cache["tirages"] = charger_cache()
            _mem_cache["ts"] = time.time()
            return _mem_cache["tirages"]
    finally:
        with _mem_lock:
            _mem_cache["refreshing"] = False


@app.route("/")
def index():
    return send_from_directory(".", "index.html")


@app.route("/api/tirages", methods=["GET"])
def api_tirages():
    force = request.args.get("force") == "1"
    dates_param = request.args.get("dates", "").strip()
    dates_manquantes = [
        d.strip() for d in dates_param.split(",")
        if re.match(r"^\d{2}/\d{2}/\d{4}$", d.strip())
    ]

    now = time.time()

    with _mem_lock:
        cache_valide = (
            not force
            and not dates_manquantes
            and len(_mem_cache["tirages"]) > 0
            and (now - _mem_cache["ts"]) < CACHE_TTL_SEC
        )
        if cache_valide:
            tirages = list(_mem_cache["tirages"])
        else:
            tirages = None

    if tirages is None:
        tirages = _actualiser_maintenant(dates_manquantes=dates_manquantes)

    resp = jsonify({
        "ok": True,
        "count": len(tirages),
        "server_time": now_paris().strftime("%H:%M:%S"),
        "tirages": tirages[:600],
    })
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/manuel", methods=["POST"])
def api_manuel():
    payload = request.get_json(silent=True) or {}
    nums = [int(x) for x in payload.get("numeros", []) if isinstance(x, int) and 1 <= x <= 28]
    if len(nums) < 12:
        return jsonify({"ok": False, "error": "12 numéros requis"}), 400

    maintenant = now_paris()
    date_str = maintenant.strftime("%d/%m/%Y")
    minutes_depuis_6h = (maintenant.hour * 60 + maintenant.minute) - (6 * 60)
    num_estime = max(1, min(250, (minutes_depuis_6h // 5) + 1))
    num_fmt = normaliser_num(payload.get("numero") or num_estime)
    heure_str = calculer_heure_theorique(num_fmt) or maintenant.strftime("%H:%M")

    nouveau = {
        "id": f"{date_str}_{num_fmt}",
        "numero": num_fmt,
        "date": date_str,
        "heure": heure_str,
        "bleus": sorted(nums[:7]),
        "jaunes": sorted(nums[7:12]),
        "source": "Manuel",
    }

    with _mem_lock:
        _mem_cache["tirages"] = _fusionner_tirages(_mem_cache["tirages"], [nouveau])
        sauvegarder_cache(_mem_cache["tirages"])
        tirages = list(_mem_cache["tirages"])

    return jsonify({"ok": True, "tirages": tirages[:600]})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
