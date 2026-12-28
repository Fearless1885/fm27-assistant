"""Who to put on the bench, and which changes to make as a match unfolds. Fixed rules on ratings, positions and stamina."""
import re

import market
import picker
import rest as resting
from reader import parse_positions
from ui import grid, head, muted, note

BENCH = 7  # when the save doesn't show how many you name
MOST = 3  # changes to plan for. The save doesn't say how many a competition allows
KNOWS, CLOSE = .9, 2  # familiarity needed to come on in a position, and rating points below the starter that still make sense
LEGS = .93  # what a starter is worth late on, against someone fresh. A guess
FRONT, MIDDLE = {"AMR", "AML", "AMC", "STC", "MR", "ML"}, ("DM", "MC")


def _code(slot):
    return next(iter(parse_positions(slot)))


def size(players):
    """How many substitutes you name, going by the bench you have now."""
    n = sum(bool(re.match(r"S\d", p["picked"] or "")) for p in players)
    return n if n >= 5 else BENCH


def bench(xi, pool, wanted, n):
    """wanted first (they are due minutes), then whoever adds most cover. xi: [(slot, player)]"""
    slots = [s for s, _ in xi]
    got = []
    best = dict.fromkeys(slots, 0.)

    def add(p):
        got.append(p)
        for s in best:
            best[s] = max(best[s], picker.value(p, s))
    keepers = [p for p in pool if picker.fit(p, "GK") >= KNOWS]
    if keepers:
        add(max(keepers, key=lambda p: picker.value(p, "GK")))
    for p in pool:
        if p["name"] in wanted and p not in got and len(got) < n:
            add(p)
    while len(got) < n:
        rest = [p for p in pool if p not in got and p not in keepers]
        if not rest:
            break
        add(max(rest, key=lambda p: (sum(max(0, picker.value(p, s) - best[s]) for s in slots), max(picker.value(p, s) for s in slots))))
    return got


def plan(xi, players, minutes=(), levels=None):
    """-> {bench: [{name, covers}], hour, chase, hold: [{on, off, slot, extra}], gaps: [slot]} or None. minutes: [{on, off, slot}] due from the rotation plan.
    xi: [(slot, player)]. players: everyone who may play, the XI included"""
    if any(not p.get("attrs") for _, p in xi):
        return None
    names = {p["name"] for _, p in xi}
    pool = [p for p in players if p["name"] not in names and p.get("attrs") and picker.available(p)]
    hour = [m for m in minutes if m["off"] in names and m["on"] not in names]
    hour = (resting.early(xi, pool, {n for m in hour for n in (m["on"], m["off"])}) + hour)[:MOST]
    got = bench(xi, pool, {m["on"] for m in hour}, size(players))
    if not got:
        return None
    here = {p["name"] for p in got}
    hour = [m for m in hour if m["on"] in here]
    edge = lambda p, c: market.quality(p, c) - (levels or {}).get(c, 0)
    outfield = [p for p in got if picker.fit(p, "GK") < KNOWS]
    codes = [_code(s) for s, _ in xi]

    def straight(slots, on, off):
        """The like-for-like change that helps most. -> dict or None"""
        options = [(market.quality(b, _code(s)) - LEGS * market.quality(p, _code(s)), {"on": b["name"], "off": p["name"], "slot": s, "extra": False})
                   for s, p in slots if p["name"] not in off for b in outfield if b["name"] not in on and picker.fit(b, s) >= KNOWS]
        top = max(options, key=lambda o: o[0], default=None)
        return top[1] if top and top[0] > LEGS - CLOSE else None

    def extra(into, out_of, on, off):
        """One more player in a part of the pitch, at the expense of another."""
        coming = [(edge(b, c), b, c) for b in outfield if b["name"] not in on for c in into if codes.count(c) < 3 and picker.fit(b, picker.SLOT[c]) >= KNOWS]
        going = [(edge(p, _code(s)), p) for s, p in xi if _code(s) in out_of and p["name"] not in off]
        if not coming or not going:
            return None
        _, b, c = max(coming, key=lambda t: t[0])
        return {"on": b["name"], "off": min(going, key=lambda t: t[0])[1]["name"], "slot": picker.SLOT[c], "extra": True}

    def script(*steps):
        out = []
        for step in steps:
            x = step({m["on"] for m in out}, {m["off"] for m in out})
            if x:
                out.append(x)
        return out
    front = [(s, p) for s, p in xi if _code(s) in FRONT]
    spare = [c for c in ("DM", "MC") if c in codes and sum(codes.count(m) for m in MIDDLE) >= 2] or (["DC"] if codes.count("DC") >= 3 else [])
    ahead = [c for c in ("AMC",) if c in codes] or (["STC"] if codes.count("STC") >= 2 else [c for c in ("AMR", "AML", "MR", "ML") if c in codes])
    chase = script(lambda on, off: extra(("STC",), spare, on, off), lambda on, off: straight(front, on, off))
    hold = script(lambda on, off: extra(("DM", "DC"), ahead, on, off),
                  lambda on, off: straight(sorted((x for x in xi if _code(x[0]) != "GK"), key=lambda x: x[1]["attrs"].get("stamina", 11))[:4], on, off))
    covers = {p["name"]: [] for p in got}
    gaps = []
    for s in dict.fromkeys(s for s, _ in xi):
        able = [p for p in got if picker.fit(p, s) >= market.KNOWS]
        if able:
            covers[max(able, key=lambda p: picker.value(p, s))["name"]].append(s)
        else:
            gaps.append(s)
    now = {p["name"] for p in players if re.match(r"S\d", p["picked"] or "")}
    return {"bench": [{"name": n, "covers": c} for n, c in covers.items()], "hour": hour, "chase": chase, "hold": hold, "gaps": gaps,
            "add": [n for n in here if now and n not in now]}


def section(p, who):
    """The Substitutes part of the Next match page. who(name): his name as a link"""
    if not p:
        return []

    def change(m):
        return f"{who(m['on'])} for {who(m['off'])}, " + (f"as an extra {m['slot']}" if m["extra"] else m["slot"]) + (". " + muted(f"{m['off'].split()[-1]} {m['why']}") if m.get("why") else "")
    lines = lambda ms, nothing: "<span>" + ("<br>".join(change(m | {"extra": m.get("extra", False)}) for m in ms) or nothing) + "</span>"
    named = "<br>".join(who(b["name"]) + ("&nbsp;&nbsp;" + muted("covers " + ", ".join(b["covers"])) if b["covers"] else "") for b in p["bench"])
    rows = [(muted("Bench"), f"<span>{named}</span>"),
            (muted("After an hour"), lines(p["hour"], "Nobody needs minutes. Change whoever tires.")),
            (muted("Need a goal"), lines(p["chase"], "Nobody on the bench would add much.")),
            (muted("Protect a lead"), lines(p["hold"], "Nobody on the bench would add much."))]
    if p["gaps"]:
        rows.append((muted("No cover"), ", ".join(p["gaps"])))
    out = [head("Substitutes", "one plan or another, not all of them"), grid(rows, None, (), (105, None))]
    if p["add"]:
        out.append(note("Not on your bench in FM27 now: " + ", ".join(sorted(p["add"])) + "."))
    return out
