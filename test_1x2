"""Test 1X2 (victoire / nul / défaite) : notre modèle contre les bookmakers, puis étiquette 'sûr'. Lecture seule."""
import io

import numpy as np
import pandas as pd
import requests

from foot_monster import GoalMachine, summarize
from test_meteo import sb_get, log
from test_cotes import COMPETITIONS, CODES, SEASONS, sim

TRIOS = [("AvgCH", "AvgCD", "AvgCA"), ("B365CH", "B365CD", "B365CA"), ("AvgH", "AvgD", "AvgA"), ("B365H", "B365D", "B365A")]


def walk_forward_1x2(df, w_ml=0.4, start_frac=0.5, step_days=21):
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
                res = 0 if r.hg > r.ag else 1 if r.hg == r.ag else 2   # 0 = domicile, 1 = nul, 2 = extérieur
                out.append({"match_id": r.id, "date": r.date, "home": r.home, "away": r.away, "res": res,
                            "mh": s["p_home"], "md": s["p_draw"], "ma": s["p_away"]})
                m.observe(r)
        cur = nxt
    return pd.DataFrame(out)


def load_odds_1x2(comp):
    frames = []
    for s in SEASONS:
        try:
            r = requests.get(f"https://www.football-data.co.uk/mmz4281/{s}/{CODES[comp]}.csv", timeout=60)
            if r.status_code != 200:
                continue
            df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
        except Exception as e:
            log(f"  {comp} {s}: erreur {str(e)[:80]}")
            continue
        trio = next((t for t in TRIOS if all(c in df.columns for c in t)), None)
        if trio is None or "HomeTeam" not in df.columns:
            log(f"  {comp} {s}: pas de cotes 1X2"); continue
        out = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                            "oh": df["HomeTeam"], "oa": df["AwayTeam"],
                            "kh": pd.to_numeric(df[trio[0]], errors="coerce"),
                            "kd": pd.to_numeric(df[trio[1]], errors="coerce"),
                            "ka": pd.to_numeric(df[trio[2]], errors="coerce")}).dropna()
        frames.append(out)
        log(f"  {comp} {s}: {len(out)} matchs avec cotes 1X2 ({trio[0][:-1]})")
    return pd.concat(frames) if frames else pd.DataFrame()


def attach_1x2(preds, odds):
    rows = []
    for r in preds.itertuples():
        c = odds[(odds.date - r.date).abs() <= pd.Timedelta(days=1)]
        best, score = None, 0.0
        for o in c.itertuples():
            sc = sim(r.home, o.oh) + sim(r.away, o.oa)
            if sc > score:
                best, score = o, sc
        if best is not None and score >= 1.2:
            rows.append({**r._asdict(), "kh": best.kh, "kd": best.kd, "ka": best.ka})
    return pd.DataFrame(rows)


def brier3(P, y):
    Y = np.eye(3)[y]
    return ((P - Y) ** 2).sum(1)


def logloss3(P, y):
    return -np.log(np.clip(P[np.arange(len(y)), y], 1e-9, 1))


def juge(diff):
    m, e = diff.mean(), 1.96 * diff.std() / np.sqrt(len(diff))
    v = "MEILLEUR de façon fiable" if m - e > 0 else "MOINS BON de façon fiable" if m + e < 0 else "écart trop faible pour être démontré"
    return m, e, v


def ic(h):
    p = h.mean()
    return p, 1.96 * np.sqrt(max(p * (1 - p), 1e-9) / len(h))


def analyse(d):
    d = d.sort_values("date").reset_index(drop=True)
    n = len(d)
    log(f"\nMatchs avec prédiction ET cotes 1X2 : {n}")
    if n < 300:
        log("Pas assez de matchs pour conclure (il en faut au moins 300).")
        return
    inv = 1 / d[["kh", "kd", "ka"]].values
    marge = (inv.sum(1) - 1).mean()
    PK = inv / inv.sum(1, keepdims=True)                      # marché, marge retirée
    PM = d[["mh", "md", "ma"]].values
    PM = PM / PM.sum(1, keepdims=True)
    y = d.res.values
    log(f"Marge moyenne des bookmakers : {marge * 100:.1f}%")
    log(f"Résultats réels : domicile {np.mean(y == 0) * 100:.0f}%, nul {np.mean(y == 1) * 100:.0f}%, extérieur {np.mean(y == 2) * 100:.0f}%")

    log("\n== 1) Qui prévoit le mieux le résultat ? (Brier à 3 issues et logloss : plus BAS = mieux)")
    for nom, P in (("Marché (bookmakers)", PK), ("Notre modèle", PM), ("Mélange 90 % marché", .9 * PK + .1 * PM), ("Mélange 50/50", .5 * PK + .5 * PM)):
        log(f"  {nom:22s}: Brier {brier3(P, y).mean():.4f}   logloss {logloss3(P, y).mean():.4f}")
    for nom, P in (("modèle contre marché", PM), ("mélange 90/10 contre marché", .9 * PK + .1 * PM)):
        m, e, v = juge(brier3(PK, y) - brier3(P, y))   # > 0 : P fait mieux que le marché
        log(f"  {nom}: gain {m:+.5f} (±{e:.5f}) -> {v}")
    m, e, v = juge(brier3(PM, y) - brier3(.9 * PK + .1 * PM, y))
    log(f"  mélange 90/10 contre modèle seul : gain {m:+.5f} (±{e:.5f}) -> {v}")

    log("\n== 2) Taux de bonnes réponses quand on suit le résultat jugé le plus probable")
    hm, hk = (PM.argmax(1) == y), (PK.argmax(1) == y)
    hd = (y == 0)
    for nom, h in (("Marché", hk), ("Notre modèle", hm), ("Toujours domicile", hd)):
        p, e = ic(h)
        log(f"  {nom:18s}: {p * 100:.1f}% (±{e * 100:.1f})")
    log(f"  Nuls choisis comme favori : modèle {int((PM.argmax(1) == 1).sum())}, marché {int((PK.argmax(1) == 1).sum())} sur {n}")

    pf = .9 * PK + .1 * PM
    conf = pf.max(1)
    fav = pf.argmax(1)
    hit = (fav == y).astype(float)
    agree = PM.argmax(1) == PK.argmax(1)
    log(f"\n== 3) Les pourcentages du favori sont-ils honnêtes ? (accord modèle/marché sur le favori : {agree.mean() * 100:.0f}% des matchs)")
    for lo, hi in ((0, .45), (.45, .55), (.55, .65), (.65, .75), (.75, 1.01)):
        s = (conf >= lo) & (conf < hi)
        if s.sum() < 30:
            log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% : seulement {int(s.sum())} matchs, trop peu"); continue
        p, e = ic(hit[s])
        log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% (moyenne {conf[s].mean() * 100:.0f}%) : {int(s.sum())} matchs, réalisé {p * 100:.0f}% (±{e * 100:.0f})")

    log("\n== 4) 'Sûr' sur le résultat : modèle et marché d'accord sur le favori ET confiance >= seuil, contre le reste")
    h = n // 2
    for seuil in (0.55, 0.60, 0.65, 0.70):
        sure = agree & (conf >= seuil)
        for nom, sl in (("tous", slice(None)), ("2e moitié seule", slice(h, None))):
            s, r = sure[sl], ~sure[sl]
            if s.sum() < 40:
                log(f"  seuil {int(seuil * 100)}% [{nom}] : seulement {int(s.sum())} matchs 'sûrs', trop peu"); continue
            ps, es = ic(hit[sl][s]); pr, er = ic(hit[sl][r])
            diff, mg = ps - pr, np.sqrt(es ** 2 + er ** 2)
            v = "DEMONTRE" if diff - mg > 0 else "INVERSE" if diff + mg < 0 else "écart trop faible pour être démontré"
            log(f"  seuil {int(seuil * 100)}% [{nom}] : {int(s.sum())} matchs 'sûrs' ({s.mean() * 100:.0f}%) réussite {ps * 100:.0f}% | reste {pr * 100:.0f}% | écart {diff * 100:+.0f} pts (±{mg * 100:.0f}) -> {v}")
    log("\nLecture : une étiquette 'Sûr' sur les victoires n'est ajoutée que si le point 4 est DEMONTRE sur les deux lignes")
    log("(tous + 2e moitié) ET si le point 3 montre que le réalisé suit l'annoncé. Le mélange 90/10 n'est gardé")
    log("que si le point 1 ne le montre pas moins bon que le marché.")


def main():
    matches = [m for m in sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
               if m["status"] == "FINISHED" and m["home_goals"] is not None]
    parts = []
    for code in COMPETITIONS:
        rows = [m for m in matches if m["competition"] == code]
        if len(rows) < 400 or code not in CODES:
            log(f"{code}: ignoré ({len(rows)} matchs)"); continue
        log(f"== {code}")
        odds = load_odds_1x2(code)
        if odds.empty:
            continue
        df = pd.DataFrame({
            "id": [m["id"] for m in rows],
            "date": pd.to_datetime([m["utc_date"] for m in rows], utc=True).tz_convert(None).normalize(),
            "home": [m["home"] for m in rows], "away": [m["away"] for m in rows],
            "hg": [int(m["home_goals"]) for m in rows], "ag": [int(m["away_goals"]) for m in rows]})
        p = walk_forward_1x2(df)
        a = attach_1x2(p, odds)
        log(f"  {len(a)}/{len(p)} matchs associés à des cotes")
        parts.append(a)
    if parts:
        analyse(pd.concat(parts))


if __name__ == "__main__":
    main()
