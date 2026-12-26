"""Test : si on avait parié 1 unité sur chaque match 'Sûr' (victoire) avec les vraies cotes, aurait-on gagné ou perdu ?
Lecture seule, aucune mise réelle. Tout vient de football-data.co.uk (résultats + cotes dans le même fichier)."""
import io
import os

import numpy as np
import pandas as pd
import requests

from test_meteo import log
from test_1x2 import TRIOS, walk_forward_1x2

CODES = {"PL": "E0", "FL1": "F1", "PD": "SP1", "SA": "I1", "BL1": "D1", "PPL": "P1", "ELC": "E1"}
ONLY = [c.strip() for c in os.environ.get("ONLY", "").split(",") if c.strip()]
SAISONS = os.environ.get("SAISONS", "1516,1617,1718,1819,1920,2021,2122,2223,2324,2425,2526").split(",")
W = 0.9
SEUILS = (0.55, 0.60, 0.65, 0.70)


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
        if trio is None or "HomeTeam" not in df.columns:
            log(f"  {comp} {s}: pas de cotes 1X2"); continue
        num = lambda c: pd.to_numeric(df[c], errors="coerce") if c in df.columns else np.nan
        d = pd.DataFrame({"date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
                          "home": df["HomeTeam"], "away": df["AwayTeam"], "hg": num("FTHG"), "ag": num("FTAG"),
                          "kh": num(trio[0]), "kd": num(trio[1]), "ka": num(trio[2])})
        for nom, opts in (("b365", ("B365CH", "B365H")), ("max", ("MaxCH", "MaxH"))):
            suf = next((o for o in opts if o in df.columns), None)
            for lettre, col in zip("hda", ("H", "D", "A")):
                d[f"{nom}_{lettre}"] = num(suf[:-1] + col) if suf else np.nan
        d["comp"] = comp
        d = d.dropna(subset=["date", "home", "away", "hg", "ag", "kh", "kd", "ka"])
        log(f"  {comp} {s}: {len(d)} matchs ({trio[0][:-1]})")
        frames.append(d)
    return pd.concat(frames) if frames else pd.DataFrame()


def paris(d, seuil, source, filtre_modele=True):
    """Renvoie date, comp, cote, gagné (0/1) pour les matchs 'Sûr' (ou favoris du marché seuls si filtre_modele=False)."""
    PK = 1 / d[["kh", "kd", "ka"]].values
    PK = PK / PK.sum(1, keepdims=True)
    PM = d[["mh", "md", "ma"]].values
    PM = PM / PM.sum(1, keepdims=True)
    pf = W * PK + (1 - W) * PM
    if filtre_modele:
        fav = pf.argmax(1)
        ok = (PM.argmax(1) == fav) & (PK.argmax(1) == fav) & (fav != 1) & (pf.max(1) >= seuil)
    else:
        fav = PK.argmax(1)
        ok = (fav != 1) & (PK.max(1) >= seuil)
    cols = {"avg": ("kh", "kd", "ka"), "b365": ("b365_h", "b365_d", "b365_a"), "max": ("max_h", "max_d", "max_a")}[source]
    O = d[list(cols)].values
    cote = O[np.arange(len(d)), fav]
    out = pd.DataFrame({"date": d.date.values, "comp": d.comp.values, "cote": cote, "gagne": (fav == d.res.values).astype(float),
                        "p": pf[np.arange(len(d)), fav]})[ok]
    return out.dropna(subset=["cote"]).sort_values("date").reset_index(drop=True)


def serie_max(g):
    best = cur = 0
    for x in g:
        cur = cur + 1 if x == 0 else 0
        best = max(best, cur)
    return best


def rapport(nom, b, detail=False):
    n = len(b)
    if n < 40:
        log(f"  {nom}: seulement {n} paris, trop peu pour conclure"); return
    profit = b.gagne.values * b.cote.values - 1
    roi, e = profit.mean(), 1.96 * profit.std() / np.sqrt(n)
    v = "GAGNANT démontré" if roi - e > 0 else "PERDANT démontré" if roi + e < 0 else "pas démontré (peut être gagnant ou perdant)"
    log(f"  {nom}: {n} paris | réussite {b.gagne.mean() * 100:.0f}% | cote moyenne {b.cote.mean():.2f} | résultat {roi * 100:+.1f}% (±{e * 100:.1f}) -> {v}")
    if detail:
        cum = np.cumsum(profit)
        dd = (np.maximum.accumulate(np.concatenate([[0], cum]))[1:] - cum).max()
        log(f"      mise fixe 1 unité : total {cum[-1]:+.1f} unités, pire baisse {dd:.1f} unités, plus longue série de défaites {serie_max(b.gagne.values)}")
        for etiq, frac in (("2 % du capital", None), ("Kelly au quart (prob. du robot)", "k")):
            cap, pic, pire = 100.0, 100.0, 0.0
            for r in b.itertuples():
                if frac is None:
                    f = 0.02
                else:
                    f = max(0.0, min(0.05, 0.25 * (r.p * r.cote - 1) / (r.cote - 1)))
                mise = cap * f
                cap += mise * (r.cote - 1) if r.gagne else -mise
                pic = max(pic, cap)
                pire = max(pire, 1 - cap / pic)
            log(f"      {etiq} (capital de départ 100) : final {cap:.0f}, pire baisse {pire * 100:.0f}%")


def analyse(d):
    d = d.sort_values("date").reset_index(drop=True)
    log(f"\nMatchs testés (prédits sans connaître le résultat, avec cotes) : {len(d)}")
    moitie = d.date.iloc[len(d) // 2]
    log(f"Seconde moitié = matchs à partir du {moitie.date()}")
    for source, etiq in (("avg", "cote moyenne des bookmakers"), ("b365", "cote Bet365 seule"), ("max", "MEILLEURE cote du marché (optimiste)")):
        log(f"\n===== Cotes utilisées pour parier : {etiq} =====")
        for seuil in SEUILS:
            log(f"-- Seuil 'Sûr' {int(seuil * 100)} %")
            b = paris(d, seuil, source)
            rapport("tous les matchs     ", b, detail=(seuil == 0.65 and source == "avg"))
            rapport("seconde moitié      ", b[b.date >= moitie])
    log("\n===== Comparaison à seuil 65 % (cote moyenne) =====")
    rapport("Sûr (modèle + marché d'accord)", paris(d, 0.65, "avg"))
    rapport("Favoris du marché seuls (sans le modèle)", paris(d, 0.65, "avg", filtre_modele=False))
    log("\n===== Par championnat (Sûr 65 %, cote moyenne) =====")
    b = paris(d, 0.65, "avg")
    for c in sorted(b.comp.unique()):
        rapport(f"{c:4s}", b[b.comp == c])
    log("\nLecture : 'résultat' = gain moyen par unité misée (+5 % = on gagne 5 centimes par franc misé).")
    log("Un taux de réussite élevé ne suffit pas : si la cote est trop basse, on perd quand même.")
    log("Les cotes utilisées ici sont celles de la fermeture (juste avant le match) : plus précises que celles du site à l'avance.")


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
        p = walk_forward_1x2(df)
        m = p.merge(raw.drop(columns=["date", "home", "away", "hg", "ag"]), left_on="match_id", right_on="id")
        log(f"  {len(m)} matchs testés pour {comp}")
        parts.append(m)
    if parts:
        analyse(pd.concat(parts, ignore_index=True))


if __name__ == "__main__":
    main()
