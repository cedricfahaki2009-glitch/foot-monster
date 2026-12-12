"""Étape 3 : quel poids donner au marché dans la probabilité finale ? (lecture seule)"""
import numpy as np
import pandas as pd

from test_meteo import sb_get, walk_forward, log
from test_cotes import COMPETITIONS, CODES, load_odds, attach


def brier(p, y):
    return (p - y) ** 2


def verdict(d):
    m, e = d.mean(), 1.96 * d.std() / np.sqrt(len(d))
    return m, e


def analyse(d):
    d = d.sort_values("date").reset_index(drop=True)
    n = len(d)
    log(f"\nMatchs avec prédiction ET cotes : {n}")
    if n < 300:
        log("Pas assez de matchs pour conclure (il en faut au moins 300).")
        return
    inv_o, inv_u = 1 / d.over.values, 1 / d.under.values
    pk = np.clip(inv_o / (inv_o + inv_u), 1e-4, 1 - 1e-4)   # marché, marge retirée
    pm = np.clip(d.p25.values, 1e-4, 1 - 1e-4)               # notre modèle
    y = (d.tot.values >= 3).astype(float)
    ws = np.round(np.arange(0, 1.01, 0.1), 1)
    log("\n== Brier selon le poids donné au marché (plus BAS = mieux)")
    scores = {}
    for w in ws:
        scores[w] = brier(w * pk + (1 - w) * pm, y)
        log(f"  {int(w * 100):3d} % marché : {scores[w].mean():.4f}")
    best = min(ws, key=lambda w: scores[w].mean())
    log(f"\nMeilleur poids sur tous les matchs : {int(best * 100)} % marché")

    # Choix honnête : on choisit le poids sur la 1re moitié, on juge sur la 2e
    h = n // 2
    wb = min(ws, key=lambda w: scores[w][:h].mean())
    log(f"Poids choisi sur la 1re moitié : {int(wb * 100)} % ; jugé sur la 2e moitié ({n - h} matchs)")
    fin = brier(wb * pk[h:] + (1 - wb) * pm[h:], y[h:])
    for nom, ref in (("marché seul", brier(pk[h:], y[h:])), ("notre modèle seul", brier(pm[h:], y[h:]))):
        diff = ref - fin   # > 0 : le mélange fait mieux
        m, e = verdict(diff)
        if m - e > 0:
            v = "MEILLEUR de façon fiable"
        elif m + e < 0:
            v = "MOINS BON de façon fiable"
        else:
            v = "écart trop faible pour être démontré"
        log(f"  Mélange contre {nom} : gain {m:+.5f} (±{e:.5f}) -> {v}")

    # Correction de calibration : p_final = sigmoïde(a + b*logit(marché) + c*logit(modèle))
    lg = lambda p: np.log(p / (1 - p))
    X = np.column_stack([np.ones(n), lg(pk), lg(pm)])
    beta = np.zeros(3)
    for _ in range(50):
        p = 1 / (1 + np.exp(-X[:h] @ beta))
        g = X[:h].T @ (y[:h] - p)
        H = (X[:h] * (p * (1 - p))[:, None]).T @ X[:h] + 1e-6 * np.eye(3)
        beta = beta + np.linalg.solve(H, g)
    pc = 1 / (1 + np.exp(-X[h:] @ beta))
    log(f"\n== Version 'filtrée' (régression, apprise sur la 1re moitié) : a={beta[0]:+.2f} marché={beta[1]:+.2f} modèle={beta[2]:+.2f}")
    m, e = verdict(brier(pk[h:], y[h:]) - brier(pc, y[h:]))
    log(f"  contre marché seul : gain {m:+.5f} (±{e:.5f})")
    log("\nLecture : un gain positif dont la marge d'erreur reste au-dessus de 0 est démontré.")
    log("Sinon, on garde le poids le plus simple et on le dit honnêtement.")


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
        analyse(pd.concat(parts))


if __name__ == "__main__":
    main()
