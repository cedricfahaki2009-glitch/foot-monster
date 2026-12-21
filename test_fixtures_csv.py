"""Lecture seule : football-data.co.uk donne-t-il les résultats de la saison en cours et les matchs à venir (D2) ?"""
import io
import pandas as pd
import requests

BASE = "https://www.football-data.co.uk"


def lire(url):
    r = requests.get(url, timeout=60)
    print(f"\n== {url} -> HTTP {r.status_code}, {len(r.content)} octets")
    if r.status_code != 200:
        return None
    df = pd.read_csv(io.StringIO(r.content.decode("latin-1")), on_bad_lines="skip")
    df.columns = [c.replace("ï»¿", "").strip() for c in df.columns]
    return df


def saison(code, s):
    df = lire(f"{BASE}/mmz4281/{s}/{code}.csv")
    if df is None:
        return
    print("lignes :", len(df), "| colonnes de cotes :", [c for c in df.columns if c.startswith(("AvgC", "Avg", "B365"))][:12])
    d = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
    ok = df["FTHG"].notna() if "FTHG" in df.columns else d.notna()
    print("matchs avec score :", int(ok.sum()), "| première date :", d.min(), "| dernière date :", d.max())
    print(df[["Date", "HomeTeam", "AwayTeam"] + [c for c in ("FTHG", "FTAG") if c in df.columns]].tail(3).to_string())


for code in ("D2", "E1"):
    saison(code, "2627")

f = lire(f"{BASE}/fixtures.csv")
if f is not None:
    print("colonnes :", list(f.columns)[:30])
    print("championnats présents :", f["Div"].value_counts().to_dict() if "Div" in f.columns else "pas de colonne Div")
    for div in ("D2", "E1", "SP2", "I2"):
        s = f[f["Div"] == div] if "Div" in f.columns else f.iloc[0:0]
        print(f"\n-- {div} : {len(s)} matchs à venir")
        if len(s):
            cols = [c for c in ("Date", "Time", "HomeTeam", "AwayTeam", "AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5") if c in s.columns]
            print(s[cols].head(4).to_string())
