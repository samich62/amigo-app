import os
import re
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
from bs4 import BeautifulSoup

app = Flask(__name__, static_folder=".")
CORS(app)

DATA_FILE = "historique_amigo.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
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
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(tirages[:500], f, ensure_ascii=False)
    except Exception:
        pass

def calculer_heure_theorique(num_str):
    try:
        num = int(num_str)
        if 1 <= num <= 250:
            total_min = (6 * 60) + (num - 1) * 5
            hh = (total_min // 60) % 24
            mm = total_min % 60
            return f"{hh:02d}:{mm:02d}"
    except Exception:
        pass
    return ""

def source_reducmiz():
    url = "https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&nb=100"
    r = requests.get(url, headers=HEADERS, timeout=6)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)

    pattern = re.compile(
        r"(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})\s+tirage\s+(\d+)\s+les\s+7\s+numéros\s+bleus\s+([\d\s]+?)\s+numéros\s+jaunes\s+([\d\s]+?)(?=\s+date/numéro|\s+#|$)",
        re.IGNORECASE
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
                "source": "ReducMiz"
            })
    return tirages

def source_fdj():
    url = "https://www.fdj.fr/jeux-de-tirage/amigo/resultats"
    r = requests.get(url, headers=HEADERS, timeout=6)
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
                "source": "FDJ"
            })
    return tirages

def source_secretsdujeu():
    url = "https://www.lesbonsnumeros.com/amigo/resultats/"
    r = requests.get(url, headers=HEADERS, timeout=6)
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
                "source": "LBN"
            })
    return tirages

def cle_tri(t):
    date_s = t.get("date", "")
    try:
        dt = datetime.strptime(date_s, "%d/%m/%Y").strftime("%Y-%m-%d")
    except Exception:
        dt = "0000-00-00"
    num_s = str(t.get("numero", "0")).zfill(4)
    return (dt, num_s)

def recuperer_toutes_sources():
    anciens = {t["id"]: t for t in charger_cache() if "id" in t}
    nouveaux = []

    sources = [source_reducmiz, source_fdj, source_secretsdujeu]
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(fn) for fn in sources]
        for future in as_completed(futures, timeout=8):
            try:
                res = future.result()
                if res:
                    nouveaux.extend(res)
            except Exception:
                continue

    for t in nouveaux:
        anciens[t["id"]] = t

    liste_finale = list(anciens.values())
    liste_finale.sort(key=cle_tri, reverse=True)
    if liste_finale:
        sauvegarder_cache(liste_finale)
    return liste_finale

@app.route("/")
def index():
    return send_from_directory(".", "index.html")

@app.route("/ping")
def ping():
    return jsonify({"status": "ok"})

@app.route("/api/tirages", methods=["GET"])
def get_tirages():
    tirages = recuperer_toutes_sources()
    return jsonify({
        "status": "ok",
        "count": len(tirages),
        "dernier": tirages[0] if tirages else None,
        "tirages": tirages
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
