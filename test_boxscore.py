"""1 seule requête : montre comment une feuille de match (box-score) est rangée."""
import os, json, time
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
MATCH = 1319241408   # match vu dans ton journal
TEAM = 1344513       # équipe à domicile de ce match
r = requests.get(f"https://soccer.highlightly.net/box-score/{MATCH}", headers={"x-rapidapi-key": KEY}, timeout=30)
print("statut:", r.status_code, "| reste/jour:", r.headers.get("x-ratelimit-requests-remaining"))
j = r.json()

def tree(o, path="racine", depth=0):
    pad = "  " * depth
    if isinstance(o, dict):
        cles = list(o.keys())
        print(f"{pad}{path}: objet, clés = {cles[:14]}")
        if "id" in o and "name" in o and "statistics" in o:
            return
        for k, v in o.items():
            if isinstance(v, (dict, list)) and depth < 4:
                tree(v, k, depth + 1)
    elif isinstance(o, list):
        print(f"{pad}{path}: liste de {len(o)}")
        if o and depth < 4:
            tree(o[0], path + "[0]", depth + 1)
    else:
        print(f"{pad}{path} = {str(o)[:60]}")

tree(j)
txt = json.dumps(j)
print("\nL'identifiant de l'équipe", TEAM, "apparaît dans la réponse :", str(TEAM) in txt)
