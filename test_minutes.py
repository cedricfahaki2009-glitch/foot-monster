"""Test : les minutes des buts sont-elles disponibles gratuitement ? (lecture seule, 5 + 2 requêtes)"""
import os
import time

import requests

from test_meteo import sb_get, log

FD_KEY = os.environ.get("FOOTBALL_DATA_KEY", "").strip()
HL_KEY = os.environ.get("HIGHLIGHTLY_KEY", "").strip()


def forme(x, prof=0):
    """Montre la structure d'une réponse sans l'afficher en entier."""
    if isinstance(x, dict):
        return "{" + ", ".join(f"{k}: {forme(v, prof + 1) if prof < 1 else type(v).__name__}" for k, v in list(x.items())[:25]) + "}"
    if isinstance(x, list):
        return f"liste de {len(x)}" + (f" [{forme(x[0], prof + 1)}]" if x and prof < 2 else "")
    return type(x).__name__


def football_data():
    log("== 1) football-data.org : détail d'un match (buts avec minute ?)")
    if not FD_KEY:
        log("  clé FOOTBALL_DATA_KEY absente"); return
    rows = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status",
                                          "status": "eq.FINISHED", "order": "utc_date.desc", "limit": "60"})
            if m["competition"] in ("PL", "FL1", "PD", "SA", "BL1") and (m["home_goals"] or 0) + (m["away_goals"] or 0) > 0][:5]
    ok = 0
    for m in rows:
        r = requests.get(f"https://api.football-data.org/v4/matches/{m['id']}", headers={"X-Auth-Token": FD_KEY}, timeout=30)
        log(f"  match {m['id']} ({m['home']} {m['home_goals']}-{m['away_goals']} {m['away']}) : HTTP {r.status_code}")
        if r.status_code == 200:
            j = r.json()
            goals = j.get("goals")
            log(f"    champs : {sorted(j.keys())}")
            if goals:
                ok += 1
                log(f"    buts : {len(goals)} (réels {m['home_goals'] + m['away_goals']}) ; premier : {goals[0]}")
            else:
                log(f"    buts : {goals!r}")
        time.sleep(7)   # limite : 10 requêtes par minute
    log(f"  -> {ok}/{len(rows)} matchs avec la liste des buts")


def highlightly():
    log("\n== 2) Highlightly : détail d'un match et événements")
    if not HL_KEY:
        log("  clé HIGHLIGHTLY_KEY absente"); return
    h = {"x-rapidapi-key": HL_KEY}
    for chemin in ("/matches/1319241408", "/events/1319241408"):
        r = requests.get("https://soccer.highlightly.net" + chemin, headers=h, timeout=30)
        log(f"  {chemin} : HTTP {r.status_code}   quota restant : {r.headers.get('x-ratelimit-requests-remaining', '?')}")
        if r.status_code == 200:
            j = r.json()
            log(f"    structure : {forme(j)}")
            ev = (j[0] if isinstance(j, list) and j else j)
            ev = ev.get("events") if isinstance(ev, dict) else None
            if ev:
                log(f"    événements : {len(ev)} ; premiers : {ev[:3]}")
        else:
            log(f"    {r.text[:150]}")
        time.sleep(1)


if __name__ == "__main__":
    football_data()
    highlightly()
    log("\nLecture : on ne peut construire les tranches de 3 minutes que si des minutes de buts sont disponibles sur assez de matchs.")
