"""Test lecture seule : blessures par joueur chez Highlightly."""
import os, json, time
from datetime import datetime, timezone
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

def find_players(o, out):
    if isinstance(o, dict):
        if "id" in o and "name" in o and "statistics" in o: out.append(o)
        for v in o.values(): find_players(v, out)
    elif isinstance(o, list):
        for v in o: find_players(v, out)

assert KEY, "HIGHLIGHTLY_KEY manquant"
today = datetime.now(timezone.utc).date().isoformat()

print("\n=== 1. Championnat ===")
lg = rows(get("/leagues", countryName="England", leagueName="Premier League", limit=3))
for l in lg: print("  ", short({k: l.get(k) for k in ("id", "name", "countryName")}, 200))
lid = lg[0]["id"] if lg else None

print("\n=== 2. Un match récent terminé ===")
ms = rows(get("/matches", leagueId=lid, season=2025, limit=20)) if lid else []
done = [m for m in ms if str((m.get("state") or {}).get("description", "")).lower() in ("finished", "full time", "ft")] or ms
print("   matchs reçus:", len(ms), "| terminés:", len(done))
mid = done[0].get("id") if done else None
if done: print("   ", short({k: done[0].get(k) for k in ("id", "date", "homeTeam", "awayTeam", "state")}, 300))

print("\n=== 3. Joueurs du match ===")
players = []
if mid:
    find_players(get(f"/box-score/{mid}"), players)
print("   joueurs trouvés:", len(players))

print("\n=== 4. Fiches joueurs : blessures ===")
vus, actuelles, avec_hist = 0, 0, 0
for p in players[:10]:
    f = get(f"/players/{p['id']}")
    if isinstance(f, list): f = f[0] if f else None
    if not f: continue
    vus += 1
    inj = f.get("injuries") or []
    if inj: avec_hist += 1
    cur = [i for i in inj if not i.get("toDate") or str(i.get("toDate"))[:10] >= today]
    if cur: actuelles += 1
    print(f"   {f.get('fullName') or f.get('name')}: {len(inj)} blessures dans l'historique, en cours: {len(cur)}")
    if inj: print("     dernière:", short(inj[-1] if not cur else cur[0], 250))
print(f"\nBilan : {vus} fiches lues, {avec_hist} avec un historique de blessures, {actuelles} blessés en cours.")
print(f"Total requêtes utilisées : {n}")
