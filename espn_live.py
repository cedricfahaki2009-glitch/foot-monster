"""espn_live.py - collecte polie de donnees de matchs (ESPN JSON non officiel + soccerdata xG)."""
from __future__ import annotations

import json
import random
import sqlite3
import time
from typing import Any, Callable, Dict, List, Optional

import requests

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
LIGUES = ["eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"]
TTL_COURT = 60.0          # match en cours / scoreboard : 60 s
FOREVER = 10 ** 10        # match termine : jamais retelecharge


class EspnError(Exception):
    """Erreur reseau ou reponse ESPN inexploitable."""


class HttpCache:
    """Cache sqlite : cle = URL + parametres."""

    def __init__(self, path: str = "espn_cache.sqlite") -> None:
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS cache("
            "k TEXT PRIMARY KEY, expires REAL, body TEXT)")
        self.db.commit()

    def get(self, key: str) -> Optional[Any]:
        row = self.db.execute(
            "SELECT expires, body FROM cache WHERE k=?", (key,)).fetchone()
        if row and row[0] > time.time():
            return json.loads(row[1])
        return None

    def put(self, key: str, data: Any, ttl: float) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO cache VALUES(?,?,?)",
            (key, time.time() + ttl, json.dumps(data)))
        self.db.commit()


class PoliteClient:
    """requests + delai minimum + backoff exponentiel (429 / 5xx / reseau)."""

    def __init__(self, cache: HttpCache, min_delay: float = 1.5,
                 max_retries: int = 5, backoff: float = 2.0,
                 session: Optional[requests.Session] = None) -> None:
        self.cache = cache
        self.min_delay = min_delay
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "analyse-foot-perso/1.0"})
        self._last = 0.0
        self.reseau = 0  # nombre de vraies requetes (pour controle)

    def _pause(self) -> None:
        reste = self.min_delay - (time.time() - self._last)
        if reste > 0:
            time.sleep(reste)

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None,
                 ttl_fn: Callable[[Any], float] = lambda d: TTL_COURT) -> Any:
        key = url + "?" + json.dumps(params or {}, sort_keys=True)
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        derniere = ""
        for essai in range(self.max_retries + 1):
            self._pause()
            self._last = time.time()
            try:
                self.reseau += 1
                r = self.session.get(url, params=params, timeout=15)
            except (requests.ConnectionError, requests.Timeout) as e:
                derniere = f"reseau: {e}"
                r = None
            if r is not None:
                if r.status_code == 200:
                    try:
                        data = r.json()
                    except ValueError as e:
                        raise EspnError(f"JSON invalide: {url}") from e
                    self.cache.put(key, data, ttl_fn(data))
                    return data
                if r.status_code == 429 or r.status_code >= 500:
                    derniere = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After", "")
                    if ra.isdigit():
                        time.sleep(min(int(ra), 120))
                else:
                    raise EspnError(f"HTTP {r.status_code}: {url}")
            attente = self.backoff ** (essai + 1) + random.uniform(0, 1)
            time.sleep(min(attente, 120))
        raise EspnError(f"abandon apres {self.max_retries} reprises ({derniere}): {url}")


def _num(x: Any) -> Optional[float]:
    try:
        return float(str(x).replace("%", ""))
    except (TypeError, ValueError):
        return None


class EspnClient:
    def __init__(self, http: PoliteClient) -> None:
        self.http = http

    def scoreboard(self, ligue: str, dates: Optional[str] = None) -> List[Dict[str, Any]]:
        data = self.http.get_json(f"{BASE}/{ligue}/scoreboard",
                         params={"dates": dates} if dates else None)
        out: List[Dict[str, Any]] = []
        for ev in data.get("events", []) or []:
            try:
                comp = (ev.get("competitions") or [{}])[0]
                st = ev.get("status", {}) or {}
                tp = st.get("type", {}) or {}
                eq = {c.get("homeAway"): c for c in comp.get("competitors", [])}
                if not ev.get("id") or "home" not in eq or "away" not in eq:
                    continue  # match incomplet : ignore
                dom, ext = eq.get("home", {}), eq.get("away", {})
                out.append({
                    "id": ev.get("id"),
                    "ligue": ligue,
                    "date": ev.get("date"),
                    "domicile": (dom.get("team") or {}).get("displayName"),
                    "exterieur": (ext.get("team") or {}).get("displayName"),
                    "score_dom": _num(dom.get("score")),
                    "score_ext": _num(ext.get("score")),
                    "minute": st.get("displayClock"),
                    "periode": st.get("period"),
                    "etat": tp.get("state"),            # pre / in / post
                    "termine": bool(tp.get("completed")),
                    "statut": tp.get("description"),
                })
            except (AttributeError, TypeError, IndexError):
                continue  # un match mal forme ne casse pas tout
        return out

    def stats_match(self, ligue: str, event_id: str, termine: bool = False) -> Dict[str, Any]:
        ttl = (lambda d: FOREVER) if termine else (lambda d: TTL_COURT)
        data = self.http.get_json(f"{BASE}/{ligue}/summary",
                                  params={"event": event_id}, ttl_fn=ttl)
        equipes: Dict[str, Dict[str, Optional[float]]] = {}
        voulu = {"totalShots": "tirs", "shotsOnTarget": "tirs_cadres",
                 "possessionPct": "possession", "yellowCards": "jaunes",
                 "redCards": "rouges"}
        for t in (data.get("boxscore") or {}).get("teams", []) or []:
            nom = (t.get("team") or {}).get("displayName", "?")
            d: Dict[str, Optional[float]] = {}
            for s in t.get("statistics", []) or []:
                if s.get("name") in voulu:
                    d[voulu[s["name"]]] = _num(s.get("displayValue"))
            equipes[nom] = d
        evts = []
        for k in data.get("keyEvents", []) or []:
            evts.append({
                "minute": (k.get("clock") or {}).get("displayValue"),
                "type": (k.get("type") or {}).get("text"),
                "equipe": (k.get("team") or {}).get("displayName"),
            })
        return {"equipes": equipes, "evenements": evts}

    def collecter(self, ligues: List[str]) -> List[Dict[str, Any]]:
        res: List[Dict[str, Any]] = []
        for lg in ligues:
            try:
                matchs = self.scoreboard(lg)
            except EspnError as e:
                print(f"[{lg}] ignore: {e}")
                continue
            for m in matchs:
                if m["etat"] == "in":  # stats seulement pour les matchs actifs
                    try:
                        m["stats"] = self.stats_match(lg, str(m["id"]))
                    except EspnError as e:
                        m["stats"] = {"erreur": str(e)}
                res.append(m)
        return res


def xg_historique(ligue: str = "ENG-Premier League", saison: str = "2025") -> List[Dict[str, Any]]:
    """xG par match via soccerdata/Understat (pip install soccerdata). Cache propre a soccerdata."""
    import soccerdata as sd  # import tardif : lib optionnelle
    u = sd.Understat(leagues=[ligue], seasons=[saison])
    df = u.read_schedule().reset_index()
    cols = [c for c in ["date", "home_team", "away_team", "home_goals",
                        "away_goals", "home_xg", "away_xg"] if c in df.columns]
    return df[cols].astype(str).to_dict("records")


if __name__ == "__main__":
    client = EspnClient(PoliteClient(HttpCache()))
    resultat = client.collecter(LIGUES)
    print(json.dumps({
        "nb_matchs": len(resultat),
        "en_cours": [m for m in resultat if m["etat"] == "in"],
        "premiers": resultat[:3],
    }, indent=2, ensure_ascii=False))
    try:
        xg = xg_historique()
        print(json.dumps({"xg_exemple": xg[:3]}, indent=2, ensure_ascii=False))
    except Exception as e:  # soccerdata absent ou source indisponible
        print("xG indisponible:", e)
