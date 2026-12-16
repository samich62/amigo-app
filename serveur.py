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

def extraire_depuis_url(url, nom_source):
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return [], "", 0
        txt = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)

        # Format 1 : Numéro de tirage + HH:MM + 12 boules (LesBonsNumeros / Tirage-Gagnant)
        motif = r'\b(\d{1,3})\s+(\d{2}:\d{2})\s+((?:(?:[1-9]|1[0-9]|2[0-8])\s+){11}(?:[1-9]|1[0-9]|2[0-8]))\b'
        blocs = re.findall(motif, txt)
        if blocs:
            resultats = []
            info_recent = ""
            max_num = 0
            for idx, (num_tirage, heure_tirage, boules_str) in enumerate(blocs):
                nums = [int(n) for n in boules_str.split()]
                if len(nums) == 12 and len(set(nums)) == 12:
                    if idx == 0:
                        max_num = int(num_tirage)
                        info_recent = f"Tirage n°{num_tirage} à {heure_tirage} ({nom_source})"
                    resultats.append(nums)
            return list(reversed(resultats)), info_recent, max_num

        # Format 2 : ReducMiz (7 bleus + 5 jaunes)
        motif_rm = r"numéros bleus\s+([\d\s]{10,30})\s+numéros jaunes\s+([\d\s]{8,25})"
        trouves_rm = re.findall(motif_rm, txt)
        if trouves_rm:
            resultats = []
            for bleus_str, jaunes_str in reversed(trouves_rm):
                bleus = [int(n) for n in bleus_str.split() if n.isdigit()]
                jaunes = [int(n) for n in jaunes_str.split() if n.isdigit()]
                nums = bleus + jaunes
                if len(nums) == 12 and len(set(nums)) == 12 and all(1 <= n <= 28 for n in nums):
                    resultats.append(nums)
            return resultats, f"Direct ({nom_source})", len(resultats)

        return [], "", 0
    except Exception as e:
        print(f"[{nom_source}] Erreur :", e)
        return [], "", 0

def actualiser():
    global tirages_db, dernier_info
    sources = [
        ("https://lesbonsnumeros.com" + "/amigo/", "LBN"),
        ("https://tirage-gagnant.com" + "/amigo/resultats/", "TG"),
        ("https://reducmiz.com" + "/resultat_fdj.php?jeu=amigo&nb=200", "RM")
    ]

    meilleur_liste = []
    meilleur_info = ""
    meilleur_score = -1

    for url, nom in sources:
        liste, info, num_tirage = extraire_depuis_url(url, nom)
        if liste and num_tirage > meilleur_score:
            meilleur_score = num_tirage
            meilleur_liste = liste
            meilleur_info = info

    if meilleur_liste:
        tirages_db = meilleur_liste
        dernier_info = meilleur_info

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
