"""Test des coupes CDR / CDF / DFB avec les divisions inférieures du même pays. Lecture seule."""
import io

import pandas as pd
import requests

import test_coupes_bt as T
import test_fa_div as F
from test_coupes_bt import run, report, log, NOMS
from test_meteo import sb_get

PAYS = {  # coupe : (divisions football-data.co.uk, nom du pays)
    "CDR": (["SP1", "SP2"], "Espagne"),
    "CDF": (["F1", "F2"], "France"),
    "DFB": (["D1", "D2"], "Allemagne"),
}
SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526", "2627"]
T.ALIAS.update({
    "ein frankfurt": "eintracht frankfurt", "m gladbach": "borussia monchengladbach", "dortmund": "borussia dortmund",
    "schalke 04": "schalke", "ath madrid": "atletico madrid", "ath bilbao": "athletic club", "sociedad": "real sociedad",
    "betis": "real betis", "vallecano": "rayo vallecano", "espanol": "espanyol", "st etienne": "saint etienne",
    "paris sg": "paris saint germain", "nurnberg": "nurnberg", "greuther furth": "greuther furth", "fortuna dusseldorf": "dusseldorf",
})


def charge(codes):
    frames = []
    for s in SEASONS:
        for c in codes:
            try:
                r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{c}.csv", timeout=60)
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
                log(f"  {c} {s}: {str(e)[:70]}")
    return pd.concat(frames).sort_values("date").reset_index(drop=True) if frames else pd.DataFrame()


def main():
    T.map_cup_names = F.my_map
    allm = sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
    for code, (codes, pays) in PAYS.items():
        log(f"\n== {NOMS[code]} avec les divisions ({pays}) {', '.join(codes)}")
        div = charge(codes)
        if div.empty:
            log("  aucune donnée de division trouvée"); continue
        teams = set(div.home) | set(div.away)
        log(f"  {len(div)} matchs de championnat, {len(teams)} équipes")
        d = run(code, div, [m for m in allm if m["competition"] == code], teams)
        if d is not None and len(d):
            report(code, d)
    log("\nLecture : une coupe n'est publiée que si le modèle est MEILLEUR de façon fiable, "
        "ou au moins égal sur les matchs aux deux équipes connues, avec assez de matchs (au moins 40).")


if __name__ == "__main__":
    main()
