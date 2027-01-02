"""live.py - voyant 'En cours' : ESPN (scoreboard) -> table Supabase 'live'."""
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

from espn_live import EspnClient, EspnError, HttpCache, PoliteClient

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
H = {"apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json"}
ESPN = {"PL": "eng.1", "ELC": "eng.2", "FL1": "fra.1", "PD": "esp.1", "SA": "ita.1",
        "BL1": "ger.1", "BL2": "ger.2", "PPL": "por.1", "CL": "uefa.champions", "DED": "ned.1"}}
STOP = {"fc", "afc", "cf", "ac", "as", "sc", "us", "ssc", "rc", "rcd", "ud", "cd", "ca", "sv", "vfb",
        "vfl", "tsg", "fsv", "1", "04", "05", "96", "de", "the", "1899", "1909", "hsc", "calcio", "club"}


PAUSE = 60  # secondes entre deux passages


def log(*a):
    print(*a, flush=True)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return {t for t in re.findall(r"[a-z0-9]+", s) if t not in STOP}


def strict(a, b):
    x, y = norm(a), norm(b)
    return bool(x and y and (x <= y or y <= x))


def fuzzy(a, b):
    x, y = norm(a), norm(b)
    return bool(x and y and len(x & y) / min(len(x), len(y)) >= 0.5)


def parse_date(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


def trouver(pred, events):
    """Renvoie l'evenement ESPN qui correspond a la prediction, sinon None."""
    ko = parse_date(pred["utc_date"])
    ok = [e for e in events if e.get("date") and abs(parse_date(e["date"]) - ko) < timedelta(hours=12)]
    s = [e for e in ok if strict(pred["home"], e["domicile"]) and strict(pred["away"], e["exterieur"])]
    if len(s) == 1:
        return s[0]
    f = [e for e in ok if fuzzy(pred["home"], e["domicile"]) and fuzzy(pred["away"], e["exterieur"])
         and abs(parse_date(e["date"]) - ko) < timedelta(minutes=20)]
    return f[0] if len(f) == 1 else None


def main():
    now = datetime.now(timezone.utc)
    a, b = (now - timedelta(hours=3)).isoformat(), (now + timedelta(minutes=60)).isoformat()
    r = requests.get(f"{SB}/rest/v1/predictions", headers=H, timeout=30, params={
        "select": "match_id,competition,utc_date,home,away",
        "and": f"(utc_date.gte.{a},utc_date.lte.{b})"})
    r.raise_for_status()
    tous = [p for p in r.json() if p["competition"] in ESPN]
    if not tous:
        log("Aucun match dans la fenetre (3 h avant, 60 min apres) : rien a faire, ESPN non appele.")
        return 0
    cands = [p for p in tous if parse_date(p["utc_date"]) <= now + timedelta(minutes=5)]
    if not cands:  # matchs a venir : on reste en veille, prets pour le coup d'envoi
        prochain = min(parse_date(p["utc_date"]) for p in tous)
        log(f"Prochain match dans {int((prochain - now).total_seconds() // 60)} min : en attente, ESPN non appele.")
        return len(tous)
    log(f"{len(cands)} match(s) candidat(s)")
    dates = sorted({parse_date(p["utc_date"]).strftime("%Y%m%d") for p in cands} | {now.strftime("%Y%m%d")})
    client = EspnClient(PoliteClient(HttpCache(":memory:")))
    events = {}
    for comp in sorted({p["competition"] for p in cands}):
        lg, evs = ESPN[comp], []
        for d in dates:
            try:
                evs += client.scoreboard(lg, d)
            except EspnError as e:
                log(f"[{lg} {d}] ignore: {e}")
        events[comp] = evs
    rows, stamp = {}, now.isoformat()
    for p in cands:
        e = trouver(p, events.get(p["competition"], []))
        if e is None:
            log(f"NON ASSOCIE: {p['competition']} {p['home']} - {p['away']}")
            continue
        if e["etat"] not in ("in", "post"):
            continue
        rows[p["match_id"]] = {
            "match_id": p["match_id"], "home": p["home"], "away": p["away"],
            "home_goals": int(e["score_dom"] or 0), "away_goals": int(e["score_ext"] or 0),
            "minute": e["minute"], "statut": e["statut"], "state": e["etat"], "updated_at": stamp}
        log(f"{e['etat'].upper():4} {p['home']} {int(e['score_dom'] or 0)}-{int(e['score_ext'] or 0)} {p['away']} ({e['minute']}, {e['statut']})")
    if rows:
        r = requests.post(f"{SB}/rest/v1/live?on_conflict=match_id", timeout=30, data=json.dumps(list(rows.values())),
                          headers={**H, "Prefer": "resolution=merge-duplicates,return=minimal"})
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase live: {r.status_code} {r.text[:300]}")
    log(f"{len(rows)} ligne(s) ecrite(s) dans live.")
    return len(tous)


if __name__ == "__main__":
    minutes = float(os.environ.get("LOOP_MIN", "0") or 0)
    if minutes <= 0:
        main()
    else:  # boucle : un passage toutes les 2 minutes tant qu'un match est dans la fenetre
        fin = time.time() + minutes * 60
        while True:
            try:
                n = main()
            except Exception as e:  # une erreur reseau ne tue pas la boucle
                log("ERREUR (on continue):", e)
                n = 1
            if n == 0 or time.time() + PAUSE > fin:
                break
            time.sleep(PAUSE)
