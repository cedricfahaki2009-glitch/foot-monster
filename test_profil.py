"""Profil du robot : points forts, points faibles, biais, par segment. Lecture seule."""
import numpy as np
import pandas as pd

from foot_monster import GoalMachine, summarize
from test_meteo import sb_get, log
from test_cotes import COMPETITIONS, CODES, load_odds, attach
from test_1x2 import load_odds_1x2, attach_1x2


def walk_full(df, w_ml=0.4, start_frac=0.5, step_days=21):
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
                out.append({"match_id": r.id, "date": r.date, "home": r.home, "away": r.away, "hg": r.hg, "ag": r.ag,
                            "tot": r.hg + r.ag, "res": 0 if r.hg > r.ag else 1 if r.hg == r.ag else 2,
                            "p25": s["over2.5"], "mu": s["exp_total"], "btts": s["btts"],
                            "mh": s["p_home"], "md": s["p_draw"], "ma": s["p_away"]})
                m.observe(r)
        cur = nxt
    return pd.DataFrame(out)


def ic(h):
    p = h.mean()
    return p, 1.96 * np.sqrt(max(p * (1 - p), 1e-9) / len(h))


def juge(d):
    m, e = d.mean(), 1.96 * d.std() / np.sqrt(len(d))
    return m, e, ("MEILLEUR" if m - e > 0 else "MOINS BON" if m + e < 0 else "égal (non démontré)")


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
        a = attach(p, load_odds(code))                 # cotes +/- 2,5
        b = attach_1x2(p, load_odds_1x2(code))         # cotes 1X2
        p["comp"] = code
        p = p.merge(a[["match_id", "over", "under"]], on="match_id", how="left")
        p = p.merge(b[["match_id", "kh", "kd", "ka"]], on="match_id", how="left")
        parts.append(p)
    if not parts:
        log("Pas de données."); return
    d = pd.concat(parts).sort_values("date").reset_index(drop=True)
    d["y"] = (d.tot >= 3).astype(float)
    d["pk"] = (1 / d.over) / (1 / d.over + 1 / d.under)
    log(f"\nMatchs analysés : {len(d)} (avec cotes +/-2,5 : {int(d.pk.notna().sum())}, avec cotes 1X2 : {int(d.kh.notna().sum())})")

    log("\n== A) Par championnat : buts et +2,5 (biais = prévu moins réel ; 0 = juste)")
    for c, g in d.groupby("comp"):
        gm = g[g.pk.notna()]
        txt = f"  {c}: {len(g)} matchs | buts prévus {g.mu.mean():.2f} réels {g.tot.mean():.2f} (biais {g.mu.mean() - g.tot.mean():+.2f})"
        txt += f" | +2,5 prévu {g.p25.mean() * 100:.0f}% réel {g.y.mean() * 100:.0f}%"
        if len(gm) >= 100:
            m_, e_, v = juge((gm.pk - gm.y) ** 2 - (gm.p25 - gm.y) ** 2)   # > 0 : le modèle fait mieux que le marché
            txt += f" | modèle contre marché : {m_:+.4f} (±{e_:.4f}) {v}"
        log(txt)

    log("\n== B) Selon le nombre de buts attendu : le modèle voit-il juste ?")
    for lo, hi in ((0, 2.3), (2.3, 2.7), (2.7, 3.1), (3.1, 9)):
        g = d[(d.mu >= lo) & (d.mu < hi)]
        if len(g) < 40:
            log(f"  buts attendus {lo}-{hi}: {len(g)} matchs, trop peu"); continue
        p_, e_ = ic(g.y)
        log(f"  attendu {g.mu.mean():.2f} buts : {len(g)} matchs | réels {g.tot.mean():.2f} | +2,5 prévu {g.p25.mean() * 100:.0f}% réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f})")

    log("\n== C) Côté prédit : quand le modèle dit +2,5 (>=55%) ou -2,5 (<=45%)")
    for nom, s in (("dit +2,5 (>=55%)", d.p25 >= .55), ("dit -2,5 (<=45%)", d.p25 <= .45), ("hésite (45-55%)", (d.p25 > .45) & (d.p25 < .55))):
        g = d[s]
        if len(g) < 40:
            continue
        hit = ((g.p25 >= .5) == (g.y == 1)).mean() if nom[0] != "h" else np.nan
        p_, e_ = ic(g.y)
        log(f"  {nom} : {len(g)} matchs | +2,5 réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f}) | bonne réponse du côté choisi {hit * 100:.0f}%" if nom[0] != "h"
            else f"  {nom} : {len(g)} matchs | +2,5 réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f})")

    log("\n== D) Quand le modèle n'est PAS d'accord avec le marché sur +/- 2,5 buts : qui a raison ?")
    g = d[d.pk.notna()]
    for nom, s in (("modèle plus haut que le marché (>= +5 pts)", g.p25 - g.pk >= .05), ("modèle plus bas (<= -5 pts)", g.p25 - g.pk <= -.05), ("d'accord (écart < 5 pts)", (g.p25 - g.pk).abs() < .05)):
        x = g[s]
        if len(x) < 40:
            log(f"  {nom} : {len(x)} matchs, trop peu"); continue
        p_, e_ = ic(x.y)
        log(f"  {nom} : {len(x)} matchs | marché annonçait {x.pk.mean() * 100:.0f}%, modèle {x.p25.mean() * 100:.0f}%, réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f})")

    log("\n== E) Résultat 1X2 : par type de favori (mélange 90 % marché / 10 % modèle)")
    g = d[d.kh.notna()].copy()
    inv = 1 / g[["kh", "kd", "ka"]].values
    PK = inv / inv.sum(1, keepdims=True)
    PM = g[["mh", "md", "ma"]].values
    PF = .9 * PK + .1 * PM
    g["fav"], g["conf"] = PF.argmax(1), PF.max(1)
    g["hit"] = (g.fav == g.res).astype(float)
    for nom, s in (("favori à domicile", g.fav == 0), ("favori à l'extérieur", g.fav == 2)):
        x = g[s]
        if len(x) < 20:
            log(f"  {nom} : {len(x)} matchs, trop peu"); continue
        p_, e_ = ic(x.hit)
        log(f"  {nom} : {len(x)} matchs | annoncé en moyenne {x.conf.mean() * 100:.0f}% | réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f})")
    log(f"  nuls : réels {np.mean(g.res == 1) * 100:.0f}% | annoncés en moyenne {PF[:, 1].mean() * 100:.0f}%")
    for comp, x in g.groupby("comp"):
        if len(x) >= 80:
            p_, e_ = ic(x.hit)
            log(f"  {comp}: favori trouvé {p_ * 100:.0f}% (±{e_ * 100:.0f}) sur {len(x)} matchs")

    log("\n== F) Les 2 marquent : les pourcentages sont-ils honnêtes ? (pas de cotes comparées)")
    d["yb"] = ((d.hg > 0) & (d.ag > 0)).astype(float)
    for lo, hi in ((0, .45), (.45, .55), (.55, .65), (.65, 1.01)):
        x = d[(d.btts >= lo) & (d.btts < hi)]
        if len(x) < 40:
            log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% : {len(x)} matchs, trop peu"); continue
        p_, e_ = ic(x.yb)
        log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% (moyenne {x.btts.mean() * 100:.0f}%) : {len(x)} matchs, réalisé {p_ * 100:.0f}% (±{e_ * 100:.0f})")

    log("\n== G) Stabilité dans le temps : le modèle est-il aussi bon sur la période récente ?")
    h = len(d) // 2
    for nom, x in (("1re moitié", d.iloc[:h]), ("2e moitié", d.iloc[h:])):
        p_, e_ = ic(((x.p25 >= .5) == (x.y == 1)).astype(float))
        log(f"  {nom} ({x.date.min().date()} -> {x.date.max().date()}) : +/-2,5 juste {p_ * 100:.0f}% (±{e_ * 100:.0f}), buts prévus {x.mu.mean():.2f} réels {x.tot.mean():.2f}")
    log("\nLecture : un biais proche de 0 est bon. Un écart 'annoncé / réalisé' de plus de 5 points signale une zone où il faut se méfier.")


if __name__ == "__main__":
    main()
