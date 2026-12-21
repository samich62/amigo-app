import os
import re
import json
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from bs4 import BeautifulSoup

app = Flask(__name__, static_folder='.')
CORS(app)

DATA_FILE = "historique_amigo.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9"
}

def charger_cache():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def sauvegarder_cache(tirages):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(tirages[:500], f, ensure_ascii=False)
    except Exception:
        pass

def source_reducmiz():
    url = "https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&nb=100"
    r = requests.get(url, headers=HEADERS, timeout=5)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)
    
    # Recherche : date/numéro du tirage ... tirage 084 ... les 7 numéros bleus 2 6 12... numéros jaunes 5 7 8...
    pattern = re.compile(
        r"(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})\s+tirage\s+(\d+)\s+les\s+7\s+numéros\s+bleus\s+([\d\s]+?)\s+numéros\s+jaunes\s+([\d\s]+?)(?=\s+date/numéro|\s+#|$)",
        re.IGNORECASE
    )
    tirages = []
    for m in pattern.finditer(texte):
        date_str, heure_str, num_tirage, bleus_str, jaunes_str = m.groups()
        bleus = [int(x) for x in bleus_str.split() if x.isdigit()][:7]
        jaunes = [int(x) for x in jaunes_str.split() if x.isdigit()][:5]
        if len(bleus) == 7 and len(jaunes) == 5:
            tirages.append({
                "id": f"{date_str}_{num_tirage}",
                "numero": num_tirage.zfill(3),
                "date": date_str,
                "heure": heure_str,
                "bleus": sorted(bleus),
                "jaunes": sorted(jaunes),
                "source": "ReducMiz"
            })
    return tirages

def source_fdj():
    url = "https://www.fdj.fr/jeux-de-tirage/amigo/resultats"
    r = requests.get(url, headers=HEADERS, timeout=5)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    texte = soup.get_text(" ", strip=True)
    
    pattern = re.compile(r"Tirage\s+n°\s*(\d+)\s+\d+\s+((?:\d+\s+){12})")
    tirages = []
    for m in pattern.finditer(texte):
        num_tirage = m.group(1).zfill(3)
        nums = [int(x) for x in m.group(2).split() if x.isdigit()]
        if len(nums) == 12:
            tirages.append({
                "id": f"FDJ_{num_tirage}",
                "numero": num_tirage,
                "date": "Aujourd'hui",
                "heure": "",
                "bleus": sorted(nums[:7]),
                "jaunes": sorted(nums[7:12]),
                "source": "FDJ"
            })
    return tirages

def recuperer_toutes_sources():
    anciens = {t["id"]: t for t in charger_cache()}
    nouveaux = []
    
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(source_reducmiz), executor.submit(source_fdj)]
        for future in as_completed(futures, timeout=6):
            try:
                res = future.result()
                if res:
                    nouveaux.extend(res)
            except Exception:
                continue

    for t in nouveaux:
        anciens[t["id"]] = t

    liste_finale = list(anciens.values())
    # Tri du plus récent au plus ancien
    liste_finale.sort(key=lambda x: (x.get("date", ""), x.get("numero", "")), reverse=True)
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
