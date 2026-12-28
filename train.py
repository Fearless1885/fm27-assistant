"""Learns which visible attributes lead to good match ratings, from the world snapshots kept at each save import.

It adjusts the hand-set weights in picker.py rather than starting from nothing, and is only switched on if it predicts
the ratings of players it hasn't seen better than those weights do. Hidden values are never used. Goalkeepers stay on the
hand-set weights: too few have ratings to learn from.
Run: python train.py      Result: ~/.fm-assistant/data/models/rating.json
"""
import gzip
import json
import sys
from datetime import datetime

import numpy as np

import picker
from store import DATA

ATTRS = """crossing dribbling finishing heading long_shots marking off_the_ball passing penalty_taking tackling vision handling aerial_reach command_of_area communication kicking throwing anticipation decisions one_on_ones positioning reflexes first_touch technique flair corners teamwork work_rate long_throws eccentricity rushing_out punching acceleration free_kick_taking strength stamina pace jumping_reach leadership dirtiness balance bravery consistency aggression agility important_matches injury_proneness versatility natural_fitness determination composure concentration""".split()
POSITIONS = "gk sw dl dc dr dm ml mc mr aml amc amr stc wbl wbr".upper().split()
HIDDEN = {"consistency", "dirtiness", "important_matches", "injury_proneness", "versatility"}
GROUPS = {"GK": "GK", "DC": "DC", "SW": "DC", "DL": "FB", "DR": "FB", "WBL": "FB", "WBR": "FB", "DM": "CM", "MC": "CM",
          "ML": "WIDE", "MR": "WIDE", "AML": "WIDE", "AMR": "WIDE", "AMC": "AMC", "STC": "ST"}
REPRESENT = {"DC": "DC", "FB": "DR", "CM": "MC", "WIDE": "AMR", "AMC": "AMC", "ST": "STC"}
VISIBLE = [a for a in ATTRS if a not in HIDDEN]
KEEPING = {"handling", "aerial_reach", "command_of_area", "communication", "kicking", "throwing", "one_on_ones", "reflexes",
           "eccentricity", "rushing_out", "punching"}
OUTFIELD = np.array([a not in KEEPING for a in VISIBLE], float)
MIN_APPS = 5
LAMBDAS = [3, 10, 30, 100, 300, 1000, 1e5]  # the last one means "trust the hand weights completely"


def latest_snapshots(folder=DATA / "snapshots"):
    return [max(c.glob("*.json.gz")) for c in sorted(folder.iterdir()) if any(c.glob("*.json.gz"))] if folder.exists() else []


def load(paths):
    """One row per player: attributes relative to team-mates in the same role, and average match rating."""
    rows, seen = [], set()
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        idx = [ATTRS.index(a) for a in VISIBLE]
        people, squads = {}, {}
        for p in d["players"]:
            if not p["attrs"] or not p["positions"]:
                continue
            pos = POSITIONS[int(np.argmax(p["positions"]))]
            people[p["uid"]] = (GROUPS[pos], np.array([p["attrs"][i] for i in idx], float), pos)
            squads.setdefault(p["team"], []).append(p["uid"])
        best = {}
        for r in d["player_season_stats"]:
            if r["kind"] in ("calendar_year_overall", "overall") and r["average_rating"] and r["rated_appearances"] >= MIN_APPS:
                if r["player_uid"] in people and people[r["player_uid"]][0] != "GK" and r["rated_appearances"] > best.get(r["player_uid"], {"rated_appearances": 0})["rated_appearances"]:
                    best[r["player_uid"]] = r
        for uid, r in best.items():
            if uid in seen:  # the same real player in another career
                continue
            seen.add(uid)
            group, x, pos = people[uid]
            mates = [people[u][1] for u in squads.get(r["team_id"], []) if people[u][0] != "GK"]
            rows.append({"uid": uid, "group": group, "pos": pos if pos != "SW" else "DC", "team": r["team_id"],
                         "x": (x - (np.mean(mates, axis=0) if len(mates) >= 5 else np.nan)) * OUTFIELD, "y": r["average_rating"],
                         "n": r["rated_appearances"]})
    return [r for r in rows if not np.isnan(r["x"]).any()]


def hand(pos):
    w = picker.WEIGHTS[pos]
    v = np.array([w.get(a, 0) for a in VISIBLE], float)
    return v / v.sum()


class Model:
    """rating = role average + team effect + slope * (hand-weighted attributes) + learned adjustments."""

    def __init__(self, rows, lam, use_hand=True):
        self.lam, self.use_hand = lam, use_hand
        self.groups = sorted({r["group"] for r in rows})
        self.teams = {t: i for i, t in enumerate(sorted({r["team"] for r in rows}))}
        X, y = self._design(rows), np.array([r["y"] for r in rows])
        w = np.array([r["n"] / (r["n"] + 6) for r in rows])  # ratings from few games are noisier
        self.xx, self.xy = X.T @ (X * w[:, None]), X.T @ (w * y)
        self.solve(lam)

    def solve(self, lam):
        self.lam, use_hand, G, K = lam, self.use_hand, len(self.groups), len(VISIBLE)
        pen = np.concatenate([np.full(G, 1e-3), np.full(1, 1e-3 if use_hand else 1e9), np.full(len(self.teams), 2.0),
                              np.full(K, lam), np.full(G * K, lam * 2)])
        self.beta = np.linalg.solve(self.xx + np.diag(pen), self.xy)
        return self

    def _design(self, rows):
        G, T, K = len(self.groups), len(self.teams), len(VISIBLE)
        X = np.zeros((len(rows), G + 1 + T + K + G * K))
        for i, r in enumerate(rows):
            g = self.groups.index(r["group"]) if r["group"] in self.groups else None
            if g is not None:
                X[i, g] = 1
                X[i, G + 1 + T + K + g * K:G + 1 + T + K + (g + 1) * K] = r["x"] / 3
            X[i, G] = hand(r["pos"]) @ r["x"]
            if r["team"] in self.teams:
                X[i, G + 1 + self.teams[r["team"]]] = 1
            X[i, G + 1 + T:G + 1 + T + K] = r["x"] / 3
        return X

    def predict(self, rows, attributes_only=False):
        X = self._design(rows)
        if attributes_only:
            X[:, :len(self.groups)] = 0
            X[:, len(self.groups) + 1:len(self.groups) + 1 + len(self.teams)] = 0
        out = X @ self.beta
        if self.use_hand and self.lam < 1e9:  # judge the model as it will be used, without the negative weights
            minus = {p: np.minimum(self.raw_weights(p), 0) for p in {r["pos"] for r in rows}}
            out = out - np.array([minus[r["pos"]] @ r["x"] for r in rows])
        return out

    def weights(self, pos):
        """Rating points per attribute point for a position. Never negative: being worse at something can't make a player
        better, so a negative weight is noise, and picking the best of thousands of players would seek that noise out."""
        return np.maximum(self.raw_weights(pos), 0)

    def raw_weights(self, pos):
        G, T, K = len(self.groups), len(self.teams), len(VISIBLE)
        g = GROUPS[pos]
        w = self.beta[G] * hand(pos) + self.beta[G + 1 + T:G + 1 + T + K] / 3
        if g in self.groups:
            s = G + 1 + T + K + self.groups.index(g) * K
            w = w + self.beta[s:s + K] / 3
        return w


def base(model, pos):
    """Average match rating in a position."""
    g = GROUPS[pos]
    return float(model.beta[model.groups.index(g)]) if g in model.groups else float(np.mean(model.beta[:len(model.groups)]))


def folds(n, k, rng):
    f = np.arange(n) % k
    rng.shuffle(f)
    return f


def choose(rows, use_hand, rng):
    f, w, y = folds(len(rows), 4, rng), np.array([r["n"] / (r["n"] + 6) for r in rows]), np.array([r["y"] for r in rows])
    err = np.zeros(len(LAMBDAS))
    for k in range(4):
        te = [r for r, g in zip(rows, f) if g == k]
        m = Model([r for r, g in zip(rows, f) if g != k], LAMBDAS[0], use_hand)
        X = m._design(te)
        for i, lam in enumerate(LAMBDAS):
            err[i] += (w[f == k] * (y[f == k] - X @ m.solve(lam).beta) ** 2).sum()
    return LAMBDAS[int(np.argmin(err))]


def compare(rows, repeats=4, seed=0):
    """Predictions for held-out players, averaged over repeated 5-fold splits. Settings are chosen inside each split."""
    rng, n = np.random.default_rng(seed), len(rows)
    out = {k: np.zeros(n) for k in ("no attributes", "hand weights", "learned", "learned from nothing")}
    for _ in range(repeats):
        f = folds(n, 5, rng)
        for k in range(5):
            tr, te = [r for r, g in zip(rows, f) if g != k], [r for r, g in zip(rows, f) if g == k]
            for name, model in (("no attributes", Model(tr, 1e9, False)), ("hand weights", Model(tr, 1e9)),
                                ("learned", Model(tr, choose(tr, True, rng))),
                                ("learned from nothing", Model(tr, choose(tr, False, rng), False))):
                out[name][f == k] += model.predict(te) / repeats
    return out


def evaluate(rows, preds, seed=1):
    y, w = np.array([r["y"] for r in rows]), np.array([r["n"] / (r["n"] + 6) for r in rows])
    se = {k: w * (y - p) ** 2 for k, p in preds.items()}
    base = se["no attributes"]
    boot = np.random.default_rng(seed).integers(0, len(rows), (2000, len(rows)))
    gain = lambda a, b: 1 - se[b].sum() / se[a].sum()
    spread = lambda a, b: np.percentile(1 - se[b][boot].sum(1) / se[a][boot].sum(1), [5, 95])
    report = {k: {"error_cut_vs_no_attributes": gain("no attributes", k),
                  "range90": spread("no attributes", k).tolist()} for k in se if k != "no attributes"}
    lo, hi = spread("hand weights", "learned")
    report["learned_vs_hand"] = {"error_cut": gain("hand weights", "learned"), "range90": [lo, hi]}
    # Pass mark, fixed in advance: better than the hand weights, with 95% confidence.
    report["passed"] = bool(lo > 0)
    return report


def main():
    paths = latest_snapshots()
    rows = load(paths)
    if len(rows) < 200:
        sys.exit(f"Only {len(rows)} players have enough rated games. Import more saves first.")
    counts = {g: sum(r["group"] == g for r in rows) for g in REPRESENT}
    report = evaluate(rows, compare(rows))
    lam = choose(rows, True, np.random.default_rng(2))
    final = Model(rows, lam)
    out = {"trained_at": datetime.now().isoformat(timespec="seconds"), "careers": {p.parent.name: p.name[:10] for p in paths}, "players": len(rows),
           "by_role": counts, "strength": lam, "report": report, "active": report["passed"],
           "base": {p: round(base(final, p), 3) for p in picker.WEIGHTS if p != "GK"},
           "hand_scale": round(float(Model(rows, 1e9).beta[len(final.groups)]), 4),
           "weights": {p: dict(zip(VISIBLE, np.round(final.weights(p) * OUTFIELD, 5).tolist())) for p in picker.WEIGHTS if p != "GK"}}
    folder = DATA / "models"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "rating.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "weights"}, indent=1))


if __name__ == "__main__":
    main()
