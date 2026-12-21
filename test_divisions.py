"""Test des deuxièmes divisions (Championship, Segunda, Bundesliga 2, Serie B) : le modèle bat-il les bookmakers ?
Résultats + cotes viennent du même fichier football-data.co.uk (pas d'association de noms)."""
import io
import os
import pandas as pd
import requests

from test_meteo import walk_forward, log
from test_cotes import PAIRS, report
from test_1x2 import TRIOS, walk_forward_1x2, analyse

SAISONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
LIGUES = [("E1", "Championship (Angleterre D2)"), ("SP2", "Segunda Division (Espagne D2)"),
          ("D2", "Bundesliga 2 (Allemagne D2)"), ("I2", "Serie B (Italie D2)")]


def charger(code):
    res = []
    for s in SAISONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv", timeout=60)
            if r.status_code != 200:
                log(f"  {code} {s}: indisponible ({r.status_code})"); continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
        except Exception as e:
            log(f"  {code} {s}: erreur {str(e)[:80]}"); continue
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
        log(f"  {code} {s}: {len(d)} matchs, cotes +/-2,5 {'oui' if pair else 'non'}, cotes 1X2 {'oui' if trio else 'non'}")
        res.append(d)
    return pd.concat(res).sort_values("date").reset_index(drop=True) if res else pd.DataFrame()


def une_ligue(code, nom):
    log(f"\n\n################ {nom} ################")
    d = charger(code)
    if len(d) < 800:
        log("Pas assez de matchs, ligue ignorée."); return
    d["id"] = range(len(d))
    d["hg"], d["ag"] = d.hg.astype(int), d.ag.astype(int)
    df = d[["id", "date", "home", "away", "hg", "ag"]]
    log(f"Total : {len(df)} matchs")
    cols = [c for c in ("over", "under", "kh", "kd", "ka") if c in d.columns]
    base = d[["id"] + cols]
    log("\n##### +/- 2,5 buts")
    p = walk_forward(df).merge(df[["id", "home", "away"]], left_on="match_id", right_on="id").merge(base, on="id")
    report(p.dropna(subset=["over", "under"]))
    log("\n##### Résultat 1X2")
    q = walk_forward_1x2(df).merge(base, left_on="match_id", right_on="id")
    analyse(q.dropna(subset=["kh", "kd", "ka"]))


def main():
    only = os.environ.get("ONLY", "").strip()
    for code, nom in LIGUES:
        if only and code != only:
            continue
        try:
            une_ligue(code, nom)
        except Exception as e:
            log(f"  ERREUR {code}: {e}")


if __name__ == "__main__":
    main()
