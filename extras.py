"""Collecteur Foot Monster : météo, entraîneurs, blessés -> Supabase (sans toucher au robot principal)."""
import json
import os
import re
import time
import unicodedata
from datetime import date, timedelta

import requests

FD_KEY = os.environ["FOOTBALL_DATA_KEY"].strip()
AF_KEY = os.environ.get("API_FOOTBALL_KEY", "").strip()
SB_URL = os.environ["SUPABASE_URL"].strip().rstrip("/")
SB_KEY = os.environ["SUPABASE_SERVICE_KEY"].strip()
COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD").split(",") if c.strip()]
SB_H = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}
# code ligue : (code pays Open-Meteo, nom pays API-Football, id ligue API-Football)
LEAGUES = {"PL": ("GB", "England", 39), "FL1": ("FR", "France", 61), "PD": ("ES", "Spain", 140),
           "SA": ("IT", "Italy", 135), "BL1": ("DE", "Germany", 78)}
AF_BUDGET = 45  # requêtes API-Football par passage (100 par jour en gratuit, 2 passages par jour)
af_used = 0
af_blocked = set()


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- Supabase
def sb_get(table, params=None):
    out, offset = [], 0
    while True:
        p = {**(params or {}), "limit": 1000, "offset": offset}
        r = requests.get(f"{SB_URL}/rest/v1/{table}", headers=SB_H, params=p, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"Supabase lecture {table}: {r.status_code} {r.text[:200]}")
        rows = r.json()
        out += rows
        if len(rows) < 1000:
            return out
        offset += 1000


def sb_upsert(table, rows, conflict):
    for i in range(0, len(rows), 500):
        r = requests.post(f"{SB_URL}/rest/v1/{table}?on_conflict={conflict}",
                          headers={**SB_H, "Prefer": "resolution=merge-duplicates,return=minimal"},
                          data=json.dumps(rows[i:i + 500]), timeout=60)
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase écriture {table}: {r.status_code} {r.text[:300]}")


# ---------------------------------------------------------------- équipes et coordonnées
def ascii_name(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def city_candidates(address):
    toks = [t.strip(",.-") for t in re.split(r"[\s,]+", address or "")]
    toks = [t for t in toks if len(t) > 2 and not any(c.isdigit() for c in t)]
    return list(reversed(toks))[:6]  # la ville est en général à la fin de l'adresse


def geocode(address, country_code):
    for cand in city_candidates(address):
        r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": cand, "count": 5, "language": "en", "format": "json"}, timeout=30)
        if r.status_code != 200:
            continue
        for res in r.json().get("results") or []:
            if res.get("country_code") == country_code:
                return cand, res["latitude"], res["longitude"]
    return None


def load_teams(info):
    for code in COMPETITIONS:
        r = requests.get(f"https://api.football-data.org/v4/competitions/{code}/teams",
                         headers={"X-Auth-Token": FD_KEY}, timeout=30)
        time.sleep(7)
        if r.status_code != 200:
            log(f"  équipes {code}: code {r.status_code}")
            continue
        for t in r.json().get("teams", []):
            row = info.setdefault(t["name"], {"team": t["name"]})
            row.update({"competition": code, "short": t.get("shortName") or t["name"],
                        "venue": t.get("venue"), "address": t.get("address")})
        log(f"  {code}: {len(r.json().get('teams', []))} équipes")
    full = ["team", "competition", "short", "venue", "address", "city", "lat", "lon", "api_team_id",
            "coach", "coach_since", "coaches", "coach_checked"]
    for row in info.values():
        for k in full:
            row.setdefault(k, None)


def fill_coordinates(info):
    done = 0
    for row in info.values():
        if row["lat"] is not None or not row.get("address"):
            continue
        cc = LEAGUES.get(row["competition"], (None,))[0]
        try:
            g = geocode(row["address"], cc)
        except Exception as e:
            log(f"  géocodage {row['team']}: {e}")
            continue
        time.sleep(0.3)
        if g:
            row["city"], row["lat"], row["lon"] = g
            done += 1
        else:
            log(f"  position introuvable : {row['team']} ({row['address']})")
    log(f"  coordonnées trouvées pour {done} équipes")


# ---------------------------------------------------------------- météo
def hourly(url, params):
    r = requests.get(url, params={**params, "hourly": "temperature_2m,precipitation,wind_speed_10m", "timezone": "UTC"}, timeout=60)
    if r.status_code != 200:
        return {}
    h = r.json().get("hourly") or {}
    return {t: (a, b, c) for t, a, b, c in zip(h.get("time", []), h.get("temperature_2m", []),
                                               h.get("precipitation", []), h.get("wind_speed_10m", []))}


def collect_weather(info):
    matches = sb_get("matches", {"select": "id,home,utc_date,status"})
    have = {w["match_id"] for w in sb_get("weather", {"select": "match_id"})}
    today = date.today()
    cutoff = (today - timedelta(days=6)).isoformat()
    rows, by_team = [], {}
    for m in matches:
        by_team.setdefault(m["home"], []).append(m)
    for team, ms in by_team.items():
        i = info.get(team)
        if not i or i["lat"] is None:
            continue
        lat, lon = i["lat"], i["lon"]
        old = [m for m in ms if m["id"] not in have and m["utc_date"][:10] < cutoff]
        recent = [m for m in ms if m["utc_date"][:10] >= cutoff or m["id"] not in have]
        recent = [m for m in recent if m not in old and m["utc_date"][:10] <= (today + timedelta(days=15)).isoformat()]
        series, src = {}, {}
        try:
            if old:
                d0, d1 = min(m["utc_date"][:10] for m in old), max(m["utc_date"][:10] for m in old)
                s = hourly("https://archive-api.open-meteo.com/v1/archive", {"latitude": lat, "longitude": lon, "start_date": d0, "end_date": d1})
                series.update(s); src.update({k: "archive" for k in s})
            if recent:
                s = hourly("https://api.open-meteo.com/v1/forecast", {"latitude": lat, "longitude": lon, "past_days": 10, "forecast_days": 16})
                for k, v in s.items():
                    series[k] = v; src[k] = "forecast"
        except Exception as e:
            log(f"  météo {team}: {e}")
            continue
        time.sleep(0.3)
        for m in old + recent:
            key = m["utc_date"][:13] + ":00"
            if key in series and None not in series[key]:
                t, p, w = series[key]
                rows.append({"match_id": m["id"], "utc_date": m["utc_date"], "temp": t, "rain": p, "wind": w, "source": src[key]})
    if rows:
        sb_upsert("weather", rows, "match_id")
    log(f"  météo enregistrée pour {len(rows)} matchs")


# ---------------------------------------------------------------- API-Football : entraîneurs et blessés
def af_get(path, params):
    global af_used
    if not AF_KEY or af_used >= AF_BUDGET or path in af_blocked:
        return None
    af_used += 1
    r = requests.get("https://v3.football.api-sports.io" + path, headers={"x-apisports-key": AF_KEY}, params=params, timeout=30)
    time.sleep(1.2)
    if r.status_code != 200:
        log(f"  API-Football {path}: code {r.status_code}")
        return None
    j = r.json()
    if j.get("errors"):  # l'API répond 200 même quand le forfait refuse
        log(f"  API-Football {path} refusé : {str(j['errors'])[:250]}")
        if "plan" in str(j["errors"]).lower():
            af_blocked.add(path)  # inutile d'insister sur ce type de demande
        return None
    return j.get("response") or []


def find_api_team(short, code):
    country = LEAGUES.get(code, (None, None))[1]
    q = re.sub(r"[^A-Za-z ]", " ", ascii_name(short)).strip()
    if len(q) < 3:
        return None
    res = af_get("/teams", {"search": q[:30]})
    for item in res or []:
        t = item.get("team") or {}
        if not t.get("national") and (item.get("team") or {}).get("country") == country:
            return t["id"]
    return None


def fetch_coaches(api_id):
    res = af_get("/coachs", {"team": api_id})
    if res is None:
        return None
    jobs = []
    for c in res:
        for job in c.get("career") or []:
            if (job.get("team") or {}).get("id") == api_id and job.get("start"):
                jobs.append({"name": c.get("name"), "start": job["start"], "end": job.get("end")})
    jobs.sort(key=lambda j: j["start"])
    return jobs


def collect_coaches(info):
    if not AF_KEY:
        log("  pas de clé API-Football : entraîneurs ignorés")
        return
    todo = sorted(info.values(), key=lambda r: (r["api_team_id"] is not None and r["coach_checked"] is not None, r["coach_checked"] or ""))
    for row in todo:
        if af_used >= AF_BUDGET:
            break
        if row["api_team_id"] is None:
            row["api_team_id"] = find_api_team(row["short"], row["competition"])
            if row["api_team_id"] is None:
                continue
        if row["coach_checked"] and row["coach_checked"][:10] > (date.today() - timedelta(days=7)).isoformat():
            continue
        jobs = fetch_coaches(row["api_team_id"])
        if jobs is None:
            continue
        row["coaches"] = jobs
        current = [j for j in jobs if not j["end"]]
        if current:
            row["coach"], row["coach_since"] = current[-1]["name"], current[-1]["start"]
        row["coach_checked"] = date.today().isoformat()
    ok = sum(1 for r in info.values() if r["coach"])
    log(f"  entraîneurs connus pour {ok} équipes sur {len(info)}")


def collect_injuries(info):
    if not AF_KEY:
        return
    cy = date.today().year if date.today().month >= 7 else date.today().year - 1
    by_api = {r["api_team_id"]: r["team"] for r in info.values() if r["api_team_id"]}
    matches = sb_get("matches", {"select": "id,home,away,utc_date,status", "status": "in.(SCHEDULED,TIMED)"})
    rows = []
    for code in COMPETITIONS:
        league = LEAGUES.get(code, (0, 0, None))[2]
        if not league:
            continue
        res = af_get("/injuries", {"league": league, "season": cy})
        if res is None:
            continue
        log(f"  {code}: {len(res)} blessures reçues")
        for item in res:
            team = by_api.get((item.get("team") or {}).get("id"))
            day = ((item.get("fixture") or {}).get("date") or "")[:10]
            p = item.get("player") or {}
            if not team or not day or not p.get("name"):
                continue
            for m in matches:
                if m["utc_date"][:10] == day and team in (m["home"], m["away"]):
                    rows.append({"match_id": m["id"], "team": team, "player": p["name"], "kind": p.get("type"), "reason": p.get("reason")})
    if rows:
        sb_upsert("injuries", rows, "match_id,team,player")
    log(f"  blessés enregistrés : {len(rows)}")


def main():
    info = {r["team"]: r for r in sb_get("team_info")}
    steps = [("équipes", lambda: load_teams(info)), ("positions", lambda: fill_coordinates(info)),
             ("entraîneurs", lambda: collect_coaches(info)), ("blessés", lambda: collect_injuries(info)),
             ("météo", lambda: collect_weather(info))]
    for name, fn in steps:
        log(f"== {name}")
        try:
            fn()
        except Exception as e:
            log(f"  ERREUR {name}: {e}")
        if name in ("positions", "entraîneurs") and info:  # sauvegarde au fil de l'eau
            try:
                sb_upsert("team_info", list(info.values()), "team")
            except Exception as e:
                log(f"  ERREUR sauvegarde équipes: {e}")
    log(f"Requêtes API-Football utilisées : {af_used}")


if __name__ == "__main__":
    main()
