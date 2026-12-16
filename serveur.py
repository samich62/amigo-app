import os, json, time, threading, re, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER_DB = os.path.join(DOSSIER, "historique_amigo.json")
URL_SOURCE = "https://reducmiz.com"

def charger_db():
    if os.path.exists(FICHIER_DB):
        try:
            with open(FICHIER_DB, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def sauvegarder_db(data):
    with open(FICHIER_DB, "w", encoding="utf-8") as f:
        json.dump(data, f)

tirages_db = charger_db()

def lire_vrais_tirages():
    try:
        r = requests.get(URL_SOURCE, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if r.status_code != 200:
            return []
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        motif = r"numéros bleus\s+([\d\s]{10,30})\s+numéros jaunes\s+([\d\s]{8,25})"
        trouves = re.findall(motif, txt)
        resultats = []
        for bleus_str, jaunes_str in reversed(trouves):
            bleus = [int(n) for n in bleus_str.split() if n.isdigit()]
            jaunes = [int(n) for n in jaunes_str.split() if n.isdigit()]
            nums = bleus + jaunes
            if len(nums) == 12 and len(set(nums)) == 12 and all(1 <= n <= 28 for n in nums):
                resultats.append(nums)
        return resultats
    except Exception:
        return []

def actualiser():
    global tirages_db
    nouveaux = lire_vrais_tirages()
    ajouts = 0
    for t in nouveaux:
        if not tirages_db or t not in tirages_db[-50:]:
            tirages_db.append(t)
            ajouts += 1
    if ajouts > 0:
        sauvegarder_db(tirages_db)

@app.route("/")
def accueil():
    return send_from_directory(DOSSIER, "index.html")

@app.route("/api/tirages")
def api():
    actualiser()
    return jsonify({"total": len(tirages_db), "tirages": tirages_db})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
