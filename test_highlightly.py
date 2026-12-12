"""Test lecture seule v2 : bons championnats, historique, notes par joueur."""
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
    print(f"[{n}] GET {path} {params} -> {r.status_code} (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})")
    if r.status_code != 200:
        print("   ", r.text[:200]); return None
    return r.json()

def rows(j):
    if j is None: return []
    return j.get("data", j) if isinstance(j, dict) else j

def short(o, k=500):
    return json.dumps(o, ensure_ascii=False)[:k]

def find_ratings(o, out):
    """cherche tous les objets joueur qui ont un matchRating"""
    if isinstance(o, dict):
        if "matchRating" in o: out.append(o)
        for v in o.values(): find_ratings(v, out)
    elif isinstance(o, list):
        for v in o: find_ratings(v, out)

assert KEY, "HIGHLIGHTLY_KEY manquant"
LIGUES = [("England", "Premier League"), ("Spain", "La Liga"), ("France", "Ligue 1")]

print("\n=== 1. Championnats (par pays) ===")
ids = {}
for pays, nom in LIGUES:
    d = rows(get("/leagues", countryName=pays, leagueName=nom, limit=5))
    for l in d:
        print("   ", short({k: l.get(k) for k in ("id", "name", "countryName", "season", "seasons")}, 300))
    if d: ids[nom] = d[0].get("id")
print("   ids retenus:", ids)

print("\n=== 2. Historique par saison (Premier League) ===")
sample = {}
for season in (2025, 2023, 2021, 2019, 2017):
    d = rows(get("/matches", leagueId=ids.get("Premier League"), season=season, limit=5)) if ids.get("Premier League") else []
    print(f"   saison {season}: {len(d)} matchs")
    if d:
        sample[season] = d[0]
        print("   exemple:", short({k: d[0].get(k) for k in ("id", "date", "homeTeam", "awayTeam", "state")}, 300))

print("\n=== 3. Compos + notes sur des matchs terminés ===")
for season in (2025, 2021):
    m = sample.get(season)
    if not m: continue
    mid = m.get("id")
    l = get(f"/lineups/{mid}")
    if l:
        h = l.get("homeTeam") or {}
        print(f"   [{season}] compos: titulaires domicile = {len(h.get('initialLineup') or [])}, formation = {h.get('formation')}")
    b = get(f"/box-score/{mid}")
    if b:
        out = []; find_ratings(b, out)
        notes = [p.get("matchRating") for p in out if p.get("matchRating") is not None]
        print(f"   [{season}] joueurs avec note: {len(notes)}  (ex: {notes[:8]})")
        if out: print("   exemple joueur:", short(out[0], 400))

print(f"\nTotal requêtes utilisées : {n}")
