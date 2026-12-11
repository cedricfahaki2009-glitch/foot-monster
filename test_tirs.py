"""Test : les tirs cadrés (qualité des occasions) et les cartons rouges aident-ils à mieux prédire ? (lecture seule)"""
import io
import os
import time

import numpy as np
import pandas as pd
import requests
from scipy.optimize import minimize

from foot_monster import DixonColes, GoalMachine, summarize, MAXG

COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD,SA,BL1").split(",") if c.strip()]
CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1"}
SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
TEST_FROM = pd.Timestamp("2024-08-01")
STEP = 28
# nom : (part des tirs cadrés dans la force offensive, poids d'un match avec carton rouge)
VARIANTS = {"buts seuls (actuel)": (0.0, 1.0), "tirs cadrés 30 %": (0.3, 1.0), "tirs cadrés 50 %": (0.5, 1.0),
            "cartons rouges -40 %": (0.0, 0.6), "tirs 30 % + cartons": (0.3, 0.6)}


def log(*a):
    print(*a, flush=True)


class DC2(DixonColes):
    """Dixon-Coles qui peut apprendre sur des 'buts attendus' (xh, xa) et pondérer chaque match (wt)."""

    def fit(self, df, ref_date):
        teams = sorted(set(df.home) | set(df.away))
        self.idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        h, a = df.home.map(self.idx).values, df.away.map(self.idx).values
        x, y = df.hg.values, df.ag.values
        xs, ys = df.xh.values, df.xa.values
        days = (ref_date - df.date).dt.days.clip(lower=0).values
        w = np.exp(-self.xi * days) * df.wt.values

        def unpack(p):
            att = p[:n] - p[:n].mean()
            dfn = p[n:2 * n] - p[n:2 * n].mean()
            return att, dfn, p[2 * n], p[2 * n + 1], p[2 * n + 2]

        def nll(p):
            att, dfn, mu, ha, rho = unpack(p)
            lh = np.exp(mu + ha + att[h] + dfn[a])
            la = np.exp(mu + att[a] + dfn[h])
            ll = xs * np.log(lh) - lh + ys * np.log(la) - la
            t = np.ones_like(lh)
            m00, m01, m10, m11 = (x == 0) & (y == 0), (x == 0) & (y == 1), (x == 1) & (y == 0), (x == 1) & (y == 1)
            t[m00] = 1 - lh[m00] * la[m00] * rho
            t[m01] = 1 + lh[m01] * rho
            t[m10] = 1 + la[m10] * rho
            t[m11] = 1 - rho
            ll += np.log(np.maximum(t, 1e-10))
            return -(w * ll).sum() + self.reg * (att @ att + dfn @ dfn)

        p0 = np.zeros(2 * n + 3)
        p0[2 * n] = np.log(max((xs.mean() + ys.mean()) / 2, 0.1))
        bounds = [(None, None)] * (2 * n + 2) + [(-0.3, 0.3)]
        res = minimize(nll, p0, method="L-BFGS-B", bounds=bounds)
        self.att, self.dfn, self.mu, self.ha, self.rho = unpack(res.x)
        return self


class GM2(GoalMachine):
    def __init__(self, w_ml=0.4, half_life_days=730):
        super().__init__(w_ml=w_ml, half_life_days=half_life_days)
        self.dc = DC2(half_life_days=half_life_days)


def load(comp):
    frames = []
    for s in SEASONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{CODES[comp]}.csv", timeout=60)
            if r.status_code != 200:
                continue
            raw = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
            g = lambda c: pd.to_numeric(raw[c], errors="coerce") if c in raw.columns else np.nan
            d = pd.DataFrame({"date": pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce"),
                              "home": raw["HomeTeam"], "away": raw["AwayTeam"], "hg": g("FTHG"), "ag": g("FTAG"),
                              "hst": g("HST"), "ast": g("AST"), "red": g("HR").fillna(0) + g("AR").fillna(0)})
            d = d.dropna(subset=["date", "home", "away", "hg", "ag"])
            d[["hg", "ag"]] = d[["hg", "ag"]].astype(int)
            frames.append(d)
        except Exception as e:
            log(f"  {comp} {s}: erreur {str(e)[:80]}")
    return pd.concat(frames).sort_values("date").reset_index(drop=True) if frames else pd.DataFrame()


def prepare(tr, alpha, wred):
    """Ajoute les colonnes d'apprentissage : buts 'mélangés' avec les tirs cadrés, et poids des matchs."""
    tr = tr.copy()
    ok = tr.hst.notna() & tr.ast.notna()
    c = (tr.hg[ok].sum() + tr.ag[ok].sum()) / max(tr.hst[ok].sum() + tr.ast[ok].sum(), 1)  # buts par tir cadré
    tr["xh"] = np.where(ok, (1 - alpha) * tr.hg + alpha * c * tr.hst.fillna(0), tr.hg)
    tr["xa"] = np.where(ok, (1 - alpha) * tr.ag + alpha * c * tr.ast.fillna(0), tr.ag)
    tr["wt"] = np.where(tr.red > 0, wred, 1.0)
    return tr


def run(df, w_ml=0.4):
    cur, end = TEST_FROM, df.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=STEP)
        test = df[(df.date >= cur) & (df.date < nxt)]
        if len(test):
            train = df[df.date < cur]
            machines = {name: GM2(w_ml=w_ml).fit(prepare(train, a, wr)) for name, (a, wr) in VARIANTS.items()}
            for r in test.itertuples():
                row = {}
                for name, m in machines.items():
                    V = m.variants(r.home, r.away, r.date)
                    M = V["ensemble"]
                    s = summarize(M)
                    k = (min(r.hg, MAXG), min(r.ag, MAXG))
                    row[name + "|ll"] = -np.log(max(M[k], 1e-12))
                    row[name + "|lldc"] = -np.log(max(V["dixon_coles"][k], 1e-12))
                    row[name + "|br"] = (s["over2.5"] - float(r.hg + r.ag >= 3)) ** 2
                    row[name + "|ae"] = abs(s["exp_total"] - (r.hg + r.ag))
                    m.observe(r)
                out.append(row)
        cur = nxt
    return pd.DataFrame(out)


def report(d):
    n = len(d)
    names = list(VARIANTS)
    base = names[0]
    log(f"\nMatchs testés : {n} (jamais vus avant d'être prédits). Plus BAS = mieux.\n")
    for k, nom in (("ll", "Erreur score exact (modèle complet)"), ("lldc", "Erreur score exact (Dixon-Coles seul)"),
                   ("br", "Erreur +/-2,5 buts"), ("ae", "Erreur sur le total")):
        log(f"== {nom}")
        for v in names:
            line = f"  {v:24s} {d[v + '|' + k].mean():.4f}"
            if v != base:
                diff = (d[base + "|" + k] - d[v + "|" + k]).values
                line += f"   gain {diff.mean():+.5f} (±{1.96 * diff.std() / np.sqrt(n):.5f})"
            log(line)
    log("")
    for v in names[1:]:
        diff = (d[base + "|ll"] - d[v + "|ll"]).values
        g, m = diff.mean(), 1.96 * diff.std() / np.sqrt(n)
        if g - m > 0:
            log(f"VERDICT {v} : MEILLEUR que le modèle actuel, de façon fiable.")
        elif g + m < 0:
            log(f"VERDICT {v} : MOINS BON que le modèle actuel.")
        else:
            log(f"VERDICT {v} : différence trop faible pour être démontrée.")


def main():
    parts = []
    for code in COMPETITIONS:
        t0 = time.time()
        log(f"== {code}")
        df = load(code)
        if df.empty or len(df) < 1000:
            log(f"  {code}: pas assez de données")
            continue
        cov = df.hst.notna().mean()
        log(f"  {len(df)} matchs, tirs cadrés connus pour {cov * 100:.0f} %, matchs avec carton rouge : {(df.red > 0).mean() * 100:.0f} %")
        parts.append(run(df))
        log(f"  {code} terminé en {int(time.time() - t0)} s")
    parts = [p for p in parts if len(p)]
    if parts:
        report(pd.concat(parts))
    else:
        log("Aucun match à tester.")


if __name__ == "__main__":
    main()
