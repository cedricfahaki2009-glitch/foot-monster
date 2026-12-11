"""Test : apprendre aussi avec la Ligue des champions améliore-t-il les prédictions de championnat ?"""
import os

import numpy as np
import pandas as pd

from foot_monster import GoalMachine, summarize, MAXG
from test_meteo import sb_get, log

COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD,SA,BL1").split(",") if c.strip()]


def to_df(rows):
    return pd.DataFrame({
        "date": pd.to_datetime([m["utc_date"] for m in rows], utc=True).tz_convert(None).normalize(),
        "home": [m["home"] for m in rows], "away": [m["away"] for m in rows],
        "hg": [int(m["home_goals"]) for m in rows], "ag": [int(m["away_goals"]) for m in rows]})


def compare(core, extra, w_ml=0.4, step_days=21):
    """Même matchs testés, deux modèles : appris sans / avec la Ligue des champions."""
    core = core.sort_values("date").reset_index(drop=True)
    full = pd.concat([core, extra]).sort_values("date").reset_index(drop=True)
    cur, end = core.date.iloc[int(len(core) * 0.5)], core.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=step_days)
        test = core[(core.date >= cur) & (core.date < nxt)]
        if len(test):
            ma = GoalMachine(w_ml=w_ml).fit(core[core.date < cur])
            mb = GoalMachine(w_ml=w_ml).fit(full[full.date < cur])
            for r in test.itertuples():
                row = {}
                for tag, m in (("sans", ma), ("avec", mb)):
                    M = m.variants(r.home, r.away, r.date)["ensemble"]
                    s = summarize(M)
                    row[tag + "_ll"] = -np.log(max(M[min(r.hg, MAXG), min(r.ag, MAXG)], 1e-12))
                    row[tag + "_br"] = (s["over2.5"] - float(r.hg + r.ag >= 3)) ** 2
                    row[tag + "_ae"] = abs(s["exp_total"] - (r.hg + r.ag))
                    m.observe(r)
                out.append(row)
        cur = nxt
    return pd.DataFrame(out)


def main():
    matches = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
               if m["status"] == "FINISHED" and m["home_goals"] is not None]
    cl = [m for m in matches if m["competition"] == "CL"]
    log(f"{len(cl)} matchs de Ligue des champions en base")
    if len(cl) < 50:
        log("Pas assez de matchs de Ligue des champions : lance d'abord le Robot Foot Monster.")
        return
    parts = []
    for code in COMPETITIONS:
        rows = [m for m in matches if m["competition"] == code]
        if len(rows) < 400:
            log(f"{code}: ignoré ({len(rows)} matchs)")
            continue
        teams = {m["home"] for m in rows} | {m["away"] for m in rows}
        ex = [m for m in cl if m["home"] in teams or m["away"] in teams]
        log(f"{code}: {len(rows)} matchs de championnat, {len(ex)} matchs de Ligue des champions liés")
        parts.append(compare(to_df(rows), to_df(ex)))
    if not parts:
        return
    d = pd.concat(parts)
    n = len(d)
    log(f"\nMatchs de championnat testés : {n} (le modèle ne les voit jamais avant de les prédire)")
    log("Plus BAS = mieux. Gain = sans - avec (positif = la Ligue des champions aide).\n")
    verdict = []
    for k, nom in (("ll", "Erreur sur le score exact"), ("br", "Erreur sur +/-2,5 buts"), ("ae", "Erreur sur le total")):
        diff = (d["sans_" + k] - d["avec_" + k]).values
        se = diff.std() / np.sqrt(n)
        log(f"  {nom:27s} sans {d['sans_' + k].mean():.4f} | avec {d['avec_' + k].mean():.4f} | gain {diff.mean():+.5f} (±{1.96 * se:.5f})")
        if k == "ll":
            verdict = (diff.mean(), 1.96 * se)
    g, m = verdict
    if g - m > 0:
        log("\nVERDICT : la Ligue des champions AMÉLIORE les prédictions. On l'active.")
    elif g + m < 0:
        log("\nVERDICT : la Ligue des champions DEGRADE les prédictions. On ne l'active pas.")
    else:
        log("\nVERDICT : effet trop faible pour être démontré. On ne l'active pas pour l'instant.")


if __name__ == "__main__":
    main()
