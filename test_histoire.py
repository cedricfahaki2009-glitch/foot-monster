"""Test : apprendre sur 10 saisons au lieu de 3 améliore-t-il les prédictions ? (lecture seule)"""
import io
import os
import time

import numpy as np
import pandas as pd
import requests

from foot_monster import GoalMachine, summarize, MAXG

COMPETITIONS = [c.strip() for c in os.environ.get("COMPETITIONS", "PL,FL1,PD,SA,BL1").split(",") if c.strip()]
CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1"}
SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
TEST_FROM = pd.Timestamp("2024-08-01")
STEP = 28
RECENT_DAYS = 1000  # environ 3 saisons : ce que le robot utilise aujourd'hui
VARIANTS = {"3 saisons (actuel)": (RECENT_DAYS, 365), "10 saisons, mémoire 1 an": (None, 365),
            "10 saisons, mémoire 2 ans": (None, 730)}


def log(*a):
    print(*a, flush=True)


def load_results(comp):
    frames = []
    for s in SEASONS:
        url = f"https://www.football-data.co.uk/mmz4281/{s}/{CODES[comp]}.csv"
        try:
            r = requests.get(url, timeout=60)
            if r.status_code != 200:
                log(f"  {comp} {s}: indisponible ({r.status_code})")
                continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
            out = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                                "home": df["HomeTeam"], "away": df["AwayTeam"],
                                "hg": pd.to_numeric(df["FTHG"], errors="coerce"),
                                "ag": pd.to_numeric(df["FTAG"], errors="coerce")}).dropna()
            out[["hg", "ag"]] = out[["hg", "ag"]].astype(int)
            frames.append(out)
        except Exception as e:
            log(f"  {comp} {s}: erreur {str(e)[:80]}")
    d = pd.concat(frames).sort_values("date").reset_index(drop=True) if frames else pd.DataFrame()
    return d


def run(df, w_ml=0.4):
    cur, end = TEST_FROM, df.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=STEP)
        test = df[(df.date >= cur) & (df.date < nxt)]
        if len(test):
            machines = {}
            for name, (days, hl) in VARIANTS.items():
                tr = df[df.date < cur]
                if days:
                    tr = tr[tr.date >= cur - pd.Timedelta(days=days)]
                machines[name] = GoalMachine(w_ml=w_ml, half_life_days=hl).fit(tr)
            for r in test.itertuples():
                row = {}
                for name, m in machines.items():
                    M = m.variants(r.home, r.away, r.date)["ensemble"]
                    s = summarize(M)
                    row[name + "|ll"] = -np.log(max(M[min(r.hg, MAXG), min(r.ag, MAXG)], 1e-12))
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
    for k, nom in (("ll", "Erreur score exact"), ("br", "Erreur +/-2,5 buts"), ("ae", "Erreur sur le total")):
        log(f"== {nom}")
        for v in names:
            line = f"  {v:28s} {d[v + '|' + k].mean():.4f}"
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
        df = load_results(code)
        if df.empty or len(df) < 1000:
            log(f"  {code}: pas assez de données")
            continue
        log(f"  {len(df)} matchs de {df.date.min().date()} à {df.date.max().date()}")
        parts.append(run(df))
        log(f"  {code} terminé en {int(time.time() - t0)} s")
    parts = [p for p in parts if len(p)]
    if parts:
        report(pd.concat(parts))
    else:
        log("Aucun match à tester.")


if __name__ == "__main__":
    main()
