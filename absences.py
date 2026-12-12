"""Absents connus (blessures en cours) via Highlightly, dans la limite des requêtes gratuites.
Affichage seulement : ces données n'entrent PAS dans les probabilités."""
import json, os, re, sys, time, unicodedata
from datetime import datetime, timedelta, timezone
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SBK = os.environ.get("SUPABASE_SERVICE_KEY", "")
BUDGET = int(os.environ.get("MAX_REQ", "85"))     # sur 100 par jour, on garde une marge
HORIZON_H = int(os.environ.get("HORIZON_H", "36"))
BASE = "https://soccer.highlightly.net"
SBH = {"apikey": SBK, "Authorization": "Bearer " + SBK, "Content-Type": "application/json"}
STOP = {"fc", "afc", "cf", "ac", "as", "sc", "us", "ssc", "rc", "rcd", "ud", "cd", "ca", "sv", "vfb", "vfl",
        "tsg", "fsv", "1", "04", "05", "96", "de", "the", "1899", "1909", "hsc", "calcio", "club", "real", "ssd"}
used = 0


class Budget(Exception):
    pass


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return {t for t in re.findall(r"[a-z0-9]+", s) if t not in STOP}


def same(a, b):
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    if x <= y or y <= x:
        return True
    return len(x & y) / min(len(x), len(y)) >= 0.5


def hl(path, **params):
    global used
    if used >= BUDGET:
        raise Budget()
    used += 1
    time.sleep(1.2)
    r = requests.get(BASE + path, headers={"x-rapidapi-key": KEY}, params=params, timeout=30)
    left = r.headers.get("x-ratelimit-requests-remaining", "?")
    print(f"  [{used}] {path} {params} -> {r.status_code} (reste/jour: {left})", flush=True)
    if r.status_code == 429:
        raise Budget()
    if r.status_code != 200:
        return None
    return r.json()


def rows(j):
    if j is None:
        return []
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


def to_date(s):
    if not s:
        return None
    s = str(s)[:10]
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def age_h(ts):
    if not ts:
        return 1e9
    return (datetime.now(timezone.utc) - datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).total_seconds() / 3600


def walk_team(o, team_id, out):
    """Trouve, dans un box-score, les joueurs (avec 'statistics') rangés sous l'équipe team_id."""
    if isinstance(o, dict):
        if o.get("id") == team_id and "name" in o:
            ps = []
            collect_players(o, ps)
            if ps:
                out.extend(ps)
                return
        for v in o.values():
            walk_team(v, team_id, out)
    elif isinstance(o, list):
        for v in o:
            walk_team(v, team_id, out)


def collect_players(o, out):
    if isinstance(o, dict):
        if "id" in o and "name" in o and "statistics" in o:
            out.append({"id": o["id"], "name": o["name"]})
            return
        for v in o.values():
            collect_players(v, out)
    elif isinstance(o, list):
        for v in o:
            collect_players(v, out)


LEAGUES = {"PL": ("England", "Premier League"), "FL1": ("France", "Ligue 1"), "PD": ("Spain", "La Liga"),
           "SA": ("Italy", "Serie A"), "BL1": ("Germany", "Bundesliga")}


def league_id(code, cache):
    key = "__league_" + code
    c = cache.get(key)
    if c and c.get("hl_id"):
        return c["hl_id"]
    pays, nom = LEAGUES[code]
    lg = rows(hl("/leagues", countryName=pays, leagueName=nom, limit=5))
    lid = lg[0]["id"] if lg else None
    if lid:
        row = {"team": key, "hl_id": lid, "updated_at": datetime.now(timezone.utc).isoformat()}
        sb_up("hl_teams", [row], "team")
        cache[key] = row
    return lid


def resolve_teams(p, cache, daycache):
    """Retrouve les identifiants Highlightly des deux équipes via la liste des matchs du jour."""
    h, a = cache.get(p["home"]), cache.get(p["away"])
    if h and h.get("hl_id") and a and a.get("hl_id"):
        return h["hl_id"], a["hl_id"]
    lid = league_id(p["competition"], cache)
    if not lid:
        return None
    day = p["utc_date"][:10]
    if (lid, day) not in daycache:
        daycache[(lid, day)] = rows(hl("/matches", leagueId=lid, date=day, limit=100))
    for m in daycache[(lid, day)]:
        ht, at = m.get("homeTeam") or {}, m.get("awayTeam") or {}
        if same(p["home"], ht.get("name", "")) and same(p["away"], at.get("name", "")):
            now = datetime.now(timezone.utc).isoformat()
            rws = [{"team": p["home"], "hl_id": ht["id"], "updated_at": now},
                   {"team": p["away"], "hl_id": at["id"], "updated_at": now}]
            sb_up("hl_teams", rws, "team")
            for r in rws:
                cache[r["team"]] = r
            return ht["id"], at["id"]
    names = [f"{(m.get('homeTeam') or {}).get('name')} - {(m.get('awayTeam') or {}).get('name')}" for m in daycache[(lid, day)]]
    print(f"  match introuvable chez Highlightly : {p['home']} - {p['away']} ({day}). Reçus : {names[:12]}")
    return None


def squad_for(tid, squads):
    c = squads.get(tid)
    if c and c.get("players") and age_h(c.get("updated_at")) < 24 * 7:
        return c["players"]
    start = datetime.now(timezone.utc).year if datetime.now(timezone.utc).month >= 7 else datetime.now(timezone.utc).year - 1
    last = None
    for season in (start, start - 1):
        ms = rows(hl("/matches", homeTeamId=tid, season=season, limit=100))
        done = [m for m in ms if "finish" in str((m.get("state") or {}).get("description", "")).lower()]
        if done:
            last = max(done, key=lambda m: str(m.get("date")))
            break
    if not last:
        return []
    ps = []
    walk_team(hl(f"/box-score/{last['id']}"), tid, ps)
    ps = ps[:14]
    row = {"hl_team_id": tid, "match_id": last["id"], "players": ps, "updated_at": datetime.now(timezone.utc).isoformat()}
    sb_up("hl_squads", [row], "hl_team_id")
    squads[tid] = row
    return ps


def injuries_for(players, cache):
    today = datetime.now(timezone.utc).date()
    out = []
    for p in players:
        c = cache.get(p["id"])
        if c and age_h(c.get("updated_at")) < 48:
            cur = c.get("current") or []
        else:
            f = hl(f"/players/{p['id']}")
            if isinstance(f, list):
                f = f[0] if f else None
            cur = []
            for i in (f or {}).get("injuries") or []:
                fin, deb = to_date(i.get("toDate")), to_date(i.get("fromDate"))
                if (fin is None or fin >= today) and (deb is None or deb <= today):
                    cur.append({"reason": i.get("reason"), "from": str(deb) if deb else None,
                                "until": str(fin) if fin else None, "missed": i.get("missedGames")})
            row = {"hl_player_id": p["id"], "name": p["name"], "current": cur,
                   "updated_at": datetime.now(timezone.utc).isoformat()}
            sb_up("hl_players", [row], "hl_player_id")
            cache[p["id"]] = row
        for i in cur:
            out.append({"name": p["name"], **i})
    return out


def main():
    if not KEY:
        print("HIGHLIGHTLY_KEY manquant"); sys.exit(1)
    now = datetime.now(timezone.utc)
    lim = (now + timedelta(hours=HORIZON_H)).strftime("%Y-%m-%dT%H:%M:%SZ")
    preds = sb_get("predictions", select="match_id,competition,home,away,utc_date",
                   utc_date=f"gte.{now.strftime('%Y-%m-%dT%H:%M:%SZ')}", order="utc_date.asc", limit="60")
    preds = [p for p in preds if p["utc_date"] <= lim]
    print(len(preds), f"matchs dans les {HORIZON_H} prochaines heures")
    teams = {r["team"]: r for r in sb_get("hl_teams", select="*", limit="2000")}
    squads = {r["hl_team_id"]: r for r in sb_get("hl_squads", select="*", limit="2000")}
    pl = {r["hl_player_id"]: r for r in sb_get("hl_players", select="*", limit="5000")}
    done = 0
    try:
        daycache = {}
        for p in preds:
            ids = resolve_teams(p, teams, daycache)
            if not ids:
                continue
            res = {}
            for side, tid in zip(("home", "away"), ids):
                ps = squad_for(tid, squads)
                res[side] = {"suivis": len(ps), "absents": injuries_for(ps, pl)} if ps else None
            if res["home"] and res["away"]:
                sb_up("absences", [{"match_id": p["match_id"], "home": res["home"], "away": res["away"],
                                    "updated_at": now.isoformat()}], "match_id")
                done += 1
                print(f"  OK {p['home']} - {p['away']} : {len(res['home']['absents'])} + {len(res['away']['absents'])} absents")
    except Budget:
        print("Limite de requêtes du jour atteinte : on reprendra demain.")
    print(f"Terminé : {done}/{len(preds)} matchs traités, {used} requêtes utilisées.")


if __name__ == "__main__":
    main()
