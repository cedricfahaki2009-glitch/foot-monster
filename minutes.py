"""Collecte des minutes de buts (Highlightly) -> Supabase. Quelques dizaines de matchs par jour.
Sert à étudier comment les buts se répartissent dans le temps. N'entre PAS dans les probabilités."""
import os, re, sys, time
from datetime import datetime, timezone
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SBK = os.environ.get("SUPABASE_SERVICE_KEY", "")
BUDGET = int(os.environ.get("MAX_REQ", "85"))      # sur 100 par jour, on garde une marge
BASE = "https://soccer.highlightly.net"
SBH = {"apikey": SBK, "Authorization": "Bearer " + SBK, "Content-Type": "application/json"}
LEAGUES = {"PL": ("England", "Premier League"), "FL1": ("France", "Ligue 1"), "PD": ("Spain", "La Liga"),
           "SA": ("Italy", "Serie A"), "BL1": ("Germany", "Bundesliga")}
used = 0


class Budget(Exception):
    pass


def hl(path, **params):
    global used
    if used >= BUDGET:
        raise Budget()
    used += 1
    time.sleep(1.2)
    r = requests.get(BASE + path, headers={"x-rapidapi-key": KEY}, params=params, timeout=30)
    print(f"  [{used}] {path} {params} -> {r.status_code} (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})", flush=True)
    if r.status_code == 429:
        raise Budget()
    if r.status_code != 200:
        return None
    j = r.json()
    return j.get("data", j) if isinstance(j, dict) else j


def sb_get(table, **params):
    r = requests.get(f"{SB}/rest/v1/{table}", headers=SBH, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def sb_up(table, data, key):
    if not data:
        return
    r = requests.post(f"{SB}/rest/v1/{table}?on_conflict={key}", timeout=30,
                      headers={**SBH, "Prefer": "resolution=merge-duplicates"}, json=data)
    if r.status_code >= 300:
        print("  écriture", table, r.status_code, r.text[:200])
        r.raise_for_status()


def league_id(code):
    key = "__league_" + code
    c = sb_get("hl_teams", team=f"eq.{key}", select="hl_id")
    if c and c[0].get("hl_id"):
        return c[0]["hl_id"]
    pays, nom = LEAGUES[code]
    lg = hl("/leagues", countryName=pays, leagueName=nom, limit=5) or []
    if not lg:
        return None
    print(f"  ligue trouvée pour {code} : {lg[0].get('name')} ({(lg[0].get('country') or {}).get('name', pays)}) id {lg[0]['id']}")
    sb_up("hl_teams", [{"team": key, "hl_id": lg[0]["id"], "updated_at": datetime.now(timezone.utc).isoformat()}], "team")
    return lg[0]["id"]


def count(code, season):
    r = requests.get(f"{SB}/rest/v1/goal_matches", headers={**SBH, "Prefer": "count=exact"}, timeout=30,
                     params={"competition": f"eq.{code}", "season": f"eq.{season}", "select": "hl_id", "limit": "1"})
    cr = r.headers.get("content-range", "*/0")
    return int(cr.split("/")[-1]) if "/" in cr else 0


def list_season(code, lid, season):
    out = []
    for page in range(6):
        ms = hl("/matches", leagueId=lid, season=season, limit=100, offset=page * 100)
        if ms is None:
            break
        out += ms
        if len(ms) < 100:
            break
    rows = []
    for m in out:
        st = m.get("state") or {}
        if not str(st.get("description", "")).lower().startswith("finished"):
            continue
        mm = re.match(r"\s*(\d+)\s*-\s*(\d+)", str((st.get("score") or {}).get("current") or ""))
        if not mm or not m.get("date"):
            continue
        rows.append({"hl_id": m["id"], "competition": code, "season": season, "utc_date": m["date"],
                     "home": (m.get("homeTeam") or {}).get("name"), "away": (m.get("awayTeam") or {}).get("name"),
                     "home_goals": int(mm.group(1)), "away_goals": int(mm.group(2)), "done": False})
    sb_up("goal_matches", rows, "hl_id")
    print(f"  {code} {season} : {len(rows)} matchs terminés enregistrés")


def parse_time(t):
    mm = re.match(r"\s*(\d+)(?:\s*\+\s*(\d+))?", str(t or ""))
    if not mm:
        return None, None
    return int(mm.group(1)), int(mm.group(2) or 0)


def main():
    if not KEY:
        print("HIGHLIGHTLY_KEY manquant"); sys.exit(1)
    now = datetime.now(timezone.utc)
    cy = now.year if now.month >= 7 else now.year - 1
    try:
        for code in LEAGUES:                                  # 1) on liste les matchs une seule fois par ligue et saison
            lid = None
            for season in (cy, cy - 1):
                if count(code, season) == 0:
                    lid = lid or league_id(code)
                    if lid:
                        list_season(code, lid, season)
        todo = sb_get("goal_matches", done="eq.false", order="utc_date.desc", limit=str(BUDGET), select="hl_id,competition")
        print(f"\nMatchs à traiter : {len(todo)}")
        n_ok = 0
        for t in todo:                                        # 2) un match = une requête, les plus récents d'abord
            j = hl(f"/matches/{t['hl_id']}")
            m = (j[0] if isinstance(j, list) and j else j) if j else None
            if not isinstance(m, dict):
                continue
            home_id = (m.get("homeTeam") or {}).get("id")
            ev_rows = []
            for i, ev in enumerate(m.get("events") or []):
                typ = str(ev.get("type", "")).lower()
                if not ("goal" in typ or "penalty" in typ or "red" in typ):
                    continue
                minute, extra = parse_time(ev.get("time"))
                if minute is None:
                    continue
                side = "H" if (ev.get("team") or {}).get("id") == home_id else "A"
                ev_rows.append({"id": f"{t['hl_id']}-{i}", "hl_id": t["hl_id"], "competition": t["competition"],
                                "minute": minute, "extra": extra, "side": side, "kind": str(ev.get("type"))})
            sb_up("goal_events", ev_rows, "id")
            sb_up("goal_matches", [{"hl_id": t["hl_id"], "done": True}], "hl_id")
            n_ok += 1
    except Budget:
        print("  limite de requêtes atteinte pour aujourd'hui (normal)")
    print(f"\nTerminé : {used} requêtes utilisées.")


if __name__ == "__main__":
    main()
