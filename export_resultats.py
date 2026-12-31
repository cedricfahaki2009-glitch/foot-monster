"""export_resultats.py - ecrit resultats.csv (matchs termines des 60 derniers jours) pour Google Sheets."""
import csv
import os
from datetime import datetime, timedelta, timezone

import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
H = {"apikey": KEY, "Authorization": "Bearer " + KEY}


def serial(d):
    """Numero de jour a la facon de Google Sheets (30/12/1899 = 0)."""
    return (d.date() - datetime(1899, 12, 30).date()).days


def main(path="resultats.csv"):
    depuis = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    rows, offset = [], 0
    while True:
        r = requests.get(f"{SB}/rest/v1/matches", headers=H, timeout=30, params={
            "select": "utc_date,home,away,home_goals,away_goals,competition",
            "status": "eq.FINISHED", "utc_date": f"gte.{depuis}",
            "order": "utc_date.asc", "limit": 1000, "offset": offset})
        r.raise_for_status()
        part = r.json()
        rows += part
        if len(part) < 1000:
            break
        offset += 1000
    out = []
    for m in rows:
        if m.get("home_goals") is None or m.get("away_goals") is None:
            continue  # jamais de score invente : seulement des vrais resultats
        d = datetime.fromisoformat(m["utc_date"].replace("Z", "+00:00"))
        out.append([serial(d), m["home"], m["away"], m["home_goals"], m["away_goals"],
                    d.strftime("%Y-%m-%d"), m["competition"]])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["jour", "domicile", "exterieur", "buts_dom", "buts_ext", "date", "competition"])
        w.writerows(out)
    print(f"{len(out)} resultat(s) ecrits dans {path}")


if __name__ == "__main__":
    main()
