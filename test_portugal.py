"""Test Liga Portugal : le modèle bat-il les bookmakers ? Tout vient du même fichier football-data.co.uk
(résultats + cotes), donc pas d'association de noms d'équipes et 10 saisons de matchs."""
import io
import numpy as np
import pandas as pd
import requests

from test_meteo import walk_forward, log
from test_cotes import PAIRS, report
from test_1x2 import TRIOS, walk_forward_1x2, analyse

SAISONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]


def charger():
    res, od, o1 = [], [], []
    for s in SAISONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/P1.csv", timeout=60)
            if r.status_code != 200:
                log(f"  P1 {s}: indisponible ({r.status_code})"); continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
        except Exception as e:
            log(f"  P1 {s}: erreur {str(e)[:80]}"); continue
        d = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                          "home": df["HomeTeam"], "away": df["AwayTeam"],
                          "hg": pd.to_numeric(df["FTHG"], errors="coerce"), "ag": pd.to_numeric(df["FTAG"], errors="coerce")})
        pair = next((p for p in PAIRS if all(c in df.columns for c in p)), None)
        trio = next((t for t in TRIOS if all(c in df.columns for c in t)), None)
        if pair:
            d["over"], d["under"] = pd.to_numeric(df[pair[0]], errors="coerce"), pd.to_numeric(df[pair[1]], errors="coerce")
        if trio:
            d["kh"], d["kd"], d["ka"] = [pd.to_numeric(df[c], errors="coerce") for c in trio]
        d = d.dropna(subset=["date", "home", "away", "hg", "ag"])
        log(f"  P1 {s}: {len(d)} matchs, cotes +/-2,5 {'oui' if pair else 'non'}, cotes 1X2 {'oui' if trio else 'non'}")
        res.append(d)
    return pd.concat(res).sort_values("date").reset_index(drop=True)


def main():
    d = charger()
    d["id"] = range(len(d))
    d["hg"], d["ag"] = d.hg.astype(int), d.ag.astype(int)
    df = d[["id", "date", "home", "away", "hg", "ag"]]
    log(f"\nTotal : {len(df)} matchs de Liga Portugal")
    odds_cols = [c for c in ("over", "under", "kh", "kd", "ka") if c in d.columns]
    base = d[["id"] + odds_cols]

    log("\n##### +/- 2,5 buts")
    p = walk_forward(df).merge(df[["id", "home", "away"]], left_on="match_id", right_on="id").merge(base, on="id")
    report(p.dropna(subset=["over", "under"]))

    log("\n##### Résultat 1X2")
    q = walk_forward_1x2(df).merge(base, left_on="match_id", right_on="id")
    analyse(q.dropna(subset=["kh", "kd", "ka"]))


if __name__ == "__main__":
    main()
