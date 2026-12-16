import os, json, re, time, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER_DB = os.path.join(DOSSIER, "historique_amigo.json")

HEADERS_NAVIGATEUR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache"
}

tirages_db = []

def lire_tirages_direct():
    try:
        # Ajout d'un paramètre anti-cache pour forcer la page la plus récente
        url = f"https://lesbonsnumeros.com{int(time.time())}"
        r = requests.get(url, headers=HEADERS_NAVIGATEUR, timeout=15)
        if r.status_code != 200:
            return []
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        blocs = re.findall(r'(?:\b(?:[1-9]|1[0-9]|2[0-8])\b[\s\-;,]+){11}\b(?:[1-9]|1[0-9]|2[0-8])\b', txt)
        
        resultats = []
        for b in blocs:
            nums = [int(n) for n in re.findall(r'\d+', b)]
            if len(nums) == 12 and len(set(nums)) == 12 and nums not in resultats:
                resultats.append(nums)
        
        # Sur lesbonsnumeros, le tirage le plus récent est affiché en PREMIER (en haut).
        # On inverse donc la liste pour que le plus récent soit tout à la FIN de tirages_db.
        return list(reversed(resultats))
    except Exception as e:
        print("Erreur lecture :", e)
        return []

def actualiser():
    global tirages_db
    frais = lire_tirages_direct()
    if not frais:
        return
    if not tirages_db:
        tirages_db = frais
    else:
        for t in frais:
            if t not in tirages_db[-15:]:
                tirages_db.append(t)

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
