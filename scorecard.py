"""Records what the assistant expects before each match, then checks it against the real match ratings.

Rules, fixed before any results were looked at:
- A match is judged on the last prediction recorded from a save made before it (at most MAX_AGE days earlier).
- Only competitive matches count, and only when the prediction was stored before the result was known to the app.
- No verdict before MIN_MATCHES matches. Then the prediction must beat the simple guess in 95% of resamples.
- Goalkeepers are left out (there is no trained model for them), and so are appearances under MIN_MINUTES.
"""
import json
from datetime import datetime
from statistics import mean

import numpy as np

import picker
from analysis import form, is_friendly
from reader import parse_positions

MIN_MATCHES, MIN_MINUTES, MAX_AGE = 10, 20, 31
OUTFIELD = [c for c in picker.WEIGHTS if c != "GK"]
METHODS = {"assistant": "Assistant", "hand": "Hand-set weights", "form": "Recent form only", "position": "Average for the position"}


def when(s):
    return datetime.strptime(s, "%d %b %Y")


def predict(players, matches, model):
    """Expected match rating for every outfield position. -> {name: {code: {method: rating}}}"""
    rated = form(matches)
    players = [p | {"form": rated.get(p["name"])} for p in players]
    squad = [p for p in players if p["senior"] and parse_positions(p["position"]) != {"GK"}] or players
    typical = {"attrs": {a: mean(p["attrs"][a] for p in squad) for a in squad[0]["attrs"]}}
    ready = mean(map(picker.readiness, squad))
    team = mean(v[0] for v in rated.values()) if rated else 0
    out = {}
    for p in players:
        if parse_positions(p["position"]) == {"GK"}:
            continue
        out[p["name"]] = {}
        for code in OUTFIELD:
            base, suits = model["base"][code], picker.familiar(p, code) * picker.readiness(p)
            f = p["form"]
            out[p["name"]][code] = {k: round(v, 3) for k, v in {
                "assistant": base + model["scale"] * (picker.role_rating(p, code) * suits - picker.role_rating(typical, code) * ready),
                "hand": base + model["hand_scale"] * (picker.hand_rating(p, code) * suits - picker.hand_rating(typical, code) * ready),
                "form": base + ((f[0] - team) * f[2] / (f[2] + 4) if f else 0),
                "position": base}.items()}
    return out


def record(store, model_path):
    """Store predictions from the latest save. Safe to call again: the same save replaces its own entry."""
    try:
        m = json.loads(model_path.read_text(encoding="utf-8"))
        model = {"base": m["base"], "hand_scale": m["hand_scale"], "scale": picker.LEARNED["scale"] if picker.LEARNED else m["hand_scale"]}
    except (OSError, ValueError, KeyError):
        return False
    career, date, players, detail = store.latest_save()
    if not players:
        return False
    ms = [x for x in store.matches() if x["date"]]
    to_come = {f["date"] for f in detail["fixtures"]}
    played = detail.get("played", [x["date"] for x in ms if when(x["date"]) <= when(date) and x["date"] not in to_come])
    before = [x for x in ms if x["date"] in played]
    try:
        lineup = {x["name"]: x["slot"] for x in picker.advise([dict(p) for p in players], date, None, before)["lineup"]}
    except ValueError:
        lineup = {}
    store.add_prediction(career, date, sorted(played), sorted(x["date"] for x in ms if x["date"] not in played), {
        "model": m["trained_at"] if picker.LEARNED else "hand-set weights", "lineup": lineup,
        "picked": {p["name"]: p["picked"] for p in players}, "ratings": predict(players, before, model)})
    return True


def _choose(match, predictions):
    ok = [p for p in predictions if match["date"] not in p["played"] and 0 <= (when(match["date"]) - when(p["date"])).days <= MAX_AGE]
    return max(ok, key=lambda p: (match["date"] not in p["known"], when(p["date"]), p["id"]), default=None)


def _position(r, p):
    """Where he played, or failing that where he was picked, suggested or expected to be best."""
    for slot in (r.get("position"), p["picked"].get(r["name"]), p["lineup"].get(r["name"])):
        code = next(iter(parse_positions(slot or "") & picker.WEIGHTS.keys()), None)
        if code:
            return code
    options = p["ratings"].get(r["name"])
    return max(options, key=lambda c: options[c]["assistant"]) if options else None


def _order(rows, k):
    """How often the player expected to do better did. A tie in the prediction scores half."""
    got = [.5 if a[k] == b[k] else float((a[k] > b[k]) == (a["actual"] > b["actual"]))
           for i, a in enumerate(rows) for b in rows[i + 1:] if a["actual"] != b["actual"]]
    return mean(got) if got else None


def _miss(rows, k):
    """Average error, after allowing for how well the whole team did that day."""
    d = [r[k] - r["actual"] for r in rows]
    return mean(abs(x - mean(d)) for x in d)


def score_match(match, predictions):
    p = _choose(match, predictions)
    if not p:
        return None
    rows = []
    for r in match["ratings"]:
        code = _position(r, p)
        if code in (None, "GK") or r["name"] not in p["ratings"] or (r.get("minutes") is not None and r["minutes"] < MIN_MINUTES):
            continue
        rows.append({"name": r["name"], "code": code, "actual": r["rating"], "started": r.get("started"),
                     "suggested": r["name"] in p["lineup"], **p["ratings"][r["name"]][code]})
    order = {k: _order(rows, k) for k in METHODS} if len(rows) >= 5 else {}
    if not order or None in order.values():
        return None
    late = match["date"] in p["known"]
    ours, others = ([r["actual"] - r["position"] for r in rows if r["started"] and r["suggested"] == s] for s in (True, False))
    return {"date": match["date"], "opponent": match["opponent"], "score": match["score"], "friendly": is_friendly(match), "late": late,
            "counts": not late and not is_friendly(match), "made": p["date"], "rows": rows, "order": order,
            "miss": {k: _miss(rows, k) for k in METHODS}, "picks": mean(ours) - mean(others) if ours and others else None}


def summary(matches, predictions):
    """matches newest first. -> {'matches': scored matches, 'n': how many count, 'order', 'miss', 'picks', 'verdict'}"""
    scored = [s for s in (score_match(m, predictions) for m in matches if m["date"]) if s]
    use = [s for s in scored if s["counts"]]
    out = {"matches": scored, "n": len(use), "order": None, "miss": None, "picks": None}
    if use:
        out |= {k: {m: mean(s[k][m] for s in use) for m in METHODS} for k in ("order", "miss")}
        picks = [s["picks"] for s in use if s["picks"] is not None]
        out["picks"] = (mean(picks), len(picks)) if picks else None
    if len(use) < MIN_MATCHES:
        out["verdict"] = f"Too early to judge: {len(use)} of {MIN_MATCHES} competitive matches scored."
        return out
    gain = np.array([s["order"]["assistant"] - s["order"]["position"] for s in use])
    lo, hi = np.percentile(gain[np.random.default_rng(0).integers(0, len(gain), (4000, len(gain)))].mean(1), [5, 95])
    out["verdict"] = ("The assistant is predicting better than a simple guess from position." if lo > 0 else
                      "The assistant is predicting worse than a simple guess from position. Don't rely on its picks." if hi < 0 else
                      "No clear difference yet between the assistant and a simple guess from position.")
    return out
