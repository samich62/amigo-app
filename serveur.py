import os, re, time, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DOSSIER = os.path.dirname(os.path.abspath(__file__))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache"
}

tirages_db = []

def lire_tirages_du_jour():
    try:
        # Assemblage de l'URL complète de la page Amigo du jour
        url = "https://www.lesbonsnumeros.com" + "/amigo/"
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return []
        
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        
        # Extraction de tous les tirages numérotés (ex: 140 14:45 suivi des 12 boules)
        motif = r'\b\d{1,3}\s+\d{2}:\d{2}\s+((?:(?:[1-9]|1[0-9]|2[0-8])\s+){11}(?:[1-9]|1[0-9]|2[0-8]))\b'
        blocs = re.findall(motif, txt)

        resultats = []
        for b in blocs:
            nums = [int(n) for n in b.split()]
            if len(nums) == 12 and len(set(nums)) == 12:
                resultats.append(nums)

        # Le tirage le plus récent (ex: 140 14:45) est en haut : on inverse pour le mettre tout à la fin
        return list(reversed(resultats))
    except Exception as e:
        print("Erreur lecture :", e)
        return []

def actualiser():
    global tirages_db
    frais = lire_tirages_du_jour()
    if frais:
        tirages_db = frais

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
