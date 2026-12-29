"""Analyse des minutes de buts (données collectées par minutes.py). Lecture seule.
1) combien de données, et sont-elles fiables ? 2) quand les buts arrivent-ils ? 3) le rythme des buts dans le temps
aide-t-il à estimer 'plus de 2,5 buts' en cours de match ? (comparé à la réalité, pas aux bookmakers)."""
import math
from collections import Counter, defaultdict

import numpy as np
from scipy.stats import chi2, poisson

from test_meteo import sb_get, log

BUCKETS = ["1-15", "16-30", "31-45", "45+", "46-60", "61-75", "76-90", "90+"]
REGULIERS = ["1-15", "16-30", "31-45", "46-60", "61-75", "76-90"]
MOTS_NON = ("miss", "save", "disallow", "cancel", "no goal", "shootout", "var")


def est_but(kind):
    k = str(kind).lower()
    return ("goal" in k or "penalty" in k) and not any(w in k for w in MOTS_NON)


def est_rouge(kind):
    return "red" in str(kind).lower()


def tranche(m, e):
    if m == 45 and e > 0:
        return "45+"
    if m >= 90 and (e > 0 or m > 90):
        return "90+"
    for borne, nom in ((15, "1-15"), (30, "16-30"), (45, "31-45"), (60, "46-60"), (75, "61-75")):
        if m <= borne:
            return nom
    return "76-90"


def tkey(m, e):
    """Moment d'un but sur une échelle simple : arrêts de jeu de la 1re mi-temps = 45, arrêts de jeu finaux = 91."""
    if m >= 90 and (e > 0 or m > 90):
        return 91
    if m <= 45:
        return max(m, 1)
    return m


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - h, c + h


def pct(x):
    return f"{x * 100:.0f}%"


def verdict(diff):
    m, e = diff.mean(), 1.96 * diff.std() / math.sqrt(len(diff))
    v = "MEILLEUR de façon fiable" if m - e > 0 else "MOINS BON de façon fiable" if m + e < 0 else "écart trop faible pour être démontré"
    return m, e, v


def charger():
    ms = sb_get("goal_matches", {"select": "hl_id,competition,season,home_goals,away_goals", "done": "eq.true"})
    ev = sb_get("goal_events", {"select": "hl_id,competition,minute,extra,side,kind"})
    return ms, ev


def main():
    ms, ev = charger()
    log(f"== 1) Données disponibles : {len(ms)} matchs traités, {len(ev)} événements")
    par = Counter(m["competition"] for m in ms)
    log("  par championnat : " + ", ".join(f"{c} {n}" for c, n in sorted(par.items())))
    log("  types d'événements trouvés : " + ", ".join(f"{k} ×{n}" for k, n in Counter(e["kind"] for e in ev).most_common()))
    if len(ms) < 100:
        log("  Moins de 100 matchs : trop peu pour conclure. Reviens dans quelques jours."); return

    par_match = defaultdict(list)
    for e in ev:
        par_match[e["hl_id"]].append(e)
    bons = []
    for m in ms:
        buts = [e for e in par_match.get(m["hl_id"], []) if est_but(e["kind"])]
        total = m["home_goals"] + m["away_goals"]
        if len(buts) == total:
            bons.append({"m": m, "buts": [(int(b["minute"]), int(b["extra"] or 0)) for b in buts],
                         "rouges": [(int(r["minute"]), r["side"]) for r in par_match.get(m["hl_id"], []) if est_rouge(r["kind"])],
                         "total": total})
    log(f"  matchs dont la liste des buts correspond au score final : {len(bons)} sur {len(ms)} ({pct(len(bons) / len(ms))})")
    log("  Seuls ces matchs sont utilisés ci-dessous (les autres ont une liste de buts incomplète ou fausse).")
    if len(bons) < 100:
        log("  Moins de 100 matchs fiables : trop peu pour conclure."); return
    tous = [(b["m"]["competition"], *x) for b in bons for x in b["buts"]]
    n_buts = len(tous)
    log(f"  buts analysés : {n_buts} ; moyenne {n_buts / len(bons):.2f} buts par match")

    log("\n== 2) Quand les buts arrivent-ils ?")
    c = Counter(tranche(m, e) for _, m, e in tous)
    for nom in BUCKETS:
        k = c.get(nom, 0)
        lo, hi = wilson(k, n_buts)
        log(f"  {nom:6s}: {k:4d} buts = {pct(k / n_buts)} (entre {pct(lo)} et {pct(hi)})")
    reg = np.array([c.get(n, 0) for n in REGULIERS], float)
    stat = ((reg - reg.sum() / 6) ** 2 / (reg.sum() / 6)).sum()
    pval = 1 - chi2.cdf(stat, 5)
    log(f"  Test : les 6 tranches de 15 minutes sont-elles égales ? p = {pval:.4f} -> " + ("NON, la répartition n'est pas uniforme" if pval < 0.01 else "pas de différence démontrée"))
    h1 = sum(c.get(n, 0) for n in ("1-15", "16-30", "31-45", "45+"))
    lo, hi = wilson(n_buts - h1, n_buts)
    log(f"  Buts en 2e mi-temps (arrêts de jeu inclus) : {pct((n_buts - h1) / n_buts)} (entre {pct(lo)} et {pct(hi)})")
    tard = c.get("76-90", 0) + c.get("90+", 0)
    log(f"  Buts après la 75e minute : {pct(tard / n_buts)}")
    n_late = sum(1 for b in bons if any(tkey(m, e) > 75 for m, e in b["buts"]))
    log(f"  Matchs avec au moins un but après la 75e : {pct(n_late / len(bons))}")
    log("  Par championnat (part des buts en 2e mi-temps | après la 75e) :")
    for comp in sorted(par):
        sub = [x for x in tous if x[0] == comp]
        if len(sub) < 150:
            log(f"    {comp}: seulement {len(sub)} buts, trop peu"); continue
        s2 = sum(1 for _, m, e in sub if tranche(m, e) in ("46-60", "61-75", "76-90", "90+")) / len(sub)
        s3 = sum(1 for _, m, e in sub if tkey(m, e) > 75) / len(sub)
        log(f"    {comp:4s}: {len(sub)} buts | 2e mi-temps {pct(s2)} | après 75e {pct(s3)}")

    log("\n== 3) Penalties et cartons rouges")
    pen = sum(1 for e in ev if "penalty" in str(e["kind"]).lower() and est_but(e["kind"]))
    log(f"  buts sur penalty : {pen} sur {n_buts} événements de but ({pct(pen / max(n_buts, 1))})")
    nr = sum(len(b["rouges"]) for b in bons)
    log(f"  cartons rouges : {nr} dans {sum(1 for b in bons if b['rouges'])} matchs sur {len(bons)}")
    if nr < 30:
        log("  Trop peu de cartons rouges pour étudier leur effet.")
    else:
        log("  Effet du carton rouge sur les buts : non étudié ici (la liste des cartons n'est pas assez précise pour une conclusion fiable).")

    log("\n== 4) Probabilité de 'plus de 2,5 buts' en cours de match, d'après nos données")
    log("  (part des matchs qui finissent à 3 buts ou plus, selon le score au moment indiqué)")
    for t in (45, 60, 75):
        ligne = []
        for g in (0, 1, 2):
            sel = [b for b in bons if sum(1 for m, e in b["buts"] if tkey(m, e) <= t) == g]
            if len(sel) >= 20:
                k = sum(1 for b in sel if b["total"] >= 3)
                lo, hi = wilson(k, len(sel))
                ligne.append(f"{g} {'but' if g < 2 else 'buts'} : {pct(k / len(sel))} ({len(sel)} matchs, {pct(lo)}-{pct(hi)})")
            else:
                ligne.append(f"{g} {'but' if g < 2 else 'buts'} : trop peu")
        log(f"  à la {t}e minute{' (mi-temps)' if t == 45 else ''} : " + " | ".join(ligne))

    log("\n== 5) Le rythme réel des buts dans le temps améliore-t-il l'estimation en cours de match ?")
    log("  A = on suppose que les buts arrivent à rythme constant ; B = on utilise le vrai profil des buts dans le temps ;")
    log("  C = on regarde directement les matchs passés avec le même score. Mesure : erreur (Brier) contre ce qui s'est passé. Plus bas = mieux.")
    rng = np.random.default_rng(0)
    idx = rng.permutation(len(bons))
    folds = np.array_split(idx, 5)
    res = {t: {"A": [], "B": [], "C": []} for t in (45, 60, 75)}
    for f in folds:
        test = set(f.tolist())
        train = [bons[i] for i in range(len(bons)) if i not in test]
        mu = np.mean([b["total"] for b in train])
        keys = [tkey(m, e) for b in train for m, e in b["buts"]]
        for t in (45, 60, 75):
            rem_B = sum(1 for k in keys if k > t) / len(keys)
            rem_A = (90 - t) / 90
            freq = defaultdict(lambda: [0, 0])
            for b in train:
                g = min(sum(1 for m, e in b["buts"] if tkey(m, e) <= t), 3)
                freq[g][0] += 1 if b["total"] >= 3 else 0
                freq[g][1] += 1
            for i in test:
                b = bons[i]
                g = sum(1 for m, e in b["buts"] if tkey(m, e) <= t)
                y = 1.0 if b["total"] >= 3 else 0.0
                pA = 1.0 if g >= 3 else float(poisson.sf(2 - g, mu * rem_A))
                pB = 1.0 if g >= 3 else float(poisson.sf(2 - g, mu * rem_B))
                k, n = freq[min(g, 3)]
                pC = (k + 1) / (n + 2)
                for nom, p in (("A", pA), ("B", pB), ("C", pC)):
                    p = min(max(p, 0.001), 0.999)
                    res[t][nom].append((p - y) ** 2)
    for t in (45, 60, 75):
        A, B, C = (np.array(res[t][x]) for x in "ABC")
        log(f"  à la {t}e minute : A {A.mean():.4f} | B {B.mean():.4f} | C {C.mean():.4f}")
        for nom, X in (("B (vrai profil) contre A (rythme constant)", A - B), ("C (matchs passés) contre B", B - C)):
            m, e, v = verdict(X)
            log(f"     {nom} : gain {m:+.5f} (±{e:.5f}) -> {v}")
    log("\nLecture : ce test compare à la réalité, pas aux bookmakers. Même si le vrai profil est meilleur que le rythme constant,")
    log("cela ne prouve pas qu'on bat les cotes en direct. Il sert à bien estimer les probabilités en cours de match.")


if __name__ == "__main__":
    main()
