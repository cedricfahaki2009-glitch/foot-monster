"""3 requêtes : forme réelle des matchs de coupe chez Highlightly."""
import os, json, time
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
BASE = "https://soccer.highlightly.net"
H = {"x-rapidapi-key": KEY}


def get(path, **params):
    time.sleep(1.2)
    r = requests.get(BASE + path, headers=H, params=params, timeout=30)
    print(f"GET {path} {params} -> {r.status_code} (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})")
    if r.status_code != 200:
        print(r.text[:200]); return []
    j = r.json()
    return j.get("data", j) if isinstance(j, dict) else j


ms = get("/matches", leagueId=122477, season=2025, limit=100)
print("Copa del Rey 2025, page 1 :", len(ms), "matchs")
print("\n--- un match terminé (brut) ---")
print(json.dumps(next((m for m in ms if (m.get("state") or {}).get("description") == "Finished"), ms[0]), ensure_ascii=False)[:900])
print("\n--- un match après prolongation (brut) ---")
print(json.dumps(next((m for m in ms if "extra" in str((m.get("state") or {}).get("description", "")).lower()), {}), ensure_ascii=False)[:900])
print("\n--- un match après tirs au but (brut) ---")
print(json.dumps(next((m for m in ms if "penalt" in str((m.get("state") or {}).get("description", "")).lower()), {}), ensure_ascii=False)[:900])

p2 = get("/matches", leagueId=122477, season=2025, limit=100, offset=100)
print("\nCopa del Rey 2025, page 2 (offset=100) :", len(p2), "matchs")

fa = get("/matches", leagueId=39079, season=2026, limit=3)
print("\nFA Cup 39079 (3 matchs) :")
for m in fa:
    print("  ", json.dumps({"home": (m.get("homeTeam") or {}).get("name"), "away": (m.get("awayTeam") or {}).get("name"),
                            "country": m.get("country"), "league": m.get("league"), "round": m.get("round")}, ensure_ascii=False)[:300])
