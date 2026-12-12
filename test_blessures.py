"""Test lecture seule : blessures par joueur chez Highlightly (v2, dates corrigées)."""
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

def to_date(s):
    """'31.01.2025' -> date ; None si vide ou illisible"""
    if not s: return None
    s = str(s)[:10]
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None

assert KEY, "HIGHLIGHTLY_KEY manquant"
today = datetime.now(timezone.utc).date()

print("\n=== 1. Championnat ===")
lg = rows(get("/leagues", countryName="England", leagueName="Premier League", limit=3))
lid = lg[0]["id"] if lg else None
print("   id:", lid)

print("\n=== 2. Un match récent ===")
ms = rows(get("/matches", leagueId=lid, season=2025, limit=20)) if lid else []
mid = ms[0].get("id") if ms else None
print("   matchs reçus:", len(ms), "| id retenu:", mid)

print("\n=== 3. Joueurs du match ===")
players = []
if mid:
    find_players(get(f"/box-score/{mid}"), players)
print("   joueurs trouvés:", len(players))

print("\n=== 4. Fiches joueurs : blessures ===")
vus = avec_hist = actuelles = 0
for p in players[:10]:
    f = get(f"/players/{p['id']}")
    if isinstance(f, list): f = f[0] if f else None
    if not f: continue
    vus += 1
    inj = f.get("injuries") or []
    if inj: avec_hist += 1
    cur = []
    for i in inj:
        fin = to_date(i.get("toDate"))
        if fin is None or fin >= today:
            cur.append(i)
    dates = [to_date(i.get("toDate")) for i in inj if to_date(i.get("toDate"))]
    derniere = max(dates).isoformat() if dates else "?"
    if cur: actuelles += 1
    print(f"   {f.get('fullName') or f.get('name')}: {len(inj)} blessures, fin la plus récente: {derniere}, en cours: {len(cur)}")
    for i in cur[:2]:
        print("     EN COURS:", short(i, 250))
print(f"\nBilan : {vus} fiches lues, {avec_hist} avec un historique, {actuelles} blessés en cours (date de fin vide ou dans le futur).")
print(f"Total requêtes utilisées : {n}")
