"""Collecte des cotes réelles (The Odds API), retire la marge, associe aux matchs du robot."""
import os, re, sys, time, unicodedata
from datetime import datetime
import requests

KEY = os.environ.get("ODDS_API_KEY", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SBK = os.environ.get("SUPABASE_SERVICE_KEY", "")
SPORTS = {"PL": "soccer_epl", "FL1": "soccer_france_ligue_one", "PD": "soccer_spain_la_liga",
          "SA": "soccer_italy_serie_a", "BL1": "soccer_germany_bundesliga",
          "PPL": "soccer_portugal_primeira_liga", "ELC": "soccer_efl_champ",, "DED": "soccer_netherlands_eredivisie"}
H = {"apikey": SBK, "Authorization": "Bearer " + SBK, "Content-Type": "application/json"}
STOP = {"fc", "afc", "cf", "ac", "as", "sc", "us", "ssc", "rc", "rcd", "ud", "cd", "ca", "sv", "vfb", "vfl",
        "tsg", "fsv", "1", "04", "05", "96", "de", "the", "1899", "1909", "hsc", "calcio", "club", "real", "ssd"}

def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return {t for t in re.findall(r"[a-z0-9]+", s) if t not in STOP}

def same(a, b):
    x, y = norm(a), norm(b)
    if not x or not y: return False
    if x <= y or y <= x: return True
    return len(x & y) / min(len(x), len(y)) >= 0.5 and len(x & y) >= 1

def devig2(a, b):
    s = 1 / a + 1 / b
    return (1 / a) / s, (1 / b) / s, s - 1

def devig3(a, b, c):
    s = 1 / a + 1 / b + 1 / c
    return (1 / a) / s, (1 / b) / s, (1 / c) / s, s - 1

def get_odds(sport):
    r = requests.get(f"https://api.the-odds-api.com/v4/sports/{sport}/odds/",
                     params={"apiKey": KEY, "regions": "eu", "markets": "h2h,totals", "oddsFormat": "decimal"},
                     timeout=30)
    print("  crédits restants :", r.headers.get("x-requests-remaining"), flush=True)
    r.raise_for_status()
    return r.json()

def summarize_event(ev):
    """Moyenne des probabilités sans marge sur tous les bookmakers."""
    h2h, ou, margins = [], [], []
    for bk in ev.get("bookmakers", []):
        for mk in bk.get("markets", []):
            o = {x["name"] + str(x.get("point", "")): x["price"] for x in mk["outcomes"]}
            try:
                if mk["key"] == "h2h":
                    ph, pa, pd_, m = devig3(o[ev["home_team"]], o[ev["away_team"]], o["Draw"])
                    h2h.append((ph, pd_, pa)); margins.append(m)
                elif mk["key"] == "totals" and "Over2.5" in o and "Under2.5" in o:
                    po, pu, m = devig2(o["Over2.5"], o["Under2.5"])
                    ou.append(po); margins.append(m)
            except (KeyError, ZeroDivisionError):
                continue
    if not h2h and not ou: return None
    avg = lambda L: sum(L) / len(L)
    row = {"n_books": len(h2h) or len(ou), "margin": round(avg(margins), 4)}
    if h2h:
        row["bk_home"], row["bk_draw"], row["bk_away"] = [round(avg([t[i] for t in h2h]), 4) for i in range(3)]
    if ou: row["bk_over25"] = round(avg(ou), 4)
    return row

def main():
    if not KEY:
        print("ODDS_API_KEY manquant"); sys.exit(1)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    r = requests.get(f"{SB}/rest/v1/predictions", headers=H, timeout=30,
                     params={"select": "match_id,competition,home,away,utc_date", "utc_date": "gte." + now, "limit": "1000"})
    r.raise_for_status()
    preds = r.json()
    print(len(preds), "matchs à venir dans la base")
    out, ok = [], 0
    for code, sport in SPORTS.items():
        mine = [p for p in preds if p["competition"] == code]
        if not mine: continue
        try:
            evs = get_odds(sport)
        except Exception as e:
            print(code, "erreur", e); continue
        time.sleep(2)
        for ev in evs:
            t = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
            for p in mine:
                d = abs((t - datetime.fromisoformat(p["utc_date"].replace("Z", "+00:00"))).total_seconds())
                if d < 12 * 3600 and same(ev["home_team"], p["home"]) and same(ev["away_team"], p["away"]):
                    row = summarize_event(ev)
                    if row:
                        row.update(match_id=p["match_id"], updated_at=now)
                        out.append(row); ok += 1
                    break
        print(code, ":", len(evs), "matchs côté bookmakers,", ok, "associés au total", flush=True)
    keys = ["match_id", "updated_at", "n_books", "margin", "bk_home", "bk_draw", "bk_away", "bk_over25"]
    out = list({row["match_id"]: row for row in out}.values())
    out = [{k: row.get(k) for k in keys} for row in out]
    if out:
        u = requests.post(f"{SB}/rest/v1/odds?on_conflict=match_id", timeout=30,
                          headers={**H, "Prefer": "resolution=merge-duplicates"}, json=out)
        print("écriture Supabase :", u.status_code, u.text[:200])
        u.raise_for_status()
    print("Terminé :", len(out), "matchs avec cotes.")

if __name__ == "__main__":
    main()
