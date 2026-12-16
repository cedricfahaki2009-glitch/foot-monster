"""Test : les matchs étiquetés 'sûr' sont-ils vraiment plus fiables, et les pourcentages affichés sont-ils honnêtes ? (lecture seule)"""
import numpy as np
import pandas as pd

from test_meteo import sb_get, walk_forward, log
from test_cotes import COMPETITIONS, CODES, load_odds, attach

W_MARCHE = 0.9   # le même poids que sur la page


def ic(hits):
    n = len(hits)
    p = hits.mean()
    return p, 1.96 * np.sqrt(max(p * (1 - p), 1e-9) / n)


def analyse(d):
    d = d.sort_values("date").reset_index(drop=True)
    n = len(d)
    log(f"\nMatchs avec prédiction ET cotes : {n}")
    if n < 300:
        log("Pas assez de matchs pour conclure (il en faut au moins 300).")
        return
    inv_o, inv_u = 1 / d.over.values, 1 / d.under.values
    pk = np.clip(inv_o / (inv_o + inv_u), 1e-4, 1 - 1e-4)
    pm = np.clip(d.p25.values, 1e-4, 1 - 1e-4)
    pf = W_MARCHE * pk + (1 - W_MARCHE) * pm            # probabilité finale affichée : +2,5 buts
    y = (d.tot.values >= 3).astype(float)
    side = np.where(pf >= 0.5, 1.0, 0.0)                # le côté que la page met en avant
    conf = np.where(pf >= 0.5, pf, 1 - pf)               # confiance dans ce côté
    hit = (side == y).astype(float)
    agree = ((pk >= .5) == (pm >= .5))
    log(f"Le modèle et les bookmakers sont d'accord sur le côté (+ ou - 2,5) : {agree.mean() * 100:.0f}% des matchs")

    log("\n== 1) Les pourcentages affichés sont-ils honnêtes ? (confiance annoncée contre réalité)")
    for lo, hi in ((0.50, 0.55), (0.55, 0.60), (0.60, 0.65), (0.65, 0.70), (0.70, 1.01)):
        s = (conf >= lo) & (conf < hi)
        if s.sum() < 30:
            log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% : seulement {int(s.sum())} matchs, trop peu")
            continue
        p, e = ic(hit[s])
        log(f"  annoncé {int(lo * 100)}-{int(min(hi, 1) * 100)}% (moyenne {conf[s].mean() * 100:.0f}%) : "
            f"{int(s.sum())} matchs, réalisé {p * 100:.0f}% (±{e * 100:.0f})")

    log("\n== 2) 'Sûr' (d'accord ET confiance >= seuil) contre le reste")
    h = n // 2
    for seuil in (0.60, 0.65, 0.70):
        sure = agree & (conf >= seuil)
        for nom, sl in (("tous", slice(None)), ("2e moitié seule", slice(h, None))):
            s, r = sure[sl], ~sure[sl]
            if s.sum() < 40:
                log(f"  seuil {int(seuil * 100)}% [{nom}] : seulement {int(s.sum())} matchs 'sûrs', trop peu")
                continue
            ps, es = ic(hit[sl][s]); pr, er = ic(hit[sl][r])
            diff = ps - pr
            marge = np.sqrt(es ** 2 + er ** 2)
            if diff - marge > 0:
                v = "DEMONTRE : les 'sûrs' réussissent plus"
            elif diff + marge < 0:
                v = "INVERSE"
            else:
                v = "écart trop faible pour être démontré"
            log(f"  seuil {int(seuil * 100)}% [{nom}] : {int(s.sum())} matchs 'sûrs' ({s.mean() * 100:.0f}%) "
                f"réussite {ps * 100:.0f}% | reste {pr * 100:.0f}% | écart {diff * 100:+.0f} pts (±{marge * 100:.0f}) -> {v}")
        log(f"     confiance annoncée moyenne des 'sûrs' : {conf[sure].mean() * 100:.0f}%" if sure.sum() else "")

    log("\n== 3) Le désaccord modèle/marché est-il un signal de prudence ?")
    for nom, s in (("d'accord", agree), ("désaccord", ~agree)):
        if s.sum() >= 40:
            p, e = ic(hit[s])
            log(f"  {nom} : {int(s.sum())} matchs, côté mis en avant réussi {p * 100:.0f}% (±{e * 100:.0f}), annoncé en moyenne {conf[s].mean() * 100:.0f}%")
    log("\nLecture : l'étiquette 'sûr' ne s'affiche que si le point 2 est DEMONTRE, et si le point 1 montre que")
    log("le réalisé suit l'annoncé (sinon on n'affiche pas de pourcentage trompeur). Sinon on ne l'ajoute pas.")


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
