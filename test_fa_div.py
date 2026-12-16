"""Test FA Cup avec les divisions inférieures (Championship, League One, League Two, National League). Lecture seule."""
import io
import difflib

import pandas as pd
import requests

import test_coupes_bt as T
from test_coupes_bt import clean_team, ALIAS, frame, run, report, log
from test_meteo import sb_get

DIVS = {"E0": "Premier League", "E1": "Championship", "E2": "League One", "E3": "League Two", "EC": "National League"}
SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526", "2627"]


def canon(name):
    k = clean_team(name)
    return clean_team(ALIAS[k]) if k in ALIAS else k


def load_divs():
    frames = []
    for s in SEASONS:
        for code in DIVS:
            try:
                r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv", timeout=60)
                if r.status_code != 200:
                    continue
                raw = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
                d = pd.DataFrame({"date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce"),
                                  "home": raw["HomeTeam"], "away": raw["AwayTeam"],
                                  "hg": pd.to_numeric(raw["FTHG"], errors="coerce"),
                                  "ag": pd.to_numeric(raw["FTAG"], errors="coerce")}).dropna()
                d[["hg", "ag"]] = d[["hg", "ag"]].astype(int)
                d["div"] = code
                frames.append(d)
            except Exception as e:
                log(f"  {code} {s}: {str(e)[:70]}")
    return pd.concat(frames).sort_values("date").reset_index(drop=True)


def my_map(cup_names, league_names):
    lg = {}
    for n in league_names:
        lg.setdefault(canon(n), n)
    out = {}
    for c in cup_names:
        k = canon(c)
        if k in lg:
            out[c] = lg[k]; continue
        sub = [lk for lk in lg if k and len(k) >= 4 and set(k.split()) <= set(lk.split())]
        if len(sub) == 1:
            out[c] = lg[sub[0]]; continue
        sc = sorted(((difflib.SequenceMatcher(None, k, lk).ratio(), lk) for lk in lg), reverse=True)[:2]
        if sc and sc[0][0] >= 0.88 and (len(sc) < 2 or sc[0][0] - sc[1][0] >= 0.05):
            out[c] = lg[sc[0][1]]
    return out


def main():
    T.map_cup_names = my_map
    log("Chargement des divisions anglaises (10 saisons)…")
    div = load_divs()
    log(f"  {len(div)} matchs, {len(set(div.home) | set(div.away))} équipes")
    allm = sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
    rows = [m for m in allm if m["competition"] == "FAC"]
    teams = set(div.home) | set(div.away)
    log("\n== FA Cup (avec 5 divisions anglaises)")
    d = run("FAC", div[["date", "home", "away", "hg", "ag"]], rows, teams)
    if d is not None and len(d):
        report("FAC", d)
    log("\nLecture : la FA Cup n'est publiée que si le modèle est MEILLEUR de façon fiable, "
        "ou au moins égal sur les matchs aux deux équipes connues.")


if __name__ == "__main__":
    main()
