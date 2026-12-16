import os, re, time, requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DOSSIER = os.path.dirname(os.path.abspath(__file__))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0"
}

tirages_db = []
dernier_info = ""

def lire_tirages_du_jour():
    try:
        url = "https://lesbonsnumeros.com" + "/amigo/"
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return [], ""
        
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
        
        # Capture le numéro de tirage, l'heure (ex: 195 19:25) et les 12 boules
        motif = r'\b(\d{1,3})\s+(\d{2}:\d{2})\s+((?:(?:[1-9]|1[0-9]|2[0-8])\s+){11}(?:[1-9]|1[0-9]|2[0-8]))\b'
        blocs = re.findall(motif, txt)

        resultats = []
        info_recent = ""
        for idx, (num_tirage, heure_tirage, boules_str) in enumerate(blocs):
            nums = [int(n) for n in boules_str.split()]
            if len(nums) == 12 and len(set(nums)) == 12:
                if idx == 0:
                    info_recent = f"Tirage n°{num_tirage} à {heure_tirage}"
                resultats.append(nums)

        return list(reversed(resultats)), info_recent
    except Exception as e:
        print("Erreur lecture :", e)
        return [], ""

def actualiser():
    global tirages_db, dernier_info
    frais, info = lire_tirages_du_jour()
    if frais:
        tirages_db = frais
        dernier_info = info

@app.route("/")
def accueil():
    return send_from_directory(DOSSIER, "index.html")

@app.route("/api/tirages")
def api():
    actualiser()
    return jsonify({
        "total": len(tirages_db),
        "tirages": tirages_db,
        "dernier_info": dernier_info
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
