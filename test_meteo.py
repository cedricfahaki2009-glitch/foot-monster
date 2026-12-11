"""Test : la météo améliore-t-elle les prédictions de buts ? (aucune écriture, lecture seule)"""
import json
import os

import numpy as np
import pandas as pd
import requests
from sklearn.linear_model import PoissonRegressor

from foot_monster import GoalMachine, summarize

SB_URL = os.environ["SUPABASE_URL"].strip().rstrip("/")
SB_KEY = os.environ["SUPABASE_SERVICE_KEY"].strip()
H = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}"}
COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD").split(",") if c.strip()]


def sb_get(table, params=None):
    out, offset = [], 0
    while True:
        r = requests.get(f"{SB_URL}/rest/v1/{table}", headers=H, params={**(params or {}), "limit": 1000, "offset": offset}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"Supabase {table}: {r.status_code} {r.text[:200]}")
        rows = r.json()
        out += rows
        if len(rows) < 1000:
            return out
        offset += 1000


def log(*a):
    print(*a, flush=True)


def walk_forward(df, w_ml=0.4, start_frac=0.5, step_days=21):
    """Prédictions de base honnêtes : le modèle ne voit jamais le match qu'il prédit."""
    df = df.sort_values("date").reset_index(drop=True)
    cur, end = df.date.iloc[int(len(df) * start_frac)], df.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=step_days)
        train, test = df[df.date < cur], df[(df.date >= cur) & (df.date < nxt)]
        if len(test):
            m = GoalMachine(w_ml=w_ml).fit(train)
            for r in test.itertuples():
                s = summarize(m.variants(r.home, r.away, r.date)["ensemble"])
                out.append({"match_id": r.id, "date": r.date, "base": s["exp_total"], "tot": r.hg + r.ag,
                            "p25": s["over2.5"]})
                m.observe(r)
        cur = nxt
    return pd.DataFrame(out)


def dev(y, mu):
    mu = np.maximum(mu, 1e-6)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(y > 0, y * np.log(y / mu), 0.0)
    return 2 * (t - (y - mu))


def make_X(d, weather):
    cols = [np.log(d.base.values)]
    if weather:
        cols += [d.temp.values, d.rain.values, d.wind.values]
    return np.column_stack(cols)


def analyse(d):
    d = d.sort_values("date").reset_index(drop=True)
    n = len(d)
    log(f"\nMatchs testés (prédits sans les avoir vus, météo connue) : {n}")
    if n < 300:
        log("Pas assez de matchs avec météo pour conclure (il en faut au moins 300).")
        return
    # 1) lecture directe : les buts réels selon la météo, comparés à ce que le modèle attendait
    d["ecart"] = d.tot - d.base
    log("\n== Écart moyen (buts réels - buts prévus), >0 = plus de buts que prévu")
    d["pluie"] = pd.cut(d.rain, [-1, 0.05, 1.5, 100], labels=["sec", "pluie faible", "pluie forte"])
    d["vent"] = pd.qcut(d.wind, 3, labels=["vent faible", "vent moyen", "vent fort"], duplicates="drop")
    d["chaleur"] = pd.qcut(d.temp, 3, labels=["froid", "doux", "chaud"], duplicates="drop")
    for col in ("pluie", "vent", "chaleur"):
        g = d.groupby(col, observed=True).ecart.agg(["mean", "count"])
        for k, r in g.iterrows():
            se = d[d[col] == k].ecart.std() / np.sqrt(max(r["count"], 1))
            log(f"  {col:8s} {str(k):13s} écart {r['mean']:+.3f} (±{1.96 * se:.3f})  n={int(r['count'])}")
    # 2) test honnête dans le temps : on s'entraîne sur le passé, on teste sur le futur
    cuts = np.linspace(0.4, 1.0, 6)
    dev_base, dev_cal, dev_w = [], [], []
    for a, b in zip(cuts[:-1], cuts[1:]):
        tr, te = d.iloc[: int(n * a)], d.iloc[int(n * a): int(n * b)]
        if len(te) == 0:
            continue
        mu_cal = PoissonRegressor(alpha=0.05).fit(make_X(tr, False), tr.tot).predict(make_X(te, False))
        mean, std = tr[["temp", "rain", "wind"]].mean(), tr[["temp", "rain", "wind"]].std().replace(0, 1)
        z = lambda x: x.assign(**{c: (x[c] - mean[c]) / std[c] for c in ("temp", "rain", "wind")})
        mu_w = PoissonRegressor(alpha=0.05).fit(make_X(z(tr), True), tr.tot).predict(make_X(z(te), True))
        dev_base.append(dev(te.tot.values, te.base.values))
        dev_cal.append(dev(te.tot.values, mu_cal))
        dev_w.append(dev(te.tot.values, mu_w))
    db, dc, dw = (np.concatenate(x) for x in (dev_base, dev_cal, dev_w))
    diff = dc - dw  # >0 : avec météo c'est meilleur
    se = diff.std() / np.sqrt(len(diff))
    log(f"\n== Test dans le temps sur {len(db)} matchs (erreur moyenne, plus BAS = mieux)")
    log(f"  Modèle seul                  : {db.mean():.4f}")
    log(f"  Modèle recalé (sans météo)   : {dc.mean():.4f}")
    log(f"  Modèle + météo               : {dw.mean():.4f}")
    log(f"  Gain de la météo             : {diff.mean():+.5f}  (intervalle ±{1.96 * se:.5f})")
    if diff.mean() - 1.96 * se > 0:
        log("\nVERDICT : la météo AMÉLIORE les prédictions, de façon fiable. On l'ajoute.")
    elif diff.mean() + 1.96 * se < 0:
        log("\nVERDICT : la météo n'aide pas le modèle (elle ajoute du bruit). On ne l'utilise pas.")
    else:
        log("\nVERDICT : effet de la météo trop faible pour être démontré. On ne l'ajoute pas pour l'instant.")


def main():
    matches = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
               if m["status"] == "FINISHED" and m["home_goals"] is not None]
    weather = pd.DataFrame(sb_get("weather", {"select": "match_id,temp,rain,wind"})).drop_duplicates("match_id")
    log(f"{len(matches)} matchs terminés, {len(weather)} avec météo")
    parts = []
    for code in COMPETITIONS:
        rows = [m for m in matches if m["competition"] == code]
        if len(rows) < 400:
            log(f"{code}: pas assez de matchs ({len(rows)})")
            continue
        df = pd.DataFrame({
            "id": [m["id"] for m in rows],
            "date": pd.to_datetime([m["utc_date"] for m in rows], utc=True).tz_convert(None).normalize(),
            "home": [m["home"] for m in rows], "away": [m["away"] for m in rows],
            "hg": [int(m["home_goals"]) for m in rows], "ag": [int(m["away_goals"]) for m in rows]})
        log(f"{code}: test glissant sur {len(df)} matchs...")
        p = walk_forward(df)
        p["comp"] = code
        parts.append(p)
    if not parts:
        return
    d = pd.concat(parts).merge(weather, on="match_id", how="inner").dropna(subset=["temp", "rain", "wind"])
    analyse(d)


if __name__ == "__main__":
    main()
