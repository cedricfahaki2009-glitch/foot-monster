"""Robot Foot Monster : récupère les matchs, apprend, prédit, range tout dans Supabase."""
import difflib
import io
import json
import os
import re
import sys
import unicodedata
from collections import Counter
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd
import requests

from foot_monster import GoalMachine, backtest, summarize
from csvleagues import CSV_LEAGUES, CSV_ODDS, fetch_matches_csv

FD_KEY = os.environ["FOOTBALL_DATA_KEY"]
SB_URL = os.environ["SUPABASE_URL"].strip().rstrip("/")
SB_KEY = os.environ["SUPABASE_SERVICE_KEY"].strip()
COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD").split(",") if c.strip()]
USE_HISTORY = os.environ.get("USE_HISTORY", "1").strip() == "1"  # 10 saisons de résultats (football-data.co.uk)
HIST_CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1", "PPL": "P1", "ELC": "E1", "BL2": "D2", "DED": "N1"}
HIST_SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
USE_CL = os.environ.get("USE_CL", "0").strip() == "1"  # utiliser la Ligue des champions pour apprendre
SB_HEADERS = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- football-data.org
def fd_get(path, params=None):
    r = None
    for _ in range(4):
        r = requests.get("https://api.football-data.org/v4" + path, headers={"X-Auth-Token": FD_KEY},
                         params=params, timeout=30)
        if r.status_code == 429:  # trop de requêtes : on attend
            log("  limite atteinte, pause 65 s")
            time.sleep(65)
            continue
        return r
    return r


def fetch_matches(code):
    if code in CSV_LEAGUES:
        return fetch_matches_csv(code)
    today = date.today()
    cy = today.year if today.month >= 7 else today.year - 1
    rows = []
    for season in (cy - 2, cy - 1, cy):
        r = fd_get(f"/competitions/{code}/matches", {"season": season})
        if r.status_code != 200:
            log(f"  {code} saison {season}: indisponible (code {r.status_code}) {r.text[:200]}")
            time.sleep(7)
            continue
        rows += parse_matches(r.json(), code, season)
        time.sleep(7)  # 10 requêtes max par minute en version gratuite
    if not rows:  # dernier essai : sans préciser la saison
        log(f"  {code}: essai sans saison")
        r = fd_get(f"/competitions/{code}/matches")
        if r.status_code == 200:
            rows += parse_matches(r.json(), code, cy)
        else:
            log(f"  {code} sans saison: code {r.status_code} {r.text[:200]}")
        time.sleep(7)
    log(f"  {code}: {len(rows)} matchs récupérés")
    return rows


def parse_matches(data, code, season):
    out = []
    for m in data.get("matches", []):
        ft = (m.get("score") or {}).get("fullTime") or {}
        out.append({
            "id": m["id"], "competition": code, "season": season, "utc_date": m["utcDate"],
            "status": m["status"], "home": m["homeTeam"]["name"], "away": m["awayTeam"]["name"],
            "home_goals": ft.get("home"), "away_goals": ft.get("away"),
        })
    return out


# ---------------------------------------------------------------- Supabase
def sb_upsert(table, rows, conflict):
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        r = requests.post(f"{SB_URL}/rest/v1/{table}?on_conflict={conflict}",
                          headers={**SB_HEADERS, "Prefer": "resolution=merge-duplicates,return=minimal"},
                          data=json.dumps(chunk), timeout=60)
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase {table}: {r.status_code} {r.text[:300]}")


def sb_insert(table, rows):
    r = requests.post(f"{SB_URL}/rest/v1/{table}", headers={**SB_HEADERS, "Prefer": "return=minimal"},
                      data=json.dumps(rows), timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase {table}: {r.status_code} {r.text[:300]}")


def last_run(code):
    r = requests.get(f"{SB_URL}/rest/v1/model_runs", headers=SB_HEADERS, timeout=30,
                     params={"competition": f"eq.{code}", "order": "run_at.desc", "limit": 1})
    if r.status_code == 200 and r.json():
        return r.json()[0]
    return None


# ---------------------------------------------------------------- historique long (football-data.co.uk)
def load_history(code):
    frames = []
    for s in HIST_SEASONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{HIST_CODES[code]}.csv", timeout=60)
            if r.status_code != 200:
                continue
            raw = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
            d = pd.DataFrame({"date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce"),
                              "home": raw["HomeTeam"], "away": raw["AwayTeam"],
                              "hg": pd.to_numeric(raw["FTHG"], errors="coerce"),
                              "ag": pd.to_numeric(raw["FTAG"], errors="coerce")}).dropna()
            d[["hg", "ag"]] = d[["hg", "ag"]].astype(int)
            frames.append(d)
        except Exception as e:
            log(f"  historique {code} {s}: {str(e)[:80]}")
    return pd.concat(frames).reset_index(drop=True) if frames else pd.DataFrame()


def map_names(hist, df):
    """Les deux sources écrivent les noms d'équipes différemment. On les associe grâce aux matchs
    présents dans les deux (même jour, même score) : le nom qui revient le plus souvent gagne."""
    def count(shift, names):
        votes = {}
        a = hist.assign(date=hist.date + pd.Timedelta(days=shift))
        m = a.merge(df[["date", "home", "away", "hg", "ag"]], on=["date", "hg", "ag"], suffixes=("_h", "_o"))
        for col in ("home", "away"):
            for x, y in zip(m[col + "_h"], m[col + "_o"]):
                if names is None or x in names:
                    votes.setdefault(x, Counter())[y] += 1
        return votes

    mapping, used = {}, set()

    def keep(votes):
        best = []
        for x, c in votes.items():
            top = c.most_common(2)
            n = top[0][1]
            second = top[1][1] if len(top) > 1 else 0
            if n >= 5 and n >= 2 * second:
                best.append((n, x, top[0][0]))
        for n, x, y in sorted(best, reverse=True):  # une équipe de chaque côté, la plus sûre d'abord
            if x not in mapping and y not in used:
                mapping[x] = y
                used.add(y)

    keep(count(0, None))
    todo = set(hist.home) | set(hist.away)
    for shift in (-1, 1):  # certains matchs tardifs changent de jour entre les deux sources
        left = todo - set(mapping)
        if left:
            keep(count(shift, left))
    return mapping


# ---------------------------------------------------------------- apprentissage
def choose_weight(code, df):
    """Une fois par jour, le robot teste ses variantes sur des matchs passés et garde la meilleure."""
    last = last_run(code)
    if last:
        age = pd.Timestamp.now(tz="UTC") - pd.Timestamp(last["run_at"])
        if age < pd.Timedelta(hours=20):
            return float(last["metrics"].get("best_w", 0.0))
    if len(df) < 400:
        log(f"  {code}: pas assez de matchs pour le test ({len(df)}), modèle Dixon-Coles seul")
        return 0.0
    log(f"  {code}: test d'auto-évaluation en cours...")
    n = len(df)
    first = int((df.date < df.date.max() - pd.Timedelta(days=365)).sum())  # on teste sur la dernière année
    sf = min(max(first / n, 0.3), 0.9)
    results = {w: backtest(df, start_frac=sf, step_days=28, w_ml=w, verbose=False) for w in (0.0, 0.4)}
    best = min(results, key=lambda w: results[w].loc["ensemble", "logloss_score"])
    metrics = {"best_w": best, "n_matches": int(len(df)),
               "models": results[best].to_dict(orient="index"),
               "ensemble_by_weight": {str(w): float(r.loc["ensemble", "logloss_score"]) for w, r in results.items()}}
    sb_insert("model_runs", [{"competition": code, "n_train": int(len(df)), "metrics": metrics}])
    log(f"  {code}: meilleur poids ML = {best}")
    return float(best)


# ---------------------------------------------------------------- coupes (données rangées par cups.py)
CUPS = {"CDR": "PD", "FAC": "PL", "CDF": "FL1", "DFB": "BL1", "CAFCL": None}  # coupe -> championnat dont elle reprend les équipes
CUPSTOP = {"fc", "afc", "cf", "ac", "sc", "ssc", "rc", "rcd", "ud", "cd", "ca", "sv", "vfb", "vfl", "tsg", "fsv", "club",
           "de", "the", "1899", "1909", "04", "05", "96", "1901", "calcio", "ssd", "as", "us", "1", "and"}
ALIAS = {"wolves": "wolverhampton wanderers", "man united": "manchester united", "man city": "manchester city",
         "spurs": "tottenham hotspur", "tottenham": "tottenham hotspur", "nottm forest": "nottingham forest",
         "west brom": "west bromwich albion", "newcastle": "newcastle united", "leeds": "leeds united",
         "west ham": "west ham united", "brighton": "brighton hove albion", "leicester": "leicester city",
         "bayern munich": "bayern munchen", "borussia monchengladbach": "borussia monchengladbach",
         "monchengladbach": "borussia monchengladbach", "leverkusen": "bayer 04 leverkusen", "psg": "paris saint germain",
         "paris sg": "paris saint germain", "marseille": "olympique marseille", "lyon": "olympique lyonnais"}


def clean_team(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("&", " "))
    toks = [t for t in s.split() if t not in CUPSTOP]
    return " ".join(toks)


def map_cup_names(cup_names, league_names):
    """Associe les noms des équipes de coupe aux noms du championnat quand c'est sûr ; sinon on garde le nom de la coupe."""
    lg = {}
    for n in league_names:
        lg.setdefault(clean_team(n), n)
    mapping, doubt = {}, []
    for c in cup_names:
        k = clean_team(c)
        k = clean_team(ALIAS.get(k, k)) if k in ALIAS else k
        if k in lg:
            mapping[c] = lg[k]
            continue
        sub = [lk for lk in lg if k and len(k) >= 5 and set(k.split()) <= set(lk.split())]
        if len(sub) == 1:
            mapping[c] = lg[sub[0]]
            continue
        sc = sorted(((difflib.SequenceMatcher(None, k, lk).ratio(), lk) for lk in lg), reverse=True)[:2]
        if sc and sc[0][0] >= 0.88 and (len(sc) < 2 or sc[0][0] - sc[1][0] >= 0.05):
            mapping[c] = lg[sc[0][1]]
        elif sc and sc[0][0] >= 0.6:
            doubt.append(f"{c}~{lg[sc[0][1]]}")
    return mapping, doubt


def read_cup_rows(code):
    r = requests.get(f"{SB_URL}/rest/v1/matches", headers=SB_HEADERS, timeout=60,
                     params={"competition": f"eq.{code}", "select": "*", "limit": "5000"})
    if r.status_code != 200:
        raise RuntimeError(f"lecture des matchs de {code}: {r.status_code} {r.text[:200]}")
    return r.json()


DOM = {}  # matchs des championnats nationaux (gardés pour apprendre la Ligue des champions)


def run_competition(code, cl_rows=()):
    log(f"== {code}")
    if code == "CL":  # déjà récupérée et rangée dans Supabase par main()
        rows = cl_rows
    elif code in CUPS:  # coupes : rangées dans Supabase par cups.py
        rows = read_cup_rows(code)
    else:
        rows = fetch_matches(code)
    if not rows:
        raise RuntimeError("aucun match récupéré")
    if code not in CUPS and code != "CL":
        sb_upsert("matches", rows, "id")
    parent = CUPS.get(code)
    if code in CUPS and parent in DOM:  # on reconnaît les équipes du championnat pour réutiliser leurs notes
        lt = set(DOM[parent].home) | set(DOM[parent].away)
        mp, doubt = map_cup_names({r["home"] for r in rows} | {r["away"] for r in rows}, lt)
        for r in rows:
            r["home"], r["away"] = mp.get(r["home"], r["home"]), mp.get(r["away"], r["away"])
        log(f"  {code}: {len(mp)} équipes reconnues dans {parent}" + (f" ; à vérifier : {doubt[:8]}" if doubt else ""))

    done = [r for r in rows if r["status"] == "FINISHED" and r["home_goals"] is not None and r["away_goals"] is not None]
    df = pd.DataFrame({
        "date": pd.to_datetime([r["utc_date"] for r in done], utc=True).tz_convert(None).normalize(),
        "home": [r["home"] for r in done], "away": [r["away"] for r in done],
        "hg": [int(r["home_goals"]) for r in done], "ag": [int(r["away_goals"]) for r in done],
    })
    df["core"] = True
    if USE_HISTORY and code in HIST_CODES:
        try:
            hist = load_history(code)
            if len(hist):
                mp = map_names(hist, df)
                hist["home"], hist["away"] = hist.home.map(lambda t: mp.get(t, t)), hist.away.map(lambda t: mp.get(t, t))
                hist = hist[hist.date < df.date.min()].copy()
                hist["core"] = False
                df = pd.concat([df, hist])
                log(f"  {code}: + {len(hist)} matchs plus anciens (historique), {len(mp)} équipes reconnues")
        except Exception as e:
            log(f"  {code}: historique ignoré ({str(e)[:100]})")
    if code in CUPS and parent in DOM:  # la coupe apprend aussi du championnat correspondant
        df = pd.concat([df, DOM[parent].assign(core=False)])
        log(f"  {code}: + {len(DOM[parent])} matchs du championnat {parent} pour apprendre")
    if code == "CL" and DOM:  # la Ligue des champions apprend aussi des championnats nationaux
        for d in DOM.values():
            df = pd.concat([df, d.assign(core=False)])
        log(f"  CL: + {sum(len(d) for d in DOM.values())} matchs des championnats nationaux pour apprendre")
    if USE_CL and cl_rows and code != "CL" and code not in CUPS:  # matchs de Ligue des champions des équipes de ce championnat
        teams = {r["home"] for r in rows} | {r["away"] for r in rows}
        ex = [r for r in cl_rows if r["status"] == "FINISHED" and r["home_goals"] is not None
              and r["away_goals"] is not None and (r["home"] in teams or r["away"] in teams)]
        if ex:
            dx = pd.DataFrame({
                "date": pd.to_datetime([r["utc_date"] for r in ex], utc=True).tz_convert(None).normalize(),
                "home": [r["home"] for r in ex], "away": [r["away"] for r in ex],
                "hg": [int(r["home_goals"]) for r in ex], "ag": [int(r["away_goals"]) for r in ex]})
            dx["core"] = False
            df = pd.concat([df, dx])
            log(f"  {code}: + {len(ex)} matchs de Ligue des champions pour apprendre")
    df = df.sort_values("date").reset_index(drop=True)
    if len(df) < 100:
        raise RuntimeError(f"seulement {len(df)} matchs terminés, il en faut 100")

    if code != "CL" and code not in CUPS:
        DOM[code] = df.drop(columns=["core"]).copy()
    w = 0.0 if (code == "CL" or code in CUPS) else choose_weight(code, df)
    machine = GoalMachine(w_ml=w).fit(df)

    limit = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=14)
    preds = []
    for r in rows:
        if r["status"] not in ("SCHEDULED", "TIMED"):
            continue
        when = pd.Timestamp(r["utc_date"])
        if when > limit:
            continue
        M = machine.variants(r["home"], r["away"], when.tz_convert(None).normalize())["ensemble"]
        s = summarize(M)
        best = np.argsort(M, axis=None)[::-1][:5]
        top_scores = [[f"{k // M.shape[1]}-{k % M.shape[1]}", round(float(M.flat[k]), 4)] for k in best]
        diff = np.zeros(7)  # écart de buts domicile - extérieur : -3 ou moins ... +3 ou plus
        for a in range(M.shape[0]):
            for b in range(M.shape[1]):
                diff[min(max(a - b, -3), 3) + 3] += M[a, b]
        pt = [float(x) for x in s["p_total"]]
        i, j, _ = s["top_score"]
        preds.append({
            "match_id": r["id"], "competition": code, "utc_date": r["utc_date"], "home": r["home"], "away": r["away"],
            "exp_home": round(s["exp_home"], 3), "exp_away": round(s["exp_away"], 3), "exp_total": round(s["exp_total"], 3),
            "over05": round(s["over0.5"], 4), "over15": round(s["over1.5"], 4), "over25": round(s["over2.5"], 4),
            "over35": round(s["over3.5"], 4), "over45": round(s["over4.5"], 4), "btts": round(s["btts"], 4),
            "p_home": round(s["p_home"], 4), "p_draw": round(s["p_draw"], 4), "p_away": round(s["p_away"], 4),
            "top_score": f"{i}-{j}", "p_total": [round(x, 4) for x in pt[:7]] + [round(sum(pt[7:]), 4)],
            "top_scores": top_scores, "p_diff": [round(float(x), 4) for x in diff],
            "w_ml": w, "updated_at": pd.Timestamp.now(tz="UTC").isoformat(),
        })
    if preds:
        sb_upsert("predictions", preds, "match_id")
        if CSV_ODDS.get(code):
            sb_upsert("odds", [o for o in CSV_ODDS[code] if o["match_id"] in {p["match_id"] for p in preds}], "match_id")
    log(f"  {code}: {len(df)} matchs appris, {len(preds)} prédictions enregistrées")


def main():
    log(f"Clé football-data : {len(FD_KEY)} caractères (attendu : environ 32)")
    failed = 0
    cl_rows = []
    try:  # la Ligue des champions est rangée dans Supabase (sert à apprendre, et aux tests)
        cl_rows = fetch_matches("CL")
        if cl_rows:
            sb_upsert("matches", cl_rows, "id")
    except Exception as e:
        log(f"  Ligue des champions ignorée : {e}")
    for code in COMPETITIONS:
        try:
            run_competition(code, cl_rows)
        except Exception as e:  # une ligue en panne ne bloque pas les autres
            failed += 1
            log(f"  ERREUR {code}: {e}")
    if failed == len(COMPETITIONS):
        sys.exit(1)


if __name__ == "__main__":
    main()
