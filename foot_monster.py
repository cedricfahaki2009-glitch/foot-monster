"""Moteur de prédiction du nombre de buts (Dixon-Coles + Elo + ML + ensemble + backtest)."""
import warnings
from collections import defaultdict, deque

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln
from sklearn.ensemble import HistGradientBoostingRegressor

warnings.filterwarnings("ignore")
MAXG = 10  # buts max par équipe dans la matrice des scores


# --------------------------------------------------------------------------- #
# Matrice des scores et marchés
# --------------------------------------------------------------------------- #
def score_matrix(lh, la, rho=0.0, maxg=MAXG):
    g = np.arange(maxg + 1)
    ph = np.exp(g * np.log(lh) - lh - gammaln(g + 1))
    pa = np.exp(g * np.log(la) - la - gammaln(g + 1))
    M = np.outer(ph, pa)
    M[0, 0] *= max(1 - lh * la * rho, 1e-10)
    M[0, 1] *= max(1 + lh * rho, 1e-10)
    M[1, 0] *= max(1 + la * rho, 1e-10)
    M[1, 1] *= max(1 - rho, 1e-10)
    return M / M.sum()


def summarize(M):
    n = M.shape[0]
    tot = np.zeros(2 * n - 1)
    for i in range(n):
        tot[i:i + n] += M[i]
    out = {
        "exp_home": float((M.sum(1) * np.arange(n)).sum()),
        "exp_away": float((M.sum(0) * np.arange(n)).sum()),
        "exp_total": float((tot * np.arange(len(tot))).sum()),
        "p_total": tot,
        "btts": float(1 - M[0].sum() - M[:, 0].sum() + M[0, 0]),
        "p_home": float(np.tril(M, -1).sum()),
        "p_draw": float(np.trace(M)),
        "p_away": float(np.triu(M, 1).sum()),
    }
    for line in (0.5, 1.5, 2.5, 3.5, 4.5):
        out[f"over{line}"] = float(tot[int(line + 0.5):].sum())
    i, j = np.unravel_index(np.argmax(M), M.shape)
    out["top_score"] = (int(i), int(j), float(M[i, j]))
    return out


# --------------------------------------------------------------------------- #
# Couche 1 : Dixon-Coles
# --------------------------------------------------------------------------- #
class DixonColes:
    def __init__(self, half_life_days=365, reg=1.0):
        self.xi = np.log(2) / half_life_days
        self.reg = reg

    def fit(self, df, ref_date):
        teams = sorted(set(df.home) | set(df.away))
        self.idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        h = df.home.map(self.idx).values
        a = df.away.map(self.idx).values
        x, y = df.hg.values, df.ag.values
        days = (ref_date - df.date).dt.days.clip(lower=0).values
        w = np.exp(-self.xi * days)

        def unpack(p):
            att = p[:n] - p[:n].mean()
            dfn = p[n:2 * n] - p[n:2 * n].mean()
            return att, dfn, p[2 * n], p[2 * n + 1], p[2 * n + 2]

        def nll(p):
            att, dfn, mu, ha, rho = unpack(p)
            lh = np.exp(mu + ha + att[h] + dfn[a])
            la = np.exp(mu + att[a] + dfn[h])
            ll = x * np.log(lh) - lh + y * np.log(la) - la
            t = np.ones_like(lh)
            m00, m01, m10, m11 = (x == 0) & (y == 0), (x == 0) & (y == 1), (x == 1) & (y == 0), (x == 1) & (y == 1)
            t[m00] = 1 - lh[m00] * la[m00] * rho
            t[m01] = 1 + lh[m01] * rho
            t[m10] = 1 + la[m10] * rho
            t[m11] = 1 - rho
            ll += np.log(np.maximum(t, 1e-10))
            return -(w * ll).sum() + self.reg * (att @ att + dfn @ dfn)

        p0 = np.zeros(2 * n + 3)
        p0[2 * n] = np.log(max((x.mean() + y.mean()) / 2, 0.1))
        bounds = [(None, None)] * (2 * n + 2) + [(-0.3, 0.3)]
        res = minimize(nll, p0, method="L-BFGS-B", bounds=bounds)
        self.att, self.dfn, self.mu, self.ha, self.rho = unpack(res.x)
        return self

    def lambdas(self, home, away):
        ih, ia = self.idx.get(home), self.idx.get(away)
        ah = self.att[ih] if ih is not None else 0.0
        dh = self.dfn[ih] if ih is not None else 0.0
        aa = self.att[ia] if ia is not None else 0.0
        da = self.dfn[ia] if ia is not None else 0.0
        return float(np.exp(self.mu + self.ha + ah + da)), float(np.exp(self.mu + aa + dh))


# --------------------------------------------------------------------------- #
# Couche 2 : Elo + features de forme
# --------------------------------------------------------------------------- #
class FeatureState:
    NAMES = ["elo_h", "elo_a", "elo_diff", "h_gf5", "h_ga5", "a_gf5", "a_ga5",
             "h_gf10", "h_ga10", "a_gf10", "a_ga10", "league_avg", "rest_h", "rest_a", "n_h", "n_a"]

    def __init__(self, k=20.0, home_adv=60.0):
        self.k, self.home_adv = k, home_adv
        self.elo = defaultdict(lambda: 1500.0)
        self.hist = defaultdict(lambda: deque(maxlen=10))  # (buts pour, buts contre)
        self.last = {}
        self.league = deque(maxlen=400)

    def _form(self, team, n, prior):
        h = list(self.hist[team])[-n:]
        kk = 3.0  # rétrécissement vers la moyenne de ligue
        gf = (sum(g for g, _ in h) + prior * kk) / (len(h) + kk)
        ga = (sum(c for _, c in h) + prior * kk) / (len(h) + kk)
        return gf, ga

    def snapshot(self, home, away, date):
        prior = float(np.mean(self.league)) / 2 if self.league else 1.35
        h5, a5 = self._form(home, 5, prior), self._form(away, 5, prior)
        h10, a10 = self._form(home, 10, prior), self._form(away, 10, prior)
        rest = lambda t: min((date - self.last[t]).days, 14) if t in self.last else 7
        eh, ea = self.elo[home], self.elo[away]
        return np.array([eh, ea, eh - ea, h5[0], h5[1], a5[0], a5[1], h10[0], h10[1], a10[0], a10[1],
                         prior * 2, rest(home), rest(away), len(self.hist[home]), len(self.hist[away])])

    def update(self, home, away, hg, ag, date):
        dr = self.elo[home] - self.elo[away] + self.home_adv
        e = 1 / (1 + 10 ** (-dr / 400))
        s = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        gd = abs(hg - ag)
        mult = 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8
        delta = self.k * mult * (s - e)
        self.elo[home] += delta
        self.elo[away] -= delta
        self.hist[home].append((hg, ag))
        self.hist[away].append((ag, hg))
        self.last[home] = self.last[away] = date
        self.league.append(hg + ag)


# --------------------------------------------------------------------------- #
# Machine complète
# --------------------------------------------------------------------------- #
class GoalMachine:
    def __init__(self, w_ml=0.4, half_life_days=365):
        self.w_ml = w_ml
        self.dc = DixonColes(half_life_days=half_life_days)

    def fit(self, df):
        df = df.sort_values("date").reset_index(drop=True)
        self.dc.fit(df, df.date.max() + pd.Timedelta(days=1))
        self.state = FeatureState()
        X = []
        for r in df.itertuples():  # features "avant match" -> aucune fuite du futur
            X.append(self.state.snapshot(r.home, r.away, r.date))
            self.state.update(r.home, r.away, r.hg, r.ag, r.date)
        X = np.array(X)
        self.ml_ok = len(df) >= 300
        if self.ml_ok:
            kw = dict(loss="poisson", max_iter=150, learning_rate=0.04, max_depth=3,
                      min_samples_leaf=30, l2_regularization=2.0, random_state=0)
            self.mh = HistGradientBoostingRegressor(**kw).fit(X[40:], df.hg.values[40:])
            self.ma = HistGradientBoostingRegressor(**kw).fit(X[40:], df.ag.values[40:])
        self.league_home = df.hg.mean()
        self.league_away = df.ag.mean()
        return self

    def observe(self, r):
        """Met à jour Elo / forme avec un match terminé (sans refit)."""
        self.state.update(r.home, r.away, r.hg, r.ag, r.date)

    def variants(self, home, away, date):
        """Retourne les matrices de scores de chaque variante (pour comparer dans le backtest)."""
        lh_dc, la_dc = self.dc.lambdas(home, away)
        out = {"baseline": score_matrix(self.league_home, self.league_away, 0.0),
               "dixon_coles": score_matrix(lh_dc, la_dc, self.dc.rho)}
        if self.ml_ok:
            x = self.state.snapshot(home, away, date).reshape(1, -1)
            lh_ml = float(np.clip(self.mh.predict(x)[0], 0.2, 5))
            la_ml = float(np.clip(self.ma.predict(x)[0], 0.2, 5))
            out["ml"] = score_matrix(lh_ml, la_ml, self.dc.rho)
            w = self.w_ml
            out["ensemble"] = score_matrix((1 - w) * lh_dc + w * lh_ml, (1 - w) * la_dc + w * la_ml, self.dc.rho)
        else:
            out["ensemble"] = out["dixon_coles"]
        return out

    def predict(self, home, away, date=None):
        date = date or pd.Timestamp.today().normalize()
        return summarize(self.variants(home, away, date)["ensemble"])


# --------------------------------------------------------------------------- #
# Backtest walk-forward
# --------------------------------------------------------------------------- #
def backtest(df, start_frac=0.5, step_days=14, w_ml=0.4, verbose=True):
    df = df.sort_values("date").reset_index(drop=True)
    cur = df.date.iloc[int(len(df) * start_frac)]
    end = df.date.max()
    rec = defaultdict(list)
    actual = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=step_days)
        train, test = df[df.date < cur], df[(df.date >= cur) & (df.date < nxt)]
        if "core" in df.columns:  # on apprend avec tout, mais on n'évalue que les matchs du championnat
            test = test[test["core"]]
        if len(test):
            m = GoalMachine(w_ml=w_ml).fit(train)
            for r in test.itertuples():
                for name, M in m.variants(r.home, r.away, r.date).items():
                    rec[name].append((summarize(M), M[min(r.hg, MAXG), min(r.ag, MAXG)]))
                actual.append((r.hg, r.ag))
                m.observe(r)
        cur = nxt
    act = np.array(actual)
    tot = act.sum(1)
    o25 = (tot >= 3).astype(float)
    btts = ((act[:, 0] > 0) & (act[:, 1] > 0)).astype(float)

    rows, calib = [], None
    for name, lst in rec.items():
        S = [s for s, _ in lst]
        p_sc = np.array([p for _, p in lst])
        et = np.array([s["exp_total"] for s in S])
        p25 = np.clip([s["over2.5"] for s in S], 1e-6, 1 - 1e-6)
        pb = np.array([s["btts"] for s in S])
        rows.append({
            "modèle": name,
            "logloss_score": -np.log(np.maximum(p_sc, 1e-12)).mean(),
            "MAE_total": np.abs(et - tot).mean(),
            "RMSE_total": np.sqrt(((et - tot) ** 2).mean()),
            "Brier_O2.5": ((p25 - o25) ** 2).mean(),
            "Brier_BTTS": ((pb - btts) ** 2).mean(),
            "hit_O/U2.5": ((p25 > 0.5) == (o25 == 1)).mean(),
        })
        if name == "ensemble":
            calib = (p25, o25)
    res = pd.DataFrame(rows).set_index("modèle").round(4)
    if verbose:
        print(f"\nBACKTEST walk-forward sur {len(act)} matchs (jamais vus pendant l'entraînement)")
        print("Plus bas = mieux (sauf hit_O/U2.5). 'baseline' = simple moyenne de ligue.\n")
        print(res.to_string())
        if calib:
            p, o = calib
            print("\nCALIBRATION Over 2.5 (ensemble) : prédit vs réel")
            bins = np.linspace(0, 1, 11)
            for lo, hi in zip(bins[:-1], bins[1:]):
                mk = (p >= lo) & (p < hi + (1e-9 if hi == 1 else 0))
                if mk.sum() >= 10:
                    print(f"  {lo:.1f}-{hi:.1f} : prédit {p[mk].mean():.2f} | réel {o[mk].mean():.2f} | n={mk.sum()}")
    return res
