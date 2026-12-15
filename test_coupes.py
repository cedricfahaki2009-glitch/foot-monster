"""Test lecture seule : Highlightly couvre-t-il les coupes et les compétitions africaines ?"""
import os, json, time
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
BASE = "https://soccer.highlightly.net"
H = {"x-rapidapi-key": KEY}
n = 0
CIBLES = ["Copa del Rey", "FA Cup", "Coupe de France", "DFB Pokal", "Africa Cup of Nations",
          "CAF Champions League", "World Cup"]


def get(path, **params):
    global n
    if n >= 24:
        print("  (limite de sécurité atteinte)"); return None
    n += 1
    time.sleep(1.2)
    r = requests.get(BASE + path, headers=H, params=params, timeout=30)
    print(f"[{n}] GET {path} {params} -> {r.status_code} (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})")
    if r.status_code != 200:
        print("   ", r.text[:150]); return None
    return r.json()


def rows(j):
    if j is None: return []
    return j.get("data", j) if isinstance(j, dict) else j


assert KEY, "HIGHLIGHTLY_KEY manquant"
for nom in CIBLES:
    print(f"\n=== {nom} ===")
    ls = rows(get("/leagues", leagueName=nom, limit=10))
    for l in ls[:6]:
        print("   ", json.dumps({k: l.get(k) for k in ("id", "name", "countryName", "season")}, ensure_ascii=False)[:200])
    if not ls:
        print("   rien trouvé"); continue
    lid = ls[0]["id"]
    for season in (2026, 2025):
        ms = rows(get("/matches", leagueId=lid, season=season, limit=100))
        etats = {}
        for m in ms:
            e = str((m.get("state") or {}).get("description", "?"))
            etats[e] = etats.get(e, 0) + 1
        dates = sorted(str(m.get("date"))[:10] for m in ms)
        print(f"   saison {season}: {len(ms)} matchs, états {etats}, du {dates[0] if dates else '-'} au {dates[-1] if dates else '-'}")
print("\nRequêtes utilisées :", n)
