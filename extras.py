"""Collecteur Foot Monster : météo, entraîneurs, blessés -> Supabase (sans toucher au robot principal)."""
import json
import os
import re
import time
import unicodedata
from datetime import date, datetime, timedelta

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
AF_BUDGET = 40  # requêtes API-Football par passage (100 par jour en gratuit, 2 passages par jour)
AF_PAUSE = 6.5  # 10 requêtes par minute maximum en gratuit
af_used = 0
af_blocked = set()
START = time.time()

CITY_DATA = """
london,51.5074,-0.1278; manchester,53.4808,-2.2426; liverpool,53.4084,-2.9916; birmingham,52.4862,-1.8904;
newcastle,54.9783,-1.6178; brighton,50.8225,-0.1372; sunderland,54.9069,-1.3838; hull,53.7676,-0.3274;
leeds,53.8008,-1.5491; nottingham,52.9548,-1.1581; leicester,52.6369,-1.1398; southampton,50.9097,-1.4044;
bournemouth,50.7192,-1.8808; wolverhampton,52.5870,-2.1288; burnley,53.7893,-2.2405; ipswich,52.0567,1.1482;
norwich,52.6309,1.2974; sheffield,53.3811,-1.4701; middlesbrough,54.5742,-1.2350; coventry,52.4068,-1.5197;
stoke,53.0027,-2.1794; derby,52.9225,-1.4746; swansea,51.6214,-3.9436; cardiff,51.4816,-3.1791;
blackburn,53.7488,-2.4881; preston,53.7632,-2.7031; watford,51.6565,-0.3903; bristol,51.4545,-2.5879;
oxford,51.7520,-1.2577; luton,51.8787,-0.4200; west bromwich,52.5186,-1.9945; portsmouth,50.8198,-1.0880;
plymouth,50.3755,-4.1427; huddersfield,53.6458,-1.7850; wrexham,53.0463,-2.9925; reading,51.4543,-0.9781;
paris,48.8566,2.3522; marseille,43.2965,5.3698; lyon,45.7640,4.8357; decines,45.7667,4.9667;
monaco,43.7384,7.4246; lille,50.6292,3.0573; villeneuve d'ascq,50.6167,3.1667; nice,43.7102,7.2620;
rennes,48.1173,-1.6778; lens,50.4329,2.8329; strasbourg,48.5734,7.7521; nantes,47.2184,-1.5536;
toulouse,43.6047,1.4442; montpellier,43.6108,3.8767; reims,49.2583,4.0317; brest,48.3904,-4.4861;
le havre,49.4944,0.1079; auxerre,47.7982,3.5673; angers,47.4784,-0.5632; saint-etienne,45.4397,4.3872;
metz,49.1193,6.1757; lorient,47.7482,-3.3702; clermont,45.7772,3.0870; troyes,48.2973,4.0744;
dijon,47.3220,5.0415; bordeaux,44.8378,-0.5792; nimes,43.8367,4.3601; caen,49.1829,-0.3707;
guingamp,48.5603,-3.1494; amiens,49.8941,2.2958; ajaccio,41.9192,8.7386; bastia,42.6977,9.4509;
madrid,40.4168,-3.7038; barcelona,41.3874,2.1686; cornella,41.3500,2.0750; sevilla,37.3891,-5.9845;
seville,37.3891,-5.9845; valencia,39.4699,-0.3763; bilbao,43.2630,-2.9350; san sebastian,43.3183,-1.9812;
donostia,43.3183,-1.9812; vigo,42.2406,-8.7207; vila-real,39.9370,-0.1010; villarreal,39.9370,-0.1010;
getafe,40.3057,-3.7329; girona,41.9794,2.8214; pamplona,42.8125,-1.6458; palma,39.5696,2.6502;
las palmas,28.1235,-15.4363; valladolid,41.6523,-4.7245; vitoria,42.8467,-2.6716; elche,38.2699,-0.7126;
granada,37.1773,-3.5986; almeria,36.8340,-2.4637; cadiz,36.5271,-6.2886; oviedo,43.3614,-5.8593;
santander,43.4623,-3.8100; eibar,43.1845,-2.4720; huesca,42.1401,-0.4089; zaragoza,41.6488,-0.8891;
malaga,36.7213,-4.4214; leganes,40.3272,-3.7635; gijon,43.5322,-5.6611; tenerife,28.4636,-16.2518;
castellon,39.9864,-0.0513; le mans,48.0061,0.1996; alaves,42.8467,-2.6716; vallecas,40.3917,-3.6586; cordoba,37.8882,-4.7794
"""


def log(*a):
    print(*a, flush=True)


def ascii_name(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", ascii_name(s).lower()).strip()


CITIES = {}
for _e in CITY_DATA.strip().split(";"):
    _n, _la, _lo = _e.strip().split(",")
    CITIES[norm(_n)] = (float(_la), float(_lo))
CITY_KEYS = sorted(CITIES, key=len, reverse=True)


def static_city(*texts):
    """Cherche une ville connue dans l'adresse du stade, puis dans le nom de l'équipe."""
    for text in texts:
        t = " " + norm(text) + " "
        for k in CITY_KEYS:
            if " " + k + " " in t:
                return k, CITIES[k]
    return None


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
def geocode_api(address, country_code):
    """Dernier recours si la ville n'est pas dans la liste intégrée."""
    toks = [t.strip(",.-") for t in re.split(r"[\s,]+", address or "")]
    toks = [t for t in toks if len(t) > 2 and not any(c.isdigit() for c in t)]
    for cand in list(reversed(toks))[:3]:
        r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": cand, "count": 5, "language": "en", "format": "json"}, timeout=8)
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
    done, api_fail = 0, 0
    for row in info.values():
        if row["lat"] is not None:
            continue
        hit = static_city(row.get("address"), row["team"], row.get("short"))
        if hit:
            row["city"] = hit[0]
            row["lat"], row["lon"] = hit[1]
            done += 1
            continue
        if api_fail < 3 and row.get("address"):
            try:
                g = geocode_api(row["address"], LEAGUES.get(row["competition"], (None,))[0])
            except Exception as e:
                api_fail += 1
                log(f"  géocodage {row['team']}: {str(e)[:80]}")
                g = None
            if g:
                row["city"], row["lat"], row["lon"] = g
                done += 1
                continue
        log(f"  position introuvable : {row['team']} ({row.get('address')})")
    log(f"  coordonnées trouvées pour {done} équipes")


# ---------------------------------------------------------------- météo heure par heure
def hourly(url, params):
    p = {**params, "hourly": "temperature_2m,precipitation,wind_speed_10m", "timezone": "UTC"}
    for pause in (5, 15, None):  # trois essais
        try:
            r = requests.get(url, params=p, timeout=60)
            if r.status_code != 200:
                raise RuntimeError(f"code {r.status_code}")
            h = r.json().get("hourly") or {}
            return {t: (a, b, c) for t, a, b, c in zip(h.get("time", []), h.get("temperature_2m", []),
                                                       h.get("precipitation", []), h.get("wind_speed_10m", []))}
        except Exception:
            if pause is None:
                raise
            time.sleep(pause)


def match_weather(series, utc_date):
    """Météo pendant le match : température au coup d'envoi, pluie cumulée et vent moyen sur 3 heures."""
    start = datetime.fromisoformat(utc_date.replace("Z", "+00:00")).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    vals = []
    for k in range(3):
        v = series.get((start + timedelta(hours=k)).strftime("%Y-%m-%dT%H:00"))
        if v is None or None in v:
            return None
        vals.append(v)
    return vals[0][0], sum(v[1] for v in vals), sum(v[2] for v in vals) / 3


def chunks(ms, span=60):
    """Regroupe les matchs en périodes de 60 jours maximum : petites demandes, plus fiables."""
    ms = sorted(ms, key=lambda m: m["utc_date"])
    out, cur = [], []
    for m in ms:
        if cur and (date.fromisoformat(m["utc_date"][:10]) - date.fromisoformat(cur[0]["utc_date"][:10])).days > span:
            out.append(cur)
            cur = []
        cur.append(m)
    if cur:
        out.append(cur)
    return out


def collect_weather(info):
    matches = sb_get("matches", {"select": "id,home,utc_date,status"})
    # "déjà fait" = météo heure par heure (source finissant par _h)
    have = {w["match_id"] for w in sb_get("weather", {"select": "match_id,source"}) if str(w.get("source")).endswith("_h")}
    today = date.today()
    cutoff = (today - timedelta(days=6)).isoformat()
    horizon = (today + timedelta(days=15)).isoformat()
    by_team = {}
    for m in matches:
        by_team.setdefault(m["home"], []).append(m)
    total, fails = 0, 0

    def save(ms, series, source):
        rows = []
        for m in ms:
            w = match_weather(series, m["utc_date"])
            if w:
                rows.append({"match_id": m["id"], "utc_date": m["utc_date"], "temp": w[0], "rain": w[1], "wind": w[2], "source": source})
        if rows:
            sb_upsert("weather", rows, "match_id")
        return len(rows)

    for team, ms in by_team.items():
        i = info.get(team)
        if not i or i["lat"] is None:
            continue
        lat, lon = i["lat"], i["lon"]
        old = [m for m in ms if m["id"] not in have and m["utc_date"][:10] < cutoff]
        recent = [m for m in ms if (m["utc_date"][:10] >= cutoff or m["id"] not in have)
                  and m not in old and m["utc_date"][:10] <= horizon]
        todo = [("archive_h", c) for c in chunks(old)] + ([("forecast_h", recent)] if recent else [])
        for source, group in todo:
            if time.time() - START > 20 * 60:
                log("  temps limite atteint, la suite au prochain passage")
                log(f"  météo enregistrée pour {total} matchs")
                return
            if fails >= 8:
                log("  trop d'échecs consécutifs, la suite au prochain passage")
                log(f"  météo enregistrée pour {total} matchs")
                return
            try:
                if source == "archive_h":
                    d0 = group[0]["utc_date"][:10]
                    d1 = (date.fromisoformat(group[-1]["utc_date"][:10]) + timedelta(days=1)).isoformat()
                    series = hourly("https://archive-api.open-meteo.com/v1/archive",
                                    {"latitude": lat, "longitude": lon, "start_date": d0, "end_date": d1})
                else:
                    series = hourly("https://api.open-meteo.com/v1/forecast",
                                    {"latitude": lat, "longitude": lon, "past_days": 10, "forecast_days": 16})
                total += save(group, series, source)
                fails = 0
            except Exception as e:
                fails += 1
                log(f"  météo {team}: {str(e)[:80]}")
                time.sleep(15)
                continue
            time.sleep(0.4)
    log(f"  météo enregistrée pour {total} matchs")


# ---------------------------------------------------------------- API-Football : entraîneurs et blessés
def af_get(path, params):
    global af_used
    if not AF_KEY or path in af_blocked:
        return None
    if af_used >= AF_BUDGET:
        log(f"  budget API-Football épuisé, {path} reporté au prochain passage")
        return None
    r = None
    for _ in range(2):
        r = requests.get("https://v3.football.api-sports.io" + path, headers={"x-apisports-key": AF_KEY}, params=params, timeout=30)
        time.sleep(AF_PAUSE)
        if r.status_code == 429 or "ratelimit" in r.text[:300].lower():
            log("  API-Football : limite par minute, pause de 65 s")
            time.sleep(65)
            r = None
            continue
        break
    if r is None:
        return None
    af_used += 1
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
        if not t.get("national") and t.get("country") == country:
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
        if af_used >= AF_BUDGET or "/teams" in af_blocked:
            break
        if row["coach_checked"] and row["coach_checked"][:10] > (date.today() - timedelta(days=7)).isoformat():
            continue
        if row["api_team_id"] is None:
            row["api_team_id"] = find_api_team(row["short"], row["competition"])
            if row["api_team_id"] is None:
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
             ("météo", lambda: collect_weather(info)), ("blessés", lambda: collect_injuries(info)),
             ("entraîneurs", lambda: collect_coaches(info))]
    for name, fn in steps:
        log(f"== {name}")
        try:
            fn()
        except Exception as e:
            log(f"  ERREUR {name}: {e}")
        if name in ("positions", "blessés", "entraîneurs") and info:  # sauvegarde au fil de l'eau
            try:
                sb_upsert("team_info", list(info.values()), "team")
            except Exception as e:
                log(f"  ERREUR sauvegarde équipes: {e}")
    log(f"Requêtes API-Football utilisées : {af_used}")


if __name__ == "__main__":
    main()
