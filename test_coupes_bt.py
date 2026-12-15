"""Backtest des coupes : le modèle bat-il la méthode simple ? Quels matchs sont fiables ? (lecture seule)"""
import difflib, re, unicodedata
import numpy as np
import pandas as pd

from test_meteo import sb_get, log
from foot_monster import GoalMachine, summarize

CUPS = {"CDR": "PD", "FAC": "PL", "CDF": "FL1", "DFB": "BL1", "CAFCL": None}
NOMS = {"CDR": "Copa del Rey", "FAC": "FA Cup", "CDF": "Coupe de France", "DFB": "DFB-Pokal", "CAFCL": "CAF Champions League"}
CUPSTOP = {"fc", "afc", "cf", "ac", "sc", "ssc", "rc", "rcd", "ud", "cd", "ca", "sv", "vfb", "vfl", "tsg", "fsv", "club",
           "de", "the", "1899", "1909", "04", "05", "96", "1901", "calcio", "ssd", "as", "us", "1", "and"}
ALIAS = {"wolves": "wolverhampton wanderers", "man united": "manchester united", "man city": "manchester city",
         "spurs": "tottenham hotspur", "tottenham": "tottenham hotspur", "nottm forest": "nottingham forest",
         "west brom": "west bromwich albion", "newcastle": "newcastle united", "leeds": "leeds united",
         "west ham": "west ham united", "brighton": "brighton hove albion", "leicester": "leicester city",
         "bayern munich": "bayern munchen", "monchengladbach": "borussia monchengladbach", "leverkusen": "bayer 04 leverkusen",
         "psg": "paris saint germain", "paris sg": "paris saint germain", "marseille": "olympique marseille", "lyon": "olympique lyonnais"}


def clean_team(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("&", " "))
    return " ".join(t for t in s.split() if t not in CUPSTOP)


def map_cup_names(cup_names, league_names):
    lg = {}
    for n in league_names:
        lg.setdefault(clean_team(n), n)
    mapping = {}
    for c in cup_names:
        k = clean_team(c)
        k = clean_team(ALIAS.get(k, k)) if k in ALIAS else k
        if k in lg:
            mapping[c] = lg[k]; continue
        sub = [lk for lk in lg if k and len(k) >= 5 and set(k.split()) <= set(lk.split())]
        if len(sub) == 1:
            mapping[c] = lg[sub[0]]; continue
        sc = sorted(((difflib.SequenceMatcher(None, k, lk).ratio(), lk) for lk in lg), reverse=True)[:2]
        if sc and sc[0][0] >= 0.88 and (len(sc) < 2 or sc[0][0] - sc[1][0] >= 0.05):
            mapping[c] = lg[sc[0][1]]
    return mapping


def frame(rows):
    rows = [r for r in rows if r["status"] == "FINISHED" and r["home_goals"] is not None]
    return pd.DataFrame({"date": pd.to_datetime([r["utc_date"] for r in rows], utc=True).tz_convert(None).normalize(),
                         "home": [r["home"] for r in rows], "away": [r["away"] for r in rows],
                         "hg": [int(r["home_goals"]) for r in rows], "ag": [int(r["away_goals"]) for r in rows]})


def judge(d):
    m, e = d.mean(), 1.96 * d.std() / np.sqrt(len(d))
    if m - e > 0: return m, e, "MEILLEUR de façon fiable"
    if m + e < 0: return m, e, "MOINS BON de façon fiable"
    return m, e, "écart trop faible pour être démontré"


def run(code, league_df, rows, league_teams):
    cup = frame(rows)
    if len(cup) < 60:
        log(f"  {code}: seulement {len(cup)} matchs terminés, trop peu pour un test"); return None
    mp = map_cup_names(set(cup.home) | set(cup.away), league_teams) if league_teams else {}
    cup["home"], cup["away"] = cup.home.map(lambda t: mp.get(t, t)), cup.away.map(lambda t: mp.get(t, t))
    cup["core"] = True
    cup["known"] = cup.home.isin(league_teams) & cup.away.isin(league_teams) if league_teams else False
    log(f"  {code}: {len(cup)} matchs de coupe, {int(cup.known.sum()) if league_teams else 0} avec les deux équipes connues du championnat")
    lg = league_df.copy(); lg["core"] = False; lg["known"] = False
    full = pd.concat([cup, lg]).sort_values("date").reset_index(drop=True)
    cur, end = cup.date.sort_values().iloc[int(len(cup) * 0.5)], cup.date.max()
    out = []
    while cur <= end:
        nxt = cur + pd.Timedelta(days=21)
        train, test = full[full.date < cur], full[(full.date >= cur) & (full.date < nxt) & full.core]
        if len(test):
            m = GoalMachine(w_ml=0.0).fit(train)
            tc = train[train.core]
            base_p = ((tc.hg + tc.ag) >= 3).mean(); base_g = (tc.hg + tc.ag).mean()
            for r in test.itertuples():
                s = summarize(m.variants(r.home, r.away, r.date)["ensemble"])
                out.append({"y": float(r.hg + r.ag >= 3), "tot": r.hg + r.ag, "p": s["over2.5"], "mu": s["exp_total"],
                            "bp": base_p, "bg": base_g, "known": bool(r.known)})
        cur = nxt
    return pd.DataFrame(out)


def report(code, d):
    for nom, sub in (("tous les matchs", d), ("deux équipes connues", d[d.known]), ("équipe(s) inconnue(s)", d[~d.known])):
        if len(sub) < 40:
            log(f"   [{nom}] {len(sub)} matchs : trop peu pour conclure"); continue
        gb = ((sub.bp - sub.y) ** 2 - (sub.p - sub.y) ** 2)   # > 0 : le modèle fait mieux
        gm = (sub.tot - sub.bg).abs() - (sub.tot - sub.mu).abs()
        hit_m, hit_b = ((sub.p > .5) == (sub.y == 1)).mean(), ((sub.bp > .5) == (sub.y == 1)).mean()
        a, b, v1 = judge(gb); c, e, v2 = judge(gm)
        log(f"   [{nom}] {len(sub)} matchs | bonnes réponses +2,5 : modèle {hit_m*100:.0f}% / simple {hit_b*100:.0f}%")
        log(f"      Brier +2,5 : gain {a:+.4f} (±{b:.4f}) -> {v1}")
        log(f"      Erreur de buts : gain {c:+.3f} (±{e:.3f}) -> {v2}")


def main():
    allm = sb_get("matches", {"select": "id,competition,utc_date,home,away,home_goals,away_goals,status"})
    for code, parent in CUPS.items():
        log(f"\n== {NOMS[code]}")
        rows = [m for m in allm if m["competition"] == code]
        if parent:
            lrows = [m for m in allm if m["competition"] == parent]
            ldf = frame(lrows)
            teams = set(ldf.home) | set(ldf.away)
        else:
            ldf, teams = frame([]), set()
        d = run(code, ldf, rows, teams)
        if d is not None and len(d):
            report(code, d)
    log("\nLecture : une coupe n'est publiée sur le site que si le modèle est MEILLEUR de façon fiable, ou au moins égal sur les matchs aux deux équipes connues.")


if __name__ == "__main__":
    main()
