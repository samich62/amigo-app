import os, json, re, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER_DB = os.path.join(DOSSIER, "historique_amigo.json")

HEADERS_NAVIGATEUR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://google.fr"
}

def charger_db():
    if os.path.exists(FICHIER_DB):
        try:
            with open(FICHIER_DB, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def sauvegarder_db(data):
    try:
        with open(FICHIER_DB, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception as e:
        print("Erreur sauvegarde :", e)

tirages_db = charger_db()

def lire_source_1():
    """Source principale : ReducMiz (500 derniers tirages)."""
    try:
        url = "https://reducmiz.com"
        r = requests.get(url, headers=HEADERS_NAVIGATEUR, timeout=15)
        print(f"[Source 1] Statut HTTP : {r.status_code}")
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
        print(f"[Source 1] Tirages extraits : {len(resultats)}")
        return resultats
    except Exception as e:
        print("[Source 1] Erreur :", e)
        return []

def lire_source_2():
    """Source de secours : extraction générique de tirages de 12 numéros (1-28)."""
    try:
        url = "https://lesbonsnumeros.com"
        r = requests.get(url, headers=HEADERS_NAVIGATEUR, timeout=15)
        print(f"[Source 2] Statut HTTP : {r.status_code}")
        if r.status_code != 200:
            return []
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        blocs = re.findall(r'(?:\b(?:[1-9]|1[0-9]|2[0-8])\b[\s\-;,]+){11}\b(?:[1-9]|1[0-9]|2[0-8])\b', txt)
        resultats = []
        for b in reversed(blocs):
            nums = [int(n) for n in re.findall(r'\d+', b)]
            if len(nums) == 12 and len(set(nums)) == 12:
                resultats.append(nums)
        print(f"[Source 2] Tirages extraits : {len(resultats)}")
        return resultats
    except Exception as e:
        print("[Source 2] Erreur :", e)
        return []

def actualiser():
    global tirages_db
    nouveaux = lire_source_1()
    if not nouveaux:
        nouveaux = lire_source_2()

    ajouts = 0
    for t in nouveaux:
        if not tirages_db or t not in tirages_db[-50:]:
            tirages_db.append(t)
            ajouts += 1
    if ajouts > 0:
        sauvegarder_db(tirages_db)
        print(f"[DB] +{ajouts} tirages ajoutés (Total : {len(tirages_db)})")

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
