"""Lecture seule : à quoi ressemblent les fichiers openfootball de la Bundesliga 2 (matchs, scores, fraîcheur) ?"""
import json
import requests

BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"


def voir(saison, code):
    url = f"{BASE}/{saison}/{code}.json"
    r = requests.get(url, timeout=60)
    print(f"\n== {saison} / {code} -> HTTP {r.status_code}")
    if r.status_code != 200:
        return
    j = r.json()
    print("clés :", list(j.keys()))
    ms = j.get("matches") or []
    print("nombre de matchs :", len(ms))
    if ms:
        print("exemple brut :", json.dumps(ms[0], ensure_ascii=False))
    avec = [m for m in ms if (m.get("score") or {}).get("ft")]
    print("matchs avec score final :", len(avec))
    if avec:
        dern = max(avec, key=lambda m: m.get("date", ""))
        print("dernier match avec score :", json.dumps(dern, ensure_ascii=False))
    futurs = [m for m in ms if not (m.get("score") or {}).get("ft")]
    if futurs:
        print("premier match sans score :", json.dumps(min(futurs, key=lambda m: m.get("date", "")), ensure_ascii=False))
    noms = sorted({m.get("team1") for m in ms if m.get("team1")})
    print("équipes :", noms)


for saison in ("2026-27", "2025-26", "2024-25"):
    voir(saison, "de.2")
for code in ("es.2", "it.2", "en.2"):          # codes probables des autres ligues (juste pour vérifier)
    voir("2025-26", code)
