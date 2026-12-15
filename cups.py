"""Collecte des coupes (Highlightly) -> table matches de Supabase. Tourne une fois par jour."""
import os, re, sys, time
from datetime import datetime, timezone
import requests

KEY = os.environ.get("HIGHLIGHTLY_KEY", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SBK = os.environ.get("SUPABASE_SERVICE_KEY", "")
BUDGET = int(os.environ.get("MAX_REQ", "40"))
BASE = "https://soccer.highlightly.net"
SBH = {"apikey": SBK, "Authorization": "Bearer " + SBK, "Content-Type": "application/json"}
CUPS = {"CDR": 122477, "FAC": 39079, "CDF": 56950, "DFB": 69715, "CAFCL": 10996}
used = 0


def hl(path, **params):
    global used
    if used >= BUDGET:
        print("  limite de requêtes de sécurité atteinte"); return None
    used += 1
    time.sleep(1.2)
    r = requests.get(BASE + path, headers={"x-rapidapi-key": KEY}, params=params, timeout=30)
    print(f"  [{used}] {path} {params} -> {r.status_code} (reste/jour: {r.headers.get('x-ratelimit-requests-remaining', '?')})", flush=True)
    if r.status_code != 200:
        return None
    j = r.json()
    return j.get("data", j) if isinstance(j, dict) else j


def fetch_all(lid, season):
    out = []
    for page in range(6):
        ms = hl("/matches", leagueId=lid, season=season, limit=100, offset=page * 100)
        if ms is None:
            break
        out += ms
        if len(ms) < 100:
            break
    return out


def conv(m, code, season):
    st = m.get("state") or {}
    desc = str(st.get("description", "")).lower()
    ht, at = (m.get("homeTeam") or {}).get("name"), (m.get("awayTeam") or {}).get("name")
    if not ht or not at or not m.get("date"):
        return None
    row = {"id": m["id"], "competition": code, "season": season, "utc_date": m["date"],
           "home": ht, "away": at, "home_goals": None, "away_goals": None}
    if "not started" in desc:
        row["status"] = "TIMED"
        return row
    if not desc.startswith("finished"):
        return None  # en cours, reporté, annulé : on ignore
    mm = re.match(r"\s*(\d+)\s*-\s*(\d+)", str((st.get("score") or {}).get("current") or ""))
    if not mm:
        return None
    a, b = int(mm.group(1)), int(mm.group(2))
    if "extra time" in desc:   # score final incluant la prolongation : à 90 min c'était un nul
        a = b = min(a, b)      # approximation
    row.update(status="FINISHED", home_goals=a, away_goals=b)
    return row


def sb_count(code, season):
    r = requests.get(f"{SB}/rest/v1/matches", headers={**SBH, "Prefer": "count=exact"}, timeout=30,
                     params={"competition": f"eq.{code}", "season": f"eq.{season}", "select": "id", "limit": "1"})
    cr = r.headers.get("content-range", "*/0")
    return int(cr.split("/")[-1]) if "/" in cr else 0


def main():
    if not KEY:
        print("HIGHLIGHTLY_KEY manquant"); sys.exit(1)
    now = datetime.now(timezone.utc)
    cy = now.year if now.month >= 7 else now.year - 1
    total = 0
    for code, lid in CUPS.items():
        print(f"== {code}")
        rows = []
        for season in (cy, cy - 1):
            if season != cy and sb_count(code, season) >= 20:
                continue  # saison passée déjà rangée
            ms = fetch_all(lid, season)
            rs = [r for r in (conv(m, code, season) for m in ms) if r]
            print(f"  saison {season}: {len(ms)} matchs reçus, {len(rs)} retenus")
            rows += rs
        for i in range(0, len(rows), 500):
            r = requests.post(f"{SB}/rest/v1/matches?on_conflict=id", timeout=60,
                              headers={**SBH, "Prefer": "resolution=merge-duplicates,return=minimal"}, json=rows[i:i + 500])
            if r.status_code >= 300:
                print("  écriture Supabase", r.status_code, r.text[:200]); r.raise_for_status()
        total += len(rows)
    print(f"Terminé : {total} matchs rangés, {used} requêtes utilisées.")


if __name__ == "__main__":
    main()
