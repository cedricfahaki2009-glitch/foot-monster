"""Test lecture seule de Highlightly : compos, notes, profondeur d'historique."""
import os, json, time
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
BASE = "https://soccer.highlightly.net"
H = {"x-rapidapi-key": KEY}
n = 0

def get(path, **params):
    global n
    n += 1
    time.sleep(1.2)
    r = requests.get(BASE + path, headers=H, params=params, timeout=30)
    print(f"[{n}] GET {path} {params} -> {r.status_code}  (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})")
    if r.status_code != 200:
        print("   ", r.text[:200])
        return None
    return r.json()

def rows(j):
    if j is None: return []
    return j.get("data", j) if isinstance(j, dict) else j

def short(o, k=500):
    return json.dumps(o, ensure_ascii=False)[:k]

assert KEY, "HIGHLIGHTLY_KEY manquant"

print("\n=== 1. Profondeur d'historique (Premier League) ===")
mid = None
for season in (2025, 2023, 2021, 2019):
    j = get("/matches", leagueName="Premier League", season=season, limit=5)
    d = rows(j)
    print(f"   saison {season}: {len(d)} matchs reçus")
    if d:
        print("   exemple:", short(d[0], 350))
        if mid is None and season == 2025:
            mid = d[0].get("id")

print("\n=== 2. Compos d'un match ===")
if mid:
    j = get(f"/lineups/{mid}")
    if j:
        for side in ("homeTeam", "awayTeam"):
            t = j.get(side) or {}
            print("  ", side, t.get("name"), "formation", t.get("formation"), "titulaires:", len(t.get("initialLineup") or []))
        print("   exemple joueur:", short(((j.get("homeTeam") or {}).get("initialLineup") or [None])[0], 300))

print("\n=== 3. Notes de match (box-score) ===")
if mid:
    j = get(f"/box-score/{mid}")
    if j:
        print("   début:", short(j, 900))
        txt = json.dumps(j)
        print("   matchRating présent :", "matchRating" in txt)

print("\n=== 4. Même test sur une saison ancienne ===")
j = get("/matches", leagueName="La Liga", season=2022, limit=3)
d = rows(j)
if d:
    old = d[0].get("id")
    l = get(f"/lineups/{old}")
    print("   compos saison 2022 dispo :", bool(l and (l.get("homeTeam") or {}).get("initialLineup")))
    b = get(f"/box-score/{old}")
    print("   notes saison 2022 dispo :", bool(b and "matchRating" in json.dumps(b)))
else:
    print("   aucun match reçu pour La Liga 2022")

print(f"\nTotal requêtes utilisées : {n}")
