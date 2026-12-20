"""Test : corriger les probabilités +/-2,5 du modèle (calibration apprise sur le passé) améliore-t-il les résultats ? Lecture seule."""
import numpy as np
import pandas as pd

from test_meteo import sb_get, log
from test_cotes import COMPETITIONS, CODES, load_odds, attach
from test_profil import walk_full, juge


def lg(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def fit_logit(X, y, ridge=1.0):
    beta = np.zeros(X.shape[1])
    for _ in range(40):
        p = 1 / (1 + np.exp(-X @ beta))
        g = X.T @ (y - p) - ridge * beta * (np.arange(len(beta)) > 0)
        H = (X * (p * (1 - p))[:, None]).T @ X + ridge * np.diag((np.arange(len(beta)) > 0).astype(float)) + 1e-6 * np.eye(len(beta))
        beta = beta + np.linalg.solve(H, g)
    return beta


def features(d, comps, ligues):
    cols = [np.ones(len(d)), lg(d.p25.values)]
    if ligues:
        cols += [(d.comp.values == c).astype(float) for c in comps[1:]]
    return np.column_stack(cols)


def main():
    matches = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
               if m["status"] == "FINISHED" and m["home_goals"] is not None]
    parts = []
    for code in COMPETITIONS:
        rows = [m for m in matches if m["competition"] == code]
        if len(rows) < 400 or code not in CODES:
            continue
        log(f"Calcul {code}…")
        df = pd.DataFrame({
            "id": [m["id"] for m in rows],
            "date": pd.to_datetime([m["utc_date"] for m in rows], utc=True).tz_convert(None).normalize(),
            "home": [m["home"] for m in rows], "away": [m["away"] for m in rows],
            "hg": [int(m["home_goals"]) for m in rows], "ag": [int(m["away_goals"]) for m in rows]})
        p = walk_full(df)
        a = attach(p, load_odds(code))
        a["comp"] = code
        parts.append(a)
    if not parts:
        log("Pas de données."); return
    d = pd.concat(parts).sort_values("date").reset_index(drop=True)
    d["y"] = (d.tot >= 3).astype(float)
    d["pk"] = np.clip((1 / d.over) / (1 / d.over + 1 / d.under), 1e-4, 1 - 1e-4)
    n = len(d)
    log(f"\nMatchs avec prédiction ET cotes : {n}")
    if n < 600:
        log("Pas assez de matchs (il en faut au moins 600)."); return
    comps = sorted(d.comp.unique())
    start = int(n * 0.4)                          # on apprend la correction sur les 40 % premiers, puis on avance par blocs
    blocks = list(range(start, n, 100))
    out = {"simple": np.full(n, np.nan), "ligue": np.full(n, np.nan)}
    for b in blocks:
        tr, te = slice(0, b), slice(b, min(b + 100, n))
        for nom, lig in (("simple", False), ("ligue", True)):
            beta = fit_logit(features(d.iloc[tr], comps, lig), d.y.values[tr])
            out[nom][te] = 1 / (1 + np.exp(-features(d.iloc[te], comps, lig) @ beta))
    m = ~np.isnan(out["simple"])
    t = d[m]; y = t.y.values; pm = np.clip(t.p25.values, 1e-4, 1 - 1e-4); pk = t.pk.values
    log(f"Matchs jugés (jamais vus par la correction) : {len(t)}")
    br = lambda p: (p - y) ** 2
    log("\n== 1) Le modèle seul, avant et après correction (Brier : plus BAS = mieux)")
    log(f"  brut                          : {br(pm).mean():.4f}")
    for nom in ("simple", "ligue"):
        pc = np.clip(out[nom][m], 1e-4, 1 - 1e-4)
        mm, e, v = juge(br(pm) - br(pc))
        log(f"  corrigé ({nom:6s})              : {br(pc).mean():.4f}   gain {mm:+.5f} (±{e:.5f}) -> {v}")
    log(f"  marché (bookmakers)           : {br(pk).mean():.4f}")

    log("\n== 2) La probabilité finale de la page (90 % marché + 10 % modèle), avant et après correction")
    f0 = .9 * pk + .1 * pm
    log(f"  finale actuelle               : {br(f0).mean():.4f}")
    for nom in ("simple", "ligue"):
        pc = np.clip(out[nom][m], 1e-4, 1 - 1e-4)
        f1 = .9 * pk + .1 * pc
        mm, e, v = juge(br(f0) - br(f1))
        log(f"  finale avec correction ({nom:6s}) : {br(f1).mean():.4f}   gain {mm:+.5f} (±{e:.5f}) -> {v}")
    log("\n== 3) Un poids plus fort pour le modèle corrigé devient-il utile ? (marché + modèle corrigé 'ligue')")
    pc = np.clip(out["ligue"][m], 1e-4, 1 - 1e-4)
    for w in (0.0, 0.1, 0.2, 0.3, 0.5):
        f = (1 - w) * pk + w * pc
        mm, e, v = juge(br(pk) - br(f))
        log(f"  {int(w * 100):3d} % modèle corrigé : Brier {br(f).mean():.4f} | gain contre marché seul {mm:+.5f} (±{e:.5f}) -> {v}")
    log("\nLecture : la correction n'est adoptée que si le gain est positif ET démontré. Le point 2 est celui qui compte pour la page.")
    log("S'il n'est pas démontré, on laisse la page telle quelle : le poids de 10 % du modèle est trop faible pour que la correction change quoi que ce soit.")


if __name__ == "__main__":
    main()
