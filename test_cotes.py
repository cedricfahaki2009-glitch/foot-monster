"""Test : notre modèle bat-il les bookmakers sur +/- 2,5 buts ? (lecture seule, aucune mise réelle)"""
import difflib
import io
import os
import re
import unicodedata

import numpy as np
import pandas as pd
import requests

from test_meteo import sb_get, walk_forward, log

COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD,SA,BL1").split(",") if c.strip()]
CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1", "PPL": "P1"}
SEASONS = ["2223", "2324", "2425", "2526"]
PAIRS = [("AvgC>2.5", "AvgC<2.5"), ("B365C>2.5", "B365C<2.5"), ("Avg>2.5", "Avg<2.5"), ("B365>2.5", "B365<2.5")]


def clean(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(fc|cf|afc|ac|as|sc|ssc|us|rc|rcd|ud|cd|sd|ca|club|de|the|1899|1909|04|05|96)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def sim(a, b):
    a, b = clean(a), clean(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    ta, tb = a.split(), b.split()
    if any(x[:4] == y[:4] and len(x) > 3 and len(y) > 3 for x in ta for y in tb):
        return 0.9
    return difflib.SequenceMatcher(None, a, b).ratio()


def load_odds(comp):
    frames = []
    for s in SEASONS:
        url = f"https://www.football-data.co.uk/mmz4281/{s}/{CODES[comp]}.csv"
        try:
            r = requests.get(url, timeout=60)
            if r.status_code != 200:
                log(f"  {comp} {s}: indisponible ({r.status_code})")
                continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
        except Exception as e:
            log(f"  {comp} {s}: erreur {str(e)[:80]}")
            continue
        over = under = None
        for o, u in PAIRS:
            if o in df.columns and u in df.columns:
                over, under = o, u
                break
        if over is None or "HomeTeam" not in df.columns:
            log(f"  {comp} {s}: pas de cotes +/-2,5")
            continue
        out = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                            "oh": df["HomeTeam"], "oa": df["AwayTeam"],
                            "over": pd.to_numeric(df[over], errors="coerce"),
                            "under": pd.to_numeric(df[under], errors="coerce")}).dropna()
        frames.append(out)
        log(f"  {comp} {s}: {len(out)} matchs avec cotes ({over})")
    return pd.concat(frames) if frames else pd.DataFrame()


def attach(preds, odds):
    """Associe chaque match à sa ligne de cotes : même jour, équipes les plus ressemblantes."""
    rows = []
    for r in preds.itertuples():
        c = odds[(odds.date - r.date).abs() <= pd.Timedelta(days=1)]
        best, score = None, 0.0
        for o in c.itertuples():
            sc = sim(r.home, o.oh) + sim(r.away, o.oa)
            if sc > score:
                best, score = o, sc
        if best is not None and score >= 1.2:
            rows.append({**r._asdict(), "over": best.over, "under": best.under})
    return pd.DataFrame(rows)


def report(d):
    n = len(d)
    log(f"\nMatchs avec prédiction ET cotes : {n}")
    if n < 300:
        log("Pas assez de matchs pour conclure (il en faut au moins 300).")
        return
    inv_o, inv_u = 1 / d.over.values, 1 / d.under.values
    pm = inv_o / (inv_o + inv_u)  # probabilité du marché, marge retirée
    pmod = np.clip(d.p25.values, 1e-4, 1 - 1e-4)
    y = (d.tot.values >= 3).astype(float)
    pmk = np.clip(pm, 1e-4, 1 - 1e-4)
    brier = lambda p: ((p - y) ** 2).mean()
    ll = lambda p: -(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()
    log("\n== Qui prévoit le mieux +/- 2,5 buts ? (plus BAS = mieux)")
    log(f"  Marché (bookmakers) : Brier {brier(pmk):.4f}   logloss {ll(pmk):.4f}")
    log(f"  Notre modèle        : Brier {brier(pmod):.4f}   logloss {ll(pmod):.4f}")
    log(f"  Mélange 50/50       : Brier {brier((pmk + pmod) / 2):.4f}   logloss {ll((pmk + pmod) / 2):.4f}")
    log(f"  Marge moyenne des bookmakers : {(inv_o + inv_u - 1).mean() * 100:.1f}%")
    log("\n== Simulation (aucun argent réel) : on parie 1 unité quand notre modèle voit un avantage")
    log("  ROI = gain moyen par unité jouée. Au-dessus de 0 = on gagne, en dessous = on perd.")
    for edge in (0.03, 0.05, 0.08):
        eo, eu = pmod - pm, (1 - pmod) - (1 - pm)
        bet_o, bet_u = eo >= edge, eu >= edge
        prof = np.concatenate([np.where(y[bet_o] == 1, d.over.values[bet_o] - 1, -1.0),
                               np.where(y[bet_u] == 0, d.under.values[bet_u] - 1, -1.0)])
        if len(prof) < 30:
            log(f"  avantage >= {edge * 100:.0f}% : seulement {len(prof)} paris, trop peu")
            continue
        se = prof.std() / np.sqrt(len(prof))
        log(f"  avantage >= {edge * 100:.0f}% : {len(prof)} paris, ROI {prof.mean() * 100:+.1f}% (±{1.96 * se * 100:.1f}%)")
    log("\nLecture : si le marché a un meilleur Brier que nous et que le ROI est négatif, les bookmakers nous battent.")
    log("Un 'value bet' n'est crédible que si le ROI est positif ET sa marge d'erreur reste au-dessus de 0.")


def main():
    matches = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
               if m["status"] == "FINISHED" and m["home_goals"] is not None]
    parts = []
    for code in COMPETITIONS:
        rows = [m for m in matches if m["competition"] == code]
        if len(rows) < 400 or code not in CODES:
            log(f"{code}: ignoré ({len(rows)} matchs)")
            continue
        log(f"== {code}")
        odds = load_odds(code)
        if odds.empty:
            continue
        df = pd.DataFrame({
            "id": [m["id"] for m in rows],
            "date": pd.to_datetime([m["utc_date"] for m in rows], utc=True).tz_convert(None).normalize(),
            "home": [m["home"] for m in rows], "away": [m["away"] for m in rows],
            "hg": [int(m["home_goals"]) for m in rows], "ag": [int(m["away_goals"]) for m in rows]})
        p = walk_forward(df).merge(df[["id", "home", "away"]], left_on="match_id", right_on="id")
        a = attach(p, odds)
        log(f"  {len(a)}/{len(p)} matchs associés à des cotes")
        parts.append(a)
    if parts:
        report(pd.concat(parts))


if __name__ == "__main__":
    main()
