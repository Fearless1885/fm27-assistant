"""Picks an XI and raises alerts from a list of players. No AI: every suggestion has a traceable reason."""
import json
import re
from datetime import datetime

import numpy as np

from analysis import form, form_factor
from reader import parse_positions

DEFAULT_SHAPE = ["GK", "D (R)", "D (C)", "D (C)", "D (L)", "DM", "DM", "AM (R)", "AM (C)", "AM (L)", "ST (C)"]
ORDER = ["GK", "D (R)", "D (C)", "D (L)", "WB (R)", "WB (L)", "DM", "M (R)", "M (C)", "M (L)", "AM (R)", "AM (C)", "AM (L)", "ST (C)"]
SLOT = {re.sub(r"[ ()]", "", s): s for s in ORDER} | {"STC": "ST (C)"}  # DR -> D (R)
UNAVAILABLE = {"Inj", "Sus", "Int", "Ill", "Ine"}
# How well a natural in one position covers another (my estimates; tune them as match data builds up).
COVER = {}
for a, b, v in [("DR", "WBR", .9), ("DL", "WBL", .9), ("DM", "MC", .85), ("MC", "AMC", .8), ("MR", "AMR", .9),
                ("ML", "AML", .9), ("AMR", "AML", .8), ("MR", "ML", .8), ("WBR", "MR", .75), ("WBL", "ML", .75),
                ("WBR", "AMR", .6), ("WBL", "AML", .6), ("STC", "AMC", .7), ("DR", "DL", .7), ("DM", "DC", .65),
                ("DR", "DC", .6), ("DL", "DC", .6), ("STC", "AMR", .6), ("STC", "AML", .6), ("AMC", "AMR", .65),
                ("AMC", "AML", .65)]:
    COVER[a, b] = COVER[b, a] = v

# Which visible attributes matter for each position (my weights; the trained model should replace these).
_WIDE = dict(acceleration=3, pace=3, dribbling=3, crossing=2.5, technique=2, first_touch=2, off_the_ball=2, passing=1.5,
             work_rate=1.5, stamina=1.5, agility=1.5, decisions=1.5, finishing=1, flair=1)
_BACK = dict(tackling=2.5, marking=2, positioning=2.5, crossing=2, pace=2.5, acceleration=2.5, stamina=2.5, work_rate=2,
             teamwork=1.5, anticipation=1.5, concentration=1.5, decisions=1.5, passing=1, technique=1, dribbling=1)
WEIGHTS = {
    "GK": dict(reflexes=3, handling=3, positioning=3, agility=3, one_on_ones=2, aerial_reach=2, command_of_area=2,
               concentration=2, decisions=2, communication=1, anticipation=1, kicking=1),
    "DC": dict(tackling=3, marking=3, positioning=3, jumping_reach=3, heading=2.5, strength=2.5, anticipation=2,
               concentration=2, decisions=2, pace=2, composure=1.5, acceleration=1.5, bravery=1),
    "DR": _BACK, "DL": _BACK, "WBR": _BACK | {"crossing": 3, "dribbling": 2}, "WBL": _BACK | {"crossing": 3, "dribbling": 2},
    "DM": dict(tackling=3, positioning=3, decisions=2.5, anticipation=2, passing=2, work_rate=2, stamina=2, teamwork=2,
               concentration=2, composure=1.5, first_touch=1.5, strength=1.5, marking=1.5, pace=1),
    "MC": dict(passing=3, decisions=3, first_touch=2, technique=2, vision=2, teamwork=2, work_rate=2, stamina=2, composure=2,
               tackling=1.5, anticipation=1.5, off_the_ball=1, pace=1, acceleration=1),
    "MR": _WIDE, "ML": _WIDE, "AMR": _WIDE, "AML": _WIDE,
    "AMC": dict(passing=2.5, technique=2.5, first_touch=2.5, vision=2.5, decisions=2.5, off_the_ball=2, composure=2,
                dribbling=2, anticipation=1.5, acceleration=1.5, finishing=1.5, flair=1.5, long_shots=1),
    "STC": dict(finishing=3, off_the_ball=3, composure=2.5, anticipation=2.5, acceleration=2.5, pace=2.5, first_touch=2,
                heading=1.5, strength=1.5, technique=1.5, dribbling=1.5, decisions=1.5, jumping_reach=1)}

CHOSEN = None  # a formation from the builder, used instead of the one picked in FM27
LEARNED = None  # what train.py found, when it beats the weights above


def use_model(path):
    """Load the trained model if there is one and it passed its test. -> its details or None"""
    global LEARNED
    LEARNED = None
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
        if m["active"]:
            m["scale"] = sum(sum(w.values()) for w in m["weights"].values()) / len(m["weights"])
            LEARNED = m if m["scale"] > 0 else None
    except (OSError, ValueError, KeyError):
        pass
    return LEARNED


def role_rating(p, code):
    """How well the visible attributes suit a position, roughly 1 to 20."""
    if LEARNED and code in LEARNED["weights"]:
        return 10 + sum(v * (p["attrs"][k] - 10) for k, v in LEARNED["weights"][code].items()) / LEARNED["scale"]
    return hand_rating(p, code)


def hand_rating(p, code):
    w = WEIGHTS[code]
    return sum(p["attrs"][k] * v for k, v in w.items()) / sum(w.values())


def best_role(p, shape=()):
    """The position he is most comfortable in, and his rating there. Ties go to one your formation uses, then the higher rating."""
    used = {c for s in shape for c in parse_positions(s)}
    know = p.get("familiarity") or {}
    code = max(parse_positions(p["position"]) & WEIGHTS.keys(), default=None,
               key=lambda c: (know.get(c, 0), c in used, role_rating(p, c)))
    return (code, role_rating(p, code)) if code else (None, None)


def league_levels(rivals):
    """Average rating of the league's recognised players in each position."""
    seen = {}
    for r in rivals:
        for c in WEIGHTS:
            if r["familiarity"].get(c, 0) >= 18:
                seen.setdefault(c, []).append(role_rating(r, c))
    return {c: sum(v) / len(v) for c, v in seen.items() if len(v) >= 5}


def retrain(p, shape=(), levels=None):
    """The new position his attributes suit best, judged against the league's players there, or None.
    Only positions your formation uses, that he doesn't already play, and that are close enough to learn."""
    home, now = best_role(p, shape)
    know = p.get("familiarity")
    if home in (None, "GK") or not know:
        return None
    used = {c for s in shape for c in parse_positions(s)} or set(WEIGHTS)
    edge = lambda c: role_rating(p, c) - (levels or {}).get(c, 0)
    options = [c for c in used - {"GK", home} if know[c] < 18 and (know[c] >= 8 or COVER.get((home, c), 0) >= .6)
               and (not levels or c in levels)]
    if not options:
        return None
    code = max(options, key=lambda c: (round(edge(c), 2), know[c]))
    f = know[code]
    return {"code": code, "rating": role_rating(p, code), "level": (levels or {}).get(code), "familiarity": f, "home": home,
            "gain": edge(code) - edge(home) if not levels or home in levels else 0.0,
            "effort": "nearly there" if f >= 15 else "some experience" if f >= 10 else "from scratch"}


def value(p, slot):
    """How good a player is in a slot right now: quality there, position familiarity, and readiness."""
    if p.get("attrs"):
        return role_rating(p, next(iter(parse_positions(slot)))) * fit(p, slot) * readiness(p)
    return rating(p) * fit(p, slot)


def fit(player, slot):
    want = next(iter(parse_positions(slot)))
    if player.get("familiarity"):
        return familiar(player, want)
    have = parse_positions(player["position"])
    if want in have:
        return 1.0
    if want == "GK" or "GK" in have:
        return .02
    return max([COVER.get((h, want), .3) for h in have], default=.3)


def familiar(p, code):
    return float(np.interp(p["familiarity"][code], [1, 10, 15, 18, 20], [.4, .7, .9, .98, 1]))


def available(p):
    return p["badge"] not in UNAVAILABLE and p["con"] != 0 and not p.get("hurt")


def rating(p):
    """Current ability in stars, adjusted for readiness and recent match ratings. White stars are unconfirmed, so count for little."""
    return ((p["ability"] or 0) + .3 * (p["ability_maybe"] or 0)) * readiness(p)


def readiness(p):
    con = 1 if p["con"] is None else p["con"]
    con = float(np.interp(con, [.25, .5, .8], [.82, .95, 1]))
    sharp = .9 + .1 * (.5 if p["shp"] is None else p["shp"])
    tired = 1 if p["fatigue"] is None else float(np.interp(p["fatigue"], [0, .5], [.8, 1]))  # 0: FM27 says he needs a rest
    morale = .95 + .05 * (.5 if p["mor"] is None else p["mor"])
    return con * sharp * tired * morale * form_factor(p.get("form"))


def pick_xi(players, shape):
    """Best total over the whole team, so a versatile player isn't wasted. -> [(slot, player, score)]"""
    pool = [p for p in players if available(p)]
    n = len(shape)
    if len(pool) < n:
        raise ValueError(f"Only {len(pool)} available players were read, and {n} are needed.")
    full = 1 << n
    best = np.full(full, -1e9)
    best[0] = 0
    masks, history = np.arange(full), []
    for p in pool:
        new, choice = best.copy(), np.full(full, -1)
        for j, slot in enumerate(shape):
            v = value(p, slot)
            has = masks[(masks >> j) & 1 == 1]
            cand = best[has ^ (1 << j)] + v
            better = cand > new[has]
            new[has[better]], choice[has[better]] = cand[better], j
        best = new
        history.append(choice)
    out, mask = [None] * n, full - 1
    for p, choice in zip(reversed(pool), reversed(history)):
        j = choice[mask]
        if j >= 0:
            out[j] = (shape[j], p, round(value(p, shape[j]), 2))
            mask ^= 1 << int(j)
    return out


def shape_from(players):
    """The formation to work from. -> (shape, whether it is known rather than assumed)"""
    return (list(CHOSEN), True) if CHOSEN else shape_saved(players)


def started(players):
    """The names picked to start in FM27, or none if the team couldn't be read in full."""
    return {p["name"] for p in players if p["picked"] and not re.match(r"S\d", p["picked"])} if shape_saved(players)[1] else set()


def shape_saved(players):
    """The formation you have picked now, or 4-2-3-1 if it couldn't be read in full."""
    got = [p["picked"] for p in players if p["picked"] and not re.match(r"S\d", p["picked"])]
    got.sort(key=lambda s: ORDER.index(s) if s in ORDER else 99)
    return (got, True) if len(got) == 11 and got.count("GK") == 1 else (DEFAULT_SHAPE, False)


def _notes(p):
    out = []
    if p["con"] is not None and p["con"] < .8:
        out.append("not fully fit")
    if p["shp"] is not None and p["shp"] < .45:
        out.append("short of match sharpness")
    if p["fatigue"] is not None and p["fatigue"] < .5:
        out.append("in need of a rest" if p.get("rest_until") else "fatigued")
    if p["mor"] is not None and p["mor"] < .38:
        out.append("low morale")
    if p["ability_maybe"]:
        out.append("ability not fully known")
    if p.get("form"):
        out.append(f"averaging {p['form'][0]:.1f} in {p['form'][1]} match{'es' if p['form'][1] > 1 else ''}")
    return out


def training_review(players, detail):
    """Checks on the training plan and who needs rest or minutes. -> [str]"""
    out, days = [], [d for w in detail.get("training", []) for d in w["days"]]
    when = lambda s: datetime.strptime(s, "%d %b %Y")
    for today, after in zip(days, days[1:]):
        if "Match" in today["sessions"] and (when(after["date"]) - when(today["date"])).days == 1 \
                and not {"Rest", "Recovery"} & set(after["sessions"]):
            out.append(f"No rest or recovery on {after['date']}, the day after a match.")
    for w in detail.get("training", []):
        games = sum("Match" in d["sessions"] for d in w["days"])
        if games >= 3:
            out.append(f"{games} matches in the week of {w['start']}. Rotate the team and keep sessions light.")
    pool = [p for p in players if p.get("attrs") and p["senior"] and not p["hurt"]]
    tired = [p["name"] for p in pool if p["condition"] < 8000]
    marked = [p["name"] for p in pool if p.get("rest_until")]
    if marked:
        out.append("Rest " + ", ".join(marked) + ": leave them out or take them off after an hour, and lighten their training in FM27.")
    rusty = [p["name"] for p in pool if p["sharpness"] < 7000 and p["condition"] >= 8000]
    if tired:
        out.append("Rest before the next match: " + ", ".join(tired) + " (condition under 80%).")
    if rusty:
        out.append("Need match minutes: " + ", ".join(rusty) + " (sharpness under 70%).")
    return out


def advise(players, game_date=None, previous=None, matches=(), barred=()):
    """barred: names who may not play in the next match"""
    rated = form(matches)
    for p in players:
        p["form"] = rated.get(p["name"])
    shape, read_shape = shape_from(players)
    xi = pick_xi([p for p in players if p["name"] not in barred], shape)
    names = {p["name"] for _, p, _ in xi}
    current = started(players)
    lineup = [{"slot": s, "name": p["name"], "score": v, "natural": fit(p, s) >= .9, "new": bool(current) and p["name"] not in current,
               "notes": _notes(p) + ([] if fit(p, s) >= .9 else [f"listed as {p['position']}"])} for s, p, v in xi]
    dropped = [n for n in current if n not in names]

    alerts = []
    for p in players:
        if not available(p):
            alerts.append(f"{p['name']} picked up an injury on {p['hurt']}. The save doesn't show who has recovered, so check in FM27"
                          if p.get("hurt") else f"{p['name']} is unavailable ({p['badge'] or 'injured'})")
        elif p["name"] in names:
            low = [n for n in _notes(p) if n != "ability not fully known" and not n.startswith("averaging")]
            if low:
                alerts.append(f"{p['name']} is in the XI but {' and '.join(low)}")
        if game_date and p["expires"]:
            try:
                days = (datetime.strptime(p["expires"], "%d/%m/%Y") - datetime.strptime(game_date, "%d %b %Y")).days
                if 0 <= days <= 200:
                    alerts.append(f"{p['name']}'s contract ends in {days} day{'s' if days != 1 else ''}")
            except ValueError:
                pass
    changes = []
    old = {p["name"]: p for p in previous or []}
    for p in players:
        o = old.get(p["name"])
        if not o:
            continue
        for k, label in (("ability", "ability"), ("con", "condition"), ("shp", "sharpness"), ("mor", "morale")):
            a, b = o.get(k), p.get(k)
            if a is not None and b is not None and abs(b - a) >= (.5 if k == "ability" else .15):
                changes.append(f"{p['name']}: {label} {'up' if b > a else 'down'}")
    return {"lineup": lineup, "dropped": dropped, "alerts": alerts, "changes": changes, "shape_read": read_shape}
