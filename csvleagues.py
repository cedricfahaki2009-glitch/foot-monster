"""Ligues sans API gratuite, lues dans football-data.co.uk : résultats de la saison (fichier CSV)
+ matchs à venir et cotes (fixtures.csv). Utilisé par robot.py."""
import io
import zlib
from datetime import date

import pandas as pd
import requests

CSV_LEAGUES = {"BL2": "D2"}     # Bundesliga 2
CSV_BOOKS = ["B365", "BFD", "BV", "BW", "PP", "SKB"]
CSV_ODDS = {}                   # cotes des matchs à venir, rangées par robot.py après les prédictions


def log(*a):
    print(*a, flush=True)


def csv_id(code, day, home, away):
    """Identifiant entier stable (ces matchs n'ont pas de numéro officiel)."""
    return 900_000_000 + zlib.crc32(f"{code}|{day}|{home}|{away}".encode()) % 1_000_000_000


def _get(url):
    r = requests.get(url, timeout=60)
    if r.status_code != 200:
        log(f"  {url}: indisponible (code {r.status_code})")
        return None
    df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
    df.columns = [c.replace("\u00ef\u00bb\u00bf", "").strip() for c in df.columns]
    return df


def _devig(*odds):
    inv = [1 / float(o) for o in odds]
    t = sum(inv)
    return [x / t for x in inv], t - 1


def fetch_matches_csv(code):
    csv = CSV_LEAGUES[code]
    today = date.today()
    cy = today.year if today.month >= 7 else today.year - 1
    rows, seen = [], set()
    for y in (cy - 2, cy - 1, cy):
        raw = _get(f"https://www.football-data.co.uk/mmz4281/{y % 100:02d}{(y + 1) % 100:02d}/{csv}.csv")
        if raw is None or "FTHG" not in raw.columns:
            continue
        d = pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce")
        for i, r in raw.iterrows():
            if pd.isna(d[i]) or pd.isna(r.get("FTHG")) or pd.isna(r.get("FTAG")):
                continue
            day = d[i].strftime("%Y-%m-%d")
            seen.add((day, r["HomeTeam"], r["AwayTeam"]))
            rows.append({"id": csv_id(code, day, r["HomeTeam"], r["AwayTeam"]), "competition": code, "season": y,
                         "utc_date": day + "T12:00:00Z", "status": "FINISHED", "home": r["HomeTeam"], "away": r["AwayTeam"],
                         "home_goals": int(r["FTHG"]), "away_goals": int(r["FTAG"])})
    rows = list({r["id"]: r for r in rows}.values())      # pas deux fois le même match
    n_done = len(rows)
    odds = []
    fx = _get("https://www.football-data.co.uk/fixtures.csv")
    if fx is not None and "Div" in fx.columns:
        now = pd.Timestamp.now(tz="UTC")
        for _, r in fx[fx["Div"] == csv].iterrows():
            try:
                dt = pd.to_datetime(str(r["Date"]), dayfirst=True)
                hm = str(r.get("Time") if pd.notna(r.get("Time")) else "15:00")
                ts = pd.Timestamp(f"{dt:%Y-%m-%d} {hm}").tz_localize("Europe/London", ambiguous=True,
                                                                      nonexistent="shift_forward").tz_convert("UTC")
            except Exception:
                continue
            day = dt.strftime("%Y-%m-%d")
            if (day, r["HomeTeam"], r["AwayTeam"]) in seen or ts < now - pd.Timedelta(hours=2):
                continue
            mid = csv_id(code, day, r["HomeTeam"], r["AwayTeam"])
            rows.append({"id": mid, "competition": code, "season": cy, "utc_date": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "status": "SCHEDULED", "home": r["HomeTeam"], "away": r["AwayTeam"],
                         "home_goals": None, "away_goals": None})
            try:
                if all(pd.notna(r.get(c)) for c in ("AvgH", "AvgD", "AvgA")):
                    (ph, pd_, pa), marge = _devig(r["AvgH"], r["AvgD"], r["AvgA"])
                    o = {"match_id": mid, "bk_home": round(ph, 4), "bk_draw": round(pd_, 4), "bk_away": round(pa, 4),
                         "margin": round(marge, 4), "bk_over25": None,
                         "n_books": max(1, sum(bool(pd.notna(r.get(b + "H"))) for b in CSV_BOOKS)),
                         "updated_at": pd.Timestamp.now(tz="UTC").isoformat()}
                    if pd.notna(r.get("Avg>2.5")) and pd.notna(r.get("Avg<2.5")):
                        o["bk_over25"] = round(_devig(r["Avg>2.5"], r["Avg<2.5"])[0][0], 4)
                    odds.append(o)
            except Exception:
                pass
    CSV_ODDS[code] = odds
    log(f"  {code}: {n_done} matchs joués, {len(rows) - n_done} à venir (fixtures.csv), {len(odds)} avec cotes")
    return rows
