import os, json, time, threading, re, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=BASE_DIR)
CORS(app)

FICHIER_DB = os.path.join(BASE_DIR, "historique_amigo.json")
URL_SOURCE = "https://www.reducmiz.com/resultat_fdj.php?jeu=amigo&nb=500"

def charger_db():
    if os.path.exists(FICHIER_DB):
        try:
            with open(FICHIER_DB, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []
    return []

def sauvegarder_db(data):
    with open(FICHIER_DB, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

def extraire_nums(item):
    if isinstance(item, dict):
        return item.get("nums") or []
    return item if isinstance(item, list) else []

tirages_db = charger_db()

def lire_vrais_tirages():
    try:
        r = requests.get(
            URL_SOURCE,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        if r.status_code != 200:
            return []
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        motif = r"(?:Tirage\s*n°?\s*([A-Za-z0-9-]+)\s*)?numéros bleus\s+([\d\s]{10,30})\s+numéros jaunes\s+([\d\s]{8,25})"
        trouves = re.findall(motif, txt, flags=re.IGNORECASE)
        resultats = []
        for numero, bleus_str, jaunes_str in reversed(trouves):
            bleus = [int(n) for n in bleus_str.split() if n.isdigit()]
            jaunes = [int(n) for n in jaunes_str.split() if n.isdigit()]
            nums = bleus + jaunes
            if len(nums) == 12 and len(set(nums)) == 12 and all(1 <= n <= 28 for n in nums):
                resultats.append({
                    "numero": numero.strip() if numero else None,
                    "nums": nums,
                })
        return resultats
    except Exception as e:
        print("Erreur récupération :", e)
        return []

def boucle_auto():
    global tirages_db
    while True:
        nouveaux = lire_vrais_tirages()
        recent_nums = [extraire_nums(x) for x in tirages_db[-50:]]
        ajouts = 0
        for t in nouveaux:
            if t["nums"] and t["nums"] not in recent_nums:
                tirages_db.append(t)
                recent_nums.append(t["nums"])
                ajouts += 1
        if ajouts > 0:
            sauvegarder_db(tirages_db)
            print(f"+{ajouts} vrai(s) tirage(s) enregistré(s) ! Total : {len(tirages_db)}")
        time.sleep(300)

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/api/tirages")
def api():
    dernier = tirages_db[-1] if tirages_db else None
    dernier_numero = dernier.get("numero") if isinstance(dernier, dict) else None
    return jsonify({
        "total": len(tirages_db),
        "dernier_numero": dernier_numero,
        "tirages": tirages_db,
    })

if __name__ == "__main__":
    threading.Thread(target=boucle_auto, daemon=True).start()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
