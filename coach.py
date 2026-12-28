"""What to change before the next match, and what to work on in training. Rules, not AI: every suggestion shows its reason.

Opponents are judged on their likely best players' attributes against the league average. Their tactic isn't in the save.
"""
from datetime import datetime, timedelta
from statistics import mean, pstdev

import picker
import rest
from market import quality
from reader import parse_positions

NOTABLE = .8  # how many standard deviations from the league average counts as a strength or weakness

# (positions, how many players, attributes, weak or strong, what to do, who)
READS = [
    (("DC",), 2, ("pace", "acceleration"), "weak", "Play balls in behind and pass into space", "Their centre-backs are slow"),
    (("DC",), 2, ("jumping_reach", "heading"), "weak", "Get crosses into the box early", "Their centre-backs are poor in the air"),
    (("DC",), 2, ("jumping_reach", "heading"), "strong", "Keep crosses low or work the ball into the box", "Their centre-backs are strong in the air"),
    (("DC", "GK"), 3, ("composure", "first_touch", "passing"), "weak", "Press their defence high up", "They are uneasy on the ball at the back"),
    (("DR", "WBR"), 1, ("pace", "tackling", "positioning"), "weak", "Focus attacks down your left", "Their right-back is weak"),
    (("DL", "WBL"), 1, ("pace", "tackling", "positioning"), "weak", "Focus attacks down your right", "Their left-back is weak"),
    (("STC",), 1, ("pace", "acceleration"), "strong", "Drop your defensive line a little", "Their striker is quick"),
    (("STC",), 1, ("jumping_reach", "heading"), "strong", "Stop crosses at source", "Their striker is strong in the air"),
    (("AMR", "AML", "MR", "ML"), 2, ("pace", "dribbling"), "strong", "Give your full-backs cover", "Their wingers are dangerous runners"),
    (("MC", "DM", "AMC"), 3, ("passing", "vision", "technique"), "strong", "Mark their midfield tightly", "Their midfield passes well"),
    (("MC", "DM", "AMC"), 3, ("work_rate", "stamina"), "weak", "Raise the tempo, especially after an hour", "Their midfield tires"),
]


def _unit(squad, codes, n, attrs):
    """Average of some attributes over a club's best n players in some positions."""
    pool = sorted(((max(quality(p, c) for c in codes), i) for i, p in enumerate(squad)), reverse=True)[:n]
    return mean(squad[i]["attrs"][a] for _, i in pool for a in attrs)


def _strength(squad):
    return mean(max(quality(p, c) for p in squad) for c in ("GK", "DR", "DC", "DL", "DM", "MC", "AMR", "AML", "STC"))


def _clubs(m):
    out = {}
    for r in m["rivals"]:
        out.setdefault(r["team"], []).append(r)
    return [c for c in out.values() if len(c) >= 11]


def read_opponent(players, m, limit=4):
    """-> {'level': str, 'tips': [{'change', 'why'}]} or None if we don't know their squad"""
    them, clubs = (m.get("opponent") or {}).get("players") or [], _clubs(m)
    if len(them) < 11 or len(clubs) < 5:
        return None
    found = []
    for codes, n, attrs, kind, change, why in READS:
        league = [_unit(c, codes, n, attrs) for c in clubs]
        value, sd = _unit(them, codes, n, attrs), pstdev(league) or 1
        z = (value - mean(league)) / sd * (1 if kind == "strong" else -1)
        if z >= NOTABLE:
            names = ", ".join(a.replace("_", " ") for a in attrs)
            found.append((z, {"change": change, "why": f"{why}: {names} average {value:.0f}, league average {mean(league):.0f}."
                              if round(value) != round(mean(league)) else f"{why} for this league ({names})."}))
    ours = [p for p in players if p.get("attrs") and p["senior"]]
    gap = (_strength(ours) - _strength(them)) / (pstdev([_strength(c) for c in clubs]) or 1)
    level = "stronger than them" if gap > .75 else "weaker than them" if gap < -.75 else "evenly matched"
    return {"level": level, "gap": gap, "tips": [t for _, t in sorted(found, key=lambda f: -f[0])[:limit]]}


def swaps(players, advice):
    """The suggested changes to the picked team, each with its reason. -> [{'in', 'out', 'slot', 'why', 'gain'}]"""
    by = {p["name"]: p for p in players}
    if not advice or not advice["shape_read"] or not all(p.get("attrs") for p in players):
        return []
    out, gone = [], [by[n] for n in advice["dropped"]]
    for x in advice["lineup"]:
        if not x["new"]:
            continue
        p = by[x["name"]]
        code = next(iter(parse_positions(x["slot"])))
        # Whoever leaves that position; if a regular moved across to fill it, whoever of the rest is closest to the role.
        old = next((g for g in gone if g["picked"] == x["slot"]), None) or max(gone, key=lambda g: picker.value(g, x["slot"]), default=None)
        if old is None:
            continue
        gone.remove(old)
        gain = picker.value(p, x["slot"]) - (picker.value(old, x["slot"]) if picker.available(old) else 0)
        better, fresher = quality(p, code) - quality(old, code), picker.readiness(p) - picker.readiness(old)
        why = (f"{old['name']} may be injured" if not picker.available(old) else f"{old['name'].split()[-1]} needs a rest" if rest.needs(old) and not rest.needs(p) else "suits the role better and is readier to play" if better > .2 and fresher > .02
               else "suits the role better" if better > .2 else "fitter, sharper or in better form" if fresher > .02 else "slightly better all round")
        moved = old["picked"] != x["slot"] and next((by[y["name"]] for y in advice["lineup"] if y["slot"] == old["picked"] and not y["new"] and by[y["name"]]["picked"] != y["slot"]), None)
        if moved and picker.available(old):  # two moves in one, so compare the pair of them
            gain += picker.value(old, x["slot"]) + picker.value(moved, old["picked"]) - picker.value(old, old["picked"]) - picker.value(moved, x["slot"])
            better, why = 0, f"{moved['name']} moves to {old['picked']}, and {p['name'].split()[-1]} is the best of the others at {x['slot']} ({quality(p, code):.1f} there)"
        there = f" ({quality(p, code):.1f} there, against {quality(old, code):.1f})" if better > .2 else ""
        out.append({"in": p["name"], "out": old["name"], "slot": x["slot"], "gain": round(gain, 2),
                    "close": gain < .3,
                    "why": why + there + (f". {p['name'].split()[-1]} {rest.tires(p)}, so plan to make a change after an hour" if rest.tires(p) else "")})
    return sorted(out, key=lambda s: -s["gain"])


# Individual work, in the game's terms. The age is when this kind of attribute usually stops improving (my rule of thumb).
FOCUS = {"Quickness": (("acceleration", "pace"), 24), "Agility and balance": (("agility", "balance"), 24), "Strength": (("strength", "jumping_reach"), 25),
         "Endurance": (("stamina", "work_rate"), 28), "Defensive positioning": (("marking", "positioning", "tackling"), 31),
         "Attacking movement": (("off_the_ball", "anticipation"), 31), "Shooting": (("finishing", "composure"), 31),
         "Passing": (("passing", "vision"), 31), "Ball control": (("first_touch", "technique", "dribbling"), 31),
         "Crossing": (("crossing",), 31), "Aerial": (("heading", "jumping_reach"), 28)}

BACKS = {"DC", "DR", "DL", "WBR", "WBL", "DM"}
UNFIT = {"Crossing": {"DC", "DM", "MC", "STC"}, "Attacking movement": BACKS, "Shooting": BACKS, "Defensive positioning": {"STC", "AMC", "AMR", "AML"}}  # work that makes no sense in a position


def focus(players, m, lineup=(), limit=6):
    """The kind of individual training that should help each player's match rating most."""
    slots, out = {x["name"]: next(iter(parse_positions(x["slot"]))) for x in lineup}, []
    typical = {}
    for r in m["rivals"]:
        for c in parse_positions(r["position"]) & picker.WEIGHTS.keys():
            typical.setdefault(c, []).append(r["attrs"])
    for p in players:
        if not p.get("attrs") or not p["senior"] or p["on_loan"]:
            continue
        code = slots.get(p["name"]) or picker.best_role(p)[0]
        if code in (None, "GK") or len(typical.get(code, ())) < 10:
            continue
        w = (picker.LEARNED or {}).get("weights", {}).get(code) or picker.WEIGHTS[code]
        total = sum(v for v in w.values() if v > 0)
        best = None
        for name, (attrs, until) in FOCUS.items():
            if p["age"] > until or code in UNFIT.get(name, ()):
                continue
            # Only real weaknesses count: at least half a point below the league. Each matters as much as the attribute's weight.
            gaps = {a: g if (g := mean(t[a] for t in typical[code]) - p["attrs"][a]) >= .5 else 0 for a in attrs}
            worth = sum(max(w.get(a, 0), 0) / total * max(g, 0) for a, g in gaps.items())
            if best is None or worth > best[0]:
                best = (worth, name, [a for a in attrs if gaps[a] > 0])
        if best and best[0] >= .03:
            out.append({"name": p["name"], "age": p["age"], "focus": best[1], "starter": p["name"] in slots, "worth": best[0],
                        "why": ", ".join(f"{a.replace('_', ' ')} {p['attrs'][a]} (league {mean(t[a] for t in typical[code]):.0f})" for a in best[2])})
    return sorted(out, key=lambda f: (-f["starter"], -f["worth"]))[:limit]


def _place(session, days, games, taken):
    """The best day and slot for an extra session. days: coming days, in order. games: match dates. taken: days already given one.
    Never on a match day, the day after one or the day before one. -> (day, slot index, what it replaces) or None"""
    hard, options = session.startswith("Pressing"), []
    for n, d in enumerate(days):
        on = datetime.strptime(d["date"], "%d %b %Y")
        ahead = min(((g - on).days for g in games if g >= on), default=9)
        if ahead < 2 or on - timedelta(days=1) in games or d["date"] in taken or session in d["sessions"] or hard and any("Pressing" in s for s in d["sessions"]):
            continue
        for i, s in enumerate(d["sessions"][:3]):
            if s not in ("Rest", "Other"):
                continue  # never at the expense of a session we know is useful
            # A rest slot costs nothing you had planned. Hard work close to a match costs more, whatever it replaces.
            options.append(((n >= 7, (s == "Other") + (3 if hard and ahead < 3 else 0) + (1 if s == "Other" and ahead < 3 else 0), -ahead if hard else 0, n, -i), d, i, s))
    return min(options, key=lambda o: o[0])[1:] if options else None


def _where(day, i):
    on = datetime.strptime(day["date"], "%d %b %Y")
    return f"{on:%a} {on.day} {on:%b}, Session {i + 1}"


def sessions(matches, detail, game_date):
    """Changes to the team's coming training weeks, from what recent matches showed. -> [{'key', 'change', 'why'}]
    Each names a date and a session, numbered top to bottom as on FM27's Training screen."""
    ms, when = matches[:6], lambda s: datetime.strptime(s, "%d %b %Y")
    coming = [d for w in detail.get("training", []) for d in w["days"] if not game_date or when(d["date"]) >= when(game_date)][:14]
    days = coming[:7]
    games = {when(d["date"]) for d in coming if "Match" in d["sessions"]} | {when(f["date"]) for f in detail.get("fixtures", [])}
    later, taken = [d for d in coming if d["date"] != game_date], set()  # today's sessions may already be under way
    planned = [s for d in days for s in d["sessions"]]
    if not planned:
        return []

    def avg(stat, side=0):
        v = [m["stats"][stat][side] for m in ms if m["stats"].get(stat) and m["stats"][stat][side] is not None]
        return mean(v) if v else None

    out, n = [], len(ms)
    over = f"over your last {n} match{'es' if n != 1 else ''}"

    def add(session, why, enough=2):
        have = planned.count(session)
        if have < enough:
            change, spot = f"Add {'another' if have else 'a'} “{session}” session", _place(session, later, games, taken)
            if spot:
                day, i, was = spot
                taken.add(day["date"])
                how = " It takes the place of Rest." if was == "Rest" else " It replaces a session the save doesn't name, so check it isn't one you need."
            else:
                how = " There's no good day for it in your next two weeks, so leave it if the matches keep coming."
            out.append({"key": change, "change": change + (f": {_where(day, i)}" if spot else ""),
                        "why": why + f" You have {have or 'none'} planned in the next 7 days." + how})

    xg, passes, oppda, shots = avg("xg"), avg("passes"), avg("oppda"), avg("shots")
    if xg is not None and xg < 1.1:
        add("Chance creation", f"You're creating {xg:.1f} xG a game {over}.")
    if passes is not None and passes < 75:
        add("Passing style", f"You complete {passes:.0f}% of passes {over}.")
    if oppda is not None and oppda > 15:
        add("Pressing intensity", f"Opponents make {oppda:.0f} passes for each of your defensive actions {over}.")
    press = planned.count("Pressing intensity") + planned.count("Pressing trap")
    if press >= 3 and not any("Pressing" in o["change"] for o in out):
        instead = "Chance creation" if xg is not None and xg < 1.5 else "Recovery"
        # Take out the one closest to a match.
        ahead = lambda d: min(((g - when(d["date"])).days for g in games if g >= when(d["date"])), default=9)
        day, i = min(((d, i) for d in days for i, s in enumerate(d["sessions"]) if s.startswith("Pressing")), key=lambda t: (t[0]["date"] == game_date, ahead(t[0]), -t[1]))
        out.append({"key": f"Swap one pressing session for “{instead}”", "change": f"Swap “{day['sessions'][i]}” for “{instead}”: {_where(day, i)}", "why": f"{press} pressing sessions in 7 days is hard on legs"
                    + (f", and you're creating {xg:.1f} xG a game." if instead == "Chance creation" else ".")})
    return out


def progress(players, before):
    """How attributes have moved since an earlier save. -> [{name, age, up: [...], down: [...], net, stalled}], biggest movers first"""
    out = []
    for p in players:
        old = before.get(p.get("uid"))
        if not old or not p.get("attrs"):
            continue
        moved = {a: v - old[a] for a, v in p["attrs"].items() if a in old and v != old[a]}
        text = lambda sign: [f"{a.replace('_', ' ')} {old[a]} to {p['attrs'][a]}" for a, d in sorted(moved.items(), key=lambda t: -abs(t[1])) if d * sign > 0]
        out.append({"name": p["name"], "age": p["age"], "up": text(1), "down": text(-1), "net": sum(moved.values()),
                    "stalled": p["age"] <= 23 and not any(d > 0 for d in moved.values())})
    return sorted(out, key=lambda x: -x["net"])
