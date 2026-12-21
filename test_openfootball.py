"""Lecture seule : à quoi ressemblent les fichiers openfootball de la Bundesliga 2 (matchs, scores, fraîcheur) ?"""
import json
import requests

BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"


def ft(m):
    """Score final sous forme [domicile, extérieur], ou None si absent."""
    if not isinstance(m, dict):
        return None
    s = m.get("score")
    if isinstance(s, dict):
        s = s.get("ft")
    return s if isinstance(s, list) and len(s) == 2 else None


def voir(saison, code):
    url = f"{BASE}/{saison}/{code}.json"
    r = requests.get(url, timeout=60)
    print(f"\n== {saison} / {code} -> HTTP {r.status_code}")
    if r.status_code != 200:
        return
    j = r.json()
    print("clés :", list(j.keys()) if isinstance(j, dict) else type(j).__name__)
    ms = (j.get("matches") if isinstance(j, dict) else j) or []
    print("nombre de matchs :", len(ms))
    if ms:
        print("exemple brut :", json.dumps(ms[0], ensure_ascii=False))
    avec = [m for m in ms if ft(m)]
    print("matchs avec score final :", len(avec))
    formes = {}
    for m in ms:
        s = m.get("score") if isinstance(m, dict) else "pas-un-dict"
        formes[type(s).__name__] = formes.get(type(s).__name__, 0) + 1
    print("formes du champ score :", formes)
    if avec:
        dern = max(avec, key=lambda m: m.get("date", ""))
        print("dernier match avec score :", json.dumps(dern, ensure_ascii=False))
    futurs = [m for m in ms if isinstance(m, dict) and not ft(m)]
    print("matchs sans score :", len(futurs))
    if futurs:
        print("premier match sans score :", json.dumps(min(futurs, key=lambda m: m.get("date", "")), ensure_ascii=False))
    noms = sorted({m.get("team1") for m in ms if isinstance(m, dict) and isinstance(m.get("team1"), str)})
    print("équipes :", noms)


for saison in ("2026-27", "2025-26", "2024-25"):
    try:
        voir(saison, "de.2")
    except Exception as e:
        print("  ERREUR", saison, e)
for code in ("es.2", "it.2", "en.2"):          # codes probables des autres ligues (juste pour vérifier)
    try:
        voir("2025-26", code)
    except Exception as e:
        print("  ERREUR", code, e)
