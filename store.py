"""The training log. Every scan keeps its original image, so better readers can re-read old scans later."""
import gzip
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import cv2

from match import same_player

DATA = Path.home() / ".fm-assistant" / "data"
FIELDS = ["name", "position", "picked", "badge", "age", "ability", "ability_maybe", "potential", "potential_maybe",
          "con", "shp", "fatigue", "mor", "mor2", "wage", "expires"]


class Store:
    def __init__(self, folder=DATA):
        self.folder = Path(folder)
        (self.folder / "scans").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.folder / "fm.db")
        self.db.executescript(f"""
            CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, scanned_at TEXT, game_date TEXT, game_build TEXT,
                kind TEXT, image TEXT, words TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS players(id INTEGER PRIMARY KEY, scan_id INTEGER REFERENCES scans(id),
                {', '.join(FIELDS)}, corrected INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS advice(id INTEGER PRIMARY KEY, scan_id INTEGER REFERENCES scans(id), body TEXT);
            CREATE TABLE IF NOT EXISTS matches(id INTEGER PRIMARY KEY, scan_id INTEGER REFERENCES scans(id), date TEXT,
                competition TEXT, home TEXT, away TEXT, home_goals INTEGER, away_goals INTEGER, our_side TEXT,
                stats TEXT, tactic TEXT, squad_scan_id INTEGER);
            CREATE TABLE IF NOT EXISTS ratings(match_id INTEGER REFERENCES matches(id), side TEXT, name TEXT,
                rating REAL, goals INTEGER, assists INTEGER, UNIQUE(match_id, side, name));
            CREATE TABLE IF NOT EXISTS predictions(id INTEGER PRIMARY KEY, made_at TEXT, career TEXT, date TEXT,
                played TEXT, known TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS settled(career TEXT, key TEXT, status TEXT, date TEXT, UNIQUE(career, key));
            CREATE TABLE IF NOT EXISTS marks(career TEXT, uid INTEGER, status TEXT, body TEXT, UNIQUE(career, uid));
            CREATE TABLE IF NOT EXISTS targets(career TEXT, date TEXT, body TEXT, UNIQUE(career, date));
        """)
        for table, col in (("scans", "source TEXT DEFAULT 'screen'"), ("scans", "career TEXT"), ("players", "extra TEXT"),
                           ("matches", "career TEXT"), ("ratings", "minutes INTEGER"), ("ratings", "started INTEGER"),
                           ("ratings", "position TEXT")):
            try:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass  # already there
        sql = self.db.execute("SELECT sql FROM sqlite_master WHERE name='matches'").fetchone()[0]
        if "UNIQUE" in sql:  # early versions allowed a fixture once overall; two careers can share fixtures
            cols = "id,scan_id,date,competition,home,away,home_goals,away_goals,our_side,stats,tactic,squad_scan_id,career"
            with self.db:
                self.db.execute(f"CREATE TABLE matches_new({cols.replace('id,', 'id INTEGER PRIMARY KEY,', 1)})")
                self.db.execute(f"INSERT INTO matches_new SELECT {cols} FROM matches")
                self.db.execute("DROP TABLE matches")
                self.db.execute("ALTER TABLE matches_new RENAME TO matches")
        self.db.commit()

    def add_scan(self, img, kind, game_date=None, game_build=None, players=(), words=None, detail=None):
        now = datetime.now()
        name = now.strftime("%Y%m%d-%H%M%S-%f") + ".png"
        cv2.imencode(".png", img)[1].tofile(str(self.folder / "scans" / name))
        with self.db:
            sid = self.db.execute("INSERT INTO scans(scanned_at,game_date,game_build,kind,image,words,detail) VALUES(?,?,?,?,?,?,?)",
                                  (now.isoformat(timespec="seconds"), game_date, game_build, kind, name,
                                   json.dumps(words, ensure_ascii=False) if words else None,
                                   json.dumps(detail) if detail else None)).lastrowid
            for p in players:
                p["id"] = self.db.execute(
                    f"INSERT INTO players(scan_id,{','.join(FIELDS)}) VALUES(?{',?' * len(FIELDS)})",
                    [sid] + [None if p[f] is None else p[f] if isinstance(p[f], (str, int)) else float(p[f])
                             for f in FIELDS]).lastrowid
        return sid

    def correct(self, player_id, field, value):
        assert field in FIELDS
        with self.db:
            self.db.execute(f"UPDATE players SET {field}=?, corrected=1 WHERE id=?", (value, player_id))

    def add_advice(self, scan_id, advice):
        with self.db:
            self.db.execute("DELETE FROM advice WHERE scan_id=?", (scan_id,))
            self.db.execute("INSERT INTO advice(scan_id,body) VALUES(?,?)", (scan_id, json.dumps(advice)))

    def squad(self, before=None):
        """(scan id, game date, players) of the latest squad scan, or the latest before a given scan."""
        same = ("AND (source, IFNULL(career, '')) = (SELECT source, IFNULL(career, '') FROM scans WHERE id = :b)" if before else "")
        row = self.db.execute(f"SELECT id, game_date FROM scans WHERE kind='squad' AND id < :b {same} ORDER BY id DESC LIMIT 1",
                              {"b": before or 1 << 60}).fetchone()
        if not row:
            return None, None, []
        return row[0], row[1], self._players(row[0])

    def _players(self, scan_id):
        cur = self.db.execute(f"SELECT id,{','.join(FIELDS)},extra FROM players WHERE scan_id=? ORDER BY id", (scan_id,))
        players = []
        for r in cur:
            p = dict(zip(["id"] + FIELDS, r))
            p.update(json.loads(r[-1]) if r[-1] else {})
            players.append(p)
        return players

    def latest_save(self):
        """(career, game date, players, detail) of the latest save import."""
        row = self.db.execute("SELECT id, career, game_date, detail FROM scans WHERE source='save' ORDER BY id DESC LIMIT 1").fetchone()
        return (row[1], row[2], self._players(row[0]), json.loads(row[3])) if row else (None, None, [], {})

    def add_prediction(self, career, date, played, known, body):
        """played: match dates already in the save. known: later results the app had already seen when predicting."""
        key = (career, date, json.dumps(played), json.dumps(known))
        with self.db:
            self.db.execute("DELETE FROM predictions WHERE career=? AND date=? AND played=? AND known=?", key)
            self.db.execute("INSERT INTO predictions(career,date,played,known,made_at,body) VALUES(?,?,?,?,?,?)",
                            (*key, datetime.now().isoformat(timespec="seconds"), json.dumps(body, ensure_ascii=False)))

    def save_market(self, career, market):
        """Keep only the latest: it is large, and every save import brings a fresh one."""
        with gzip.open(self.folder / "market.json.gz", "wt", encoding="utf-8", compresslevel=5) as f:
            json.dump({"career": career} | market, f, ensure_ascii=False)

    def market(self):
        try:
            with gzip.open(self.folder / "market.json.gz", "rt", encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError, EOFError):
            return None
        return m if m["career"] == self.career() else None

    def mark(self, uid, status, about=None):
        """Shortlist a player ('short'), rule him out ('out'), or forget either (None)."""
        with self.db:
            self.db.execute("DELETE FROM marks WHERE career=? AND uid=?", (self.career(), uid))
            if status:
                self.db.execute("INSERT INTO marks VALUES(?,?,?,?)", (self.career(), uid, status, json.dumps(about or {}, ensure_ascii=False)))

    def settle(self, key, status, date):
        """Mark advice 'done' or 'ignore', or bring everything back with key=None."""
        with self.db:
            if key is None:
                self.db.execute("DELETE FROM settled WHERE career=? AND key NOT LIKE 'deal|%'", (self.career(),))  # contract decisions are undone on their own page
            else:
                self.db.execute("INSERT OR REPLACE INTO settled VALUES(?,?,?,?)", (self.career(), key, status, date))

    def unsettle(self, key):
        with self.db:
            self.db.execute("DELETE FROM settled WHERE career=? AND key=?", (self.career(), key))

    def settled(self):
        return {k: (s, d) for k, s, d in self.db.execute("SELECT key, status, date FROM settled WHERE career IS ?", (self.career(),))}

    def marks(self):
        """{uid: {'status', 'name', 'age', 'club', ...}}"""
        return {u: {"status": s, **json.loads(b)} for u, s, b in
                self.db.execute("SELECT uid, status, body FROM marks WHERE career IS ? ORDER BY rowid", (self.career(),))}

    def earlier_attributes(self, least=21, most=120):
        """(game date, {uid: attributes}) from the oldest save between `least` and `most` days before the latest, or None."""
        career, date, _, _ = self.latest_save()
        if not date:
            return None
        when, found = lambda s: datetime.strptime(s, "%d %b %Y"), []
        for sid, d in self.db.execute("SELECT id, game_date FROM scans WHERE source='save' AND career=?", (career,)):
            if least <= (when(date) - when(d)).days <= most:
                found.append((when(d), sid, d))
        if not found:
            return None
        _, sid, d = min(found)
        return d, {p["uid"]: p["attrs"] for p in self._players(sid) if p.get("attrs")}

    def new_targets(self, career, date, uids):
        """Remember this save's suggestions. -> those that weren't in the previous save's list (none on the first)"""
        when = lambda r: datetime.strptime(r[0], "%d %b %Y")
        rows = [r for r in self.db.execute("SELECT date, body FROM targets WHERE career=?", (career,)) if when(r) < when((date,))]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO targets VALUES(?,?,?)", (career, date, json.dumps(uids)))
        return set(uids) - set(json.loads(max(rows, key=when)[1])) if rows else set()

    def predictions(self):
        return [{"id": i, "date": d, "played": json.loads(p), "known": json.loads(k), **json.loads(b)} for i, d, p, k, b in
                self.db.execute("SELECT id,date,played,known,body FROM predictions WHERE career IS ? ORDER BY id", (self.career(),))]

    def last_build(self):
        """The FM27 version that wrote the last save imported."""
        row = self.db.execute("SELECT game_build FROM scans WHERE source='save' ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def career(self):
        row = self.db.execute("SELECT career FROM scans WHERE career IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def save_detail(self):
        """Fixtures, training and tactic from the latest save import, or {}."""
        row = self.db.execute("SELECT detail FROM scans WHERE source='save' ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else {}

    def import_save(self, data, career):
        """Store what save_export.py read. Re-importing the same in-game day replaces it."""
        now = datetime.now().isoformat(timespec="seconds")
        detail = {k: data[k] for k in ("club", "tactic", "fixtures", "training")} | {"standing": data.get("standing")}
        detail["played"] = [m["date"] for m in data["matches"]]
        with self.db:
            old = [r[0] for r in self.db.execute("SELECT id FROM scans WHERE source='save' AND career=? AND game_date=?",
                                                 (career, data["game_date"]))]
            for sid in old:
                self.db.execute("DELETE FROM players WHERE scan_id=?", (sid,))
                self.db.execute("DELETE FROM advice WHERE scan_id=?", (sid,))
                self.db.execute("DELETE FROM scans WHERE id=?", (sid,))
            sid = self.db.execute("INSERT INTO scans(id,scanned_at,game_date,game_build,kind,detail,source,career) "
                                  "VALUES((SELECT 1 + MAX(IFNULL((SELECT MAX(id) FROM scans), 0), ?)),?,?,?,'squad',?,'save',?)",
                                  (max(old, default=0), now, data["game_date"], data["build"], json.dumps(detail), career)).lastrowid
            for p in data["players"]:
                extra = {k: p[k] for k in ("uid", "senior", "familiarity", "attrs", "condition", "sharpness", "fatigue_raw",
                                           "morale", "hurt", "on_loan")} | {"deal": p.get("deal")}
                band = lambda v, lo, hi: None if v is None else round(max(0, min(1, (v - lo) / (hi - lo))), 2)
                row = {"name": p["name"], "position": p["position"], "picked": p["picked"], "badge": "", "age": p["age"],
                       "con": max(.01, band(p["condition"], 6000, 9000)), "shp": band(p["sharpness"], 5000, 10000),
                       "mor": band(p["morale"], 0, 20), "wage": str(p["wage"] or ""), "expires": p["expires"]}
                self.db.execute(f"INSERT INTO players(scan_id,{','.join(FIELDS)},extra) VALUES(?{',?' * (len(FIELDS) + 1)})",
                                [sid] + [row.get(f) for f in FIELDS] + [json.dumps(extra)])
            self.db.execute("UPDATE matches SET career=? WHERE career IS NULL", (career,))
            for m in data["matches"]:
                self._save_match(sid, m, career, detail["tactic"])
        return sid

    def _save_match(self, sid, m, career, tactic):
        old = self.db.execute("SELECT id, stats FROM matches WHERE career=? AND date=? AND our_side IS NOT NULL", (career, m["date"])).fetchone()
        if not old:  # the same game scanned before we knew which side was ours
            old = self.db.execute("SELECT id, stats FROM matches WHERE career=? AND date=? AND home=? AND away=?",
                                  (career, m["date"], m["home"], m["away"])).fetchone()
        values = (m["competition"], m["home"], m["away"], *m["score"], m["side"], career)
        if old:
            mid, stats = old[0], json.loads(old[1]) | m["stats"]
            self.db.execute("UPDATE matches SET competition=?,home=?,away=?,home_goals=?,away_goals=?,our_side=?,career=?,stats=? WHERE id=?",
                            (*values, json.dumps(stats), mid))
        else:
            mid = self.db.execute("INSERT INTO matches(competition,home,away,home_goals,away_goals,our_side,career,stats,date,scan_id,tactic) "
                                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (*values, json.dumps(m["stats"]), m["date"], sid, json.dumps(tactic))).lastrowid
        if m["ratings"]:
            self.db.execute("DELETE FROM ratings WHERE match_id=? AND side=?", (mid, m["side"]))
            for r in m["ratings"]:
                self.db.execute("INSERT OR REPLACE INTO ratings(match_id,side,name,rating,goals,assists,minutes,started,position) "
                                "VALUES(?,?,?,?,?,?,?,?,?)", (mid, m["side"], r["name"], r["rating"], r["goals"], r["assists"],
                                                             r.get("minutes"), r.get("started"), r.get("position")))

    def tactic(self):
        """Latest formation, mentality and instructions, which appear on different tactics tabs."""
        out = {"formation": None, "mentality": None, "instructions": {}}
        for (d,) in self.db.execute("SELECT detail FROM scans WHERE kind='tactics' AND detail IS NOT NULL ORDER BY id DESC LIMIT 10"):
            for k, v in json.loads(d).items():
                out[k] = out[k] or v
        saved = self.save_detail().get("tactic")  # the save knows the shape; only screens show the instructions
        if saved:
            out |= {k: saved.get(k) for k in ("formation", "mentality", "style")}
        return out

    def add_match(self, scan_id, m, ours=None):
        """Save a match, or merge into it if already saved (scan again after scrolling to add the substitutes).
        ours: "home" or "away" if known, otherwise worked out from the players."""
        squad_id, _, squad = self.squad()
        hits = {s: sum(any(same_player(p["name"], q["name"]) for q in squad) for p in m[s + "_players"])
                for s in ("home", "away")}
        side = max(hits, key=hits.get)
        if hits[side] < 3 or hits["home"] == hits["away"]:
            side = None
        side = ours or side
        with self.db:
            old = self.db.execute("SELECT id, our_side, stats FROM matches WHERE date IS ? AND home=? AND away=? AND (career IS NULL OR career IS ?)",
                                  (m["date"], m["home"], m["away"], self.career())).fetchone()
            if old:
                mid, side = old[0], side or old[1]
                stats = json.loads(old[2])
                for k, v in m["stats"].items():
                    was = stats.get(k, [None, None])
                    stats[k] = [n if n is not None else o for n, o in zip(v, was)]
                self.db.execute("UPDATE matches SET our_side=?, stats=?, home_goals=?, away_goals=? WHERE id=?", (side, json.dumps(stats), *m["score"], mid))
            else:
                mid = self.db.execute(
                    "INSERT INTO matches(scan_id,date,competition,home,away,home_goals,away_goals,our_side,stats,tactic,"
                    "squad_scan_id,career) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (scan_id, m["date"], m["competition"], m["home"], m["away"], *m["score"], side,
                     json.dumps(m["stats"]), json.dumps(self.tactic()), squad_id, self.career())).lastrowid
            for s in ("home", "away"):
                for p in m[s + "_players"]:
                    name = p["name"]
                    if s == side:
                        full = [q["name"] for q in squad if same_player(name, q["name"])]
                        if len(full) == 1:  # drop any copy saved under the short name before the squad was known
                            self.db.execute("DELETE FROM ratings WHERE match_id=? AND side=? AND name=?", (mid, s, name))
                            name = full[0]
                    self.db.execute("INSERT INTO ratings(match_id,side,name,rating,goals,assists) VALUES(?,?,?,?,?,?) "
                                    "ON CONFLICT DO UPDATE SET rating=excluded.rating, goals=excluded.goals, assists=excluded.assists",
                                    (mid, s, name, p["rating"], p["goals"], p["assists"]))
        return side

    def matches(self):
        """Our matches, latest game date first, with every pair of numbers as [us, them]."""
        out = []
        for mid, date, comp, home, away, hg, ag, side, stats in self.db.execute(
                "SELECT id,date,competition,home,away,home_goals,away_goals,our_side,stats FROM matches "
                "WHERE our_side IS NOT NULL AND (career IS NULL OR career IS ?) ORDER BY id DESC", (self.career(),)):
            flip = (lambda v: v[::-1]) if side == "away" else list
            ratings = [dict(zip(("name", "rating", "goals", "assists", "minutes", "started", "position"), r)) for r in self.db.execute(
                "SELECT name,rating,goals,assists,minutes,started,position FROM ratings WHERE match_id=? AND side=? ORDER BY rating DESC", (mid, side))]
            out.append({"date": date, "competition": comp, "opponent": away if side == "home" else home, "venue": side,
                        "score": flip([hg, ag]), "stats": {k: flip(v) for k, v in json.loads(stats).items()},
                        "ratings": ratings})
        when = lambda m: datetime.strptime(m["date"], "%d %b %Y") if m["date"] else datetime.min
        return sorted(out, key=when, reverse=True)

    def counts(self):
        return dict(self.db.execute("SELECT kind, COUNT(*) FROM scans GROUP BY kind"))
