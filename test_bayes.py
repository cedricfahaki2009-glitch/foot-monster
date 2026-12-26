"""Test 'inférence bayésienne' : la force de la pénalité (a priori) et la mémoire du modèle Dixon-Coles
sont-elles bien réglées ? On refait les prédictions walk-forward avec plusieurs réglages et on compare
au réglage actuel (reg=1, demi-vie 730 jours) avec des écarts appariés + marge d'erreur. Lecture seule."""
import io
import os

import numpy as np
import pandas as pd
import requests

from foot_monster import GoalMachine, DixonColes, score_matrix, summarize
from test_meteo import log
from test_1x2 import TRIOS, brier3, juge
from test_cotes import PAIRS

CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1", "PPL": "P1", "ELC": "E1"}
ONLY = [c.strip() for c in os.environ.get("ONLY", "").split(",") if c.strip()]
SAISONS = os.environ.get("SAISONS", "1516,1617,1718,1819,1920,2021,2122,2223,2324,2425,2526").split(",")
W_ML, W_MARCHE = 0.4, 0.9
# (nom, pénalité reg, demi-vie en jours) ; le premier est le réglage actuel du robot
CONFIGS = [("actuel (reg 1, 730 j)", 1.0, 730), ("reg 0,3", 0.3, 730), ("reg 3", 3.0, 730), ("reg 10", 10.0, 730),
           ("demi-vie 365 j", 1.0, 365), ("demi-vie 1460 j", 1.0, 1460)]


class _SansAjustement:
    def fit(self, *a, **k):
        return self


def charger(comp, code):
    frames = []
    for s in SAISONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv", timeout=60)
            if r.status_code != 200:
                log(f"  {comp} {s}: indisponible ({r.status_code})"); continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
        except Exception as e:
            log(f"  {comp} {s}: erreur {str(e)[:80]}"); continue
        trio = next((t for t in TRIOS if all(c in df.columns for c in t)), None)
        pair = next((p for p in PAIRS if all(c in df.columns for c in p)), None)
        if trio is None or "HomeTeam" not in df.columns:
            log(f"  {comp} {s}: pas de cotes 1X2"); continue
        num = lambda c: pd.to_numeric(df[c], errors="coerce")
        d = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                          "home": df["HomeTeam"], "away": df["AwayTeam"], "hg": num("FTHG"), "ag": num("FTAG"),
                          "kh": num(trio[0]), "kd": num(trio[1]), "ka": num(trio[2])})
        d["over"], d["under"] = (num(pair[0]), num(pair[1])) if pair else (np.nan, np.nan)
        d = d.dropna(subset=["date", "home", "away", "hg", "ag", "kh", "kd", "ka"])
        log(f"  {comp} {s}: {len(d)} matchs")
        frames.append(d)
    return pd.concat(frames) if frames else pd.DataFrame()


def walk_forward_configs(df, start_frac=0.5, step_days=21):
    df = df.sort_values("date").reset_index(drop=True)
    cur, end = df.date.iloc[int(len(df) * start_frac)], df.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=step_days)
        train, test = df[df.date < cur], df[(df.date >= cur) & (df.date < nxt)]
        if len(test):
            m = GoalMachine(w_ml=W_ML)
            m.dc = _SansAjustement()           # l'ajustement Dixon-Coles est fait plus bas, une fois par réglage
            m.fit(train)
            ref = train.date.max() + pd.Timedelta(days=1)
            dcs = [(nom, DixonColes(half_life_days=hl, reg=reg).fit(train, ref)) for nom, reg, hl in CONFIGS]
            for r in test.itertuples():
                if m.ml_ok:
                    x = m.state.snapshot(r.home, r.away, r.date).reshape(1, -1)
                    lh_ml = float(np.clip(m.mh.predict(x)[0], 0.2, 5))
                    la_ml = float(np.clip(m.ma.predict(x)[0], 0.2, 5))
                res = 0 if r.hg > r.ag else 1 if r.hg == r.ag else 2
                for nom, dc in dcs:
                    lh, la = dc.lambdas(r.home, r.away)
                    if m.ml_ok:
                        lh, la = (1 - W_ML) * lh + W_ML * lh_ml, (1 - W_ML) * la + W_ML * la_ml
                    s = summarize(score_matrix(lh, la, dc.rho))
                    out.append({"match_id": r.id, "cfg": nom, "res": res, "tot": int(r.hg + r.ag),
                                "mh": s["p_home"], "md": s["p_draw"], "ma": s["p_away"], "mo": s["over2.5"]})
                m.observe(r)
        cur = nxt
    return pd.DataFrame(out)


def analyse(P):
    """P : une ligne par (match, réglage), avec les cotes du match."""
    base = CONFIGS[0][0]
    ids = P[P.cfg == base].sort_values("date").match_id.tolist()
    n = len(ids)
    log(f"\nMatchs testés : {n}")
    moitie = n // 2
    pos = {i: k for k, i in enumerate(ids)}
    mesures = {}
    for nom, _, _ in CONFIGS:
        d = P[P.cfg == nom].copy()
        d["pos"] = d.match_id.map(pos)
        d = d.sort_values("pos").reset_index(drop=True)
        y = d.res.values
        PK = 1 / d[["kh", "kd", "ka"]].values
        PK /= PK.sum(1, keepdims=True)
        PM = d[["mh", "md", "ma"]].values
        PM = PM / PM.sum(1, keepdims=True)
        pf = W_MARCHE * PK + (1 - W_MARCHE) * PM
        o = (d.tot.values >= 3).astype(float)
        ok = d.over.notna().values & d.under.notna().values
        po_k = np.where(ok, (1 / d.over.values) / (1 / d.over.values + 1 / d.under.values), np.nan)
        po_f = W_MARCHE * po_k + (1 - W_MARCHE) * d.mo.values
        mesures[nom] = {"1X2 modèle seul": brier3(PM, y), "1X2 mélange 90/10 (celui du site)": brier3(pf, y),
                        "+/-2,5 modèle seul": (d.mo.values - o) ** 2, "+/-2,5 mélange 90/10": (po_f - o) ** 2}
    for mesure in mesures[base]:
        log(f"\n===== {mesure} (Brier, plus bas = mieux) =====")
        b = mesures[base][mesure]
        log(f"  {base:24s}: {np.nanmean(b):.5f}")
        for nom, _, _ in CONFIGS[1:]:
            c = mesures[nom][mesure]
            for etiq, sl in (("tous", slice(None)), ("2e moitié", slice(moitie, None))):
                diff = (b[sl] - c[sl])               # > 0 : le réglage testé fait mieux que l'actuel
                diff = diff[~np.isnan(diff)]
                m_, e_, v = juge(diff)
                log(f"  {nom:24s} [{etiq:9s}]: {np.nanmean(c[sl]):.5f} | gain {m_:+.5f} (±{e_:.5f}) -> {v}")
    log("\nRègle : on ne change le réglage du robot que si un réglage est 'MEILLEUR de façon fiable' sur 'tous' ET sur '2e moitié'")
    log("pour le mélange 90/10 (c'est ce que le site utilise). Sinon, on garde le réglage actuel.")


def main():
    parts = []
    for comp, code in CODES.items():
        if ONLY and comp not in ONLY:
            continue
        log(f"== {comp}")
        raw = charger(comp, code)
        if raw.empty:
            continue
        raw = raw.sort_values("date").reset_index(drop=True)
        raw["id"] = [f"{comp}{i}" for i in range(len(raw))]
        df = raw[["id", "date", "home", "away", "hg", "ag"]].copy()
        df["hg"], df["ag"] = df.hg.astype(int), df.ag.astype(int)
        p = walk_forward_configs(df)
        m = p.merge(raw[["id", "date", "kh", "kd", "ka", "over", "under"]], left_on="match_id", right_on="id")
        log(f"  {m.match_id.nunique()} matchs testés pour {comp}")
        parts.append(m)
    if parts:
        analyse(pd.concat(parts, ignore_index=True))


if __name__ == "__main__":
    main()
