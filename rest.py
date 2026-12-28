"""Who needs a rest and who can't last a full match. FM27's own "Rst" tag isn't found in the save, so it comes from a scan or from the user."""
from datetime import datetime

import market
import picker
from match import same_player
from reader import BADGES, parse_positions

LOW = 8  # stamina. Players at or under this seldom have the legs for 90 minutes. A rule of thumb
FOR = 10  # in-game days a rest lasts, unless ended sooner
OFF = 2  # early changes to plan for tired legs, leaving one for the match itself
CLOSE = 3  # rating points below the starter that are still worth it to spare his legs
MEDIUM = -72  # the save's fatigue number from which FM27 shows Medium instead of Light, going by one squad: -69 was Medium and -76 Light


def needs(p):
    """Tagged as needing a rest."""
    return p.get("fatigue") is not None and p["fatigue"] < .5


def tires(p):
    """Why a player shouldn't play the full 90 minutes, or '' if there is no reason."""
    if not p.get("attrs") or p["position"] == "GK":
        return ""
    return "needs rest" if needs(p) else f"has only {p['attrs']['stamina']} stamina" if p["attrs"].get("stamina", 11) <= LOW else ""


def early(xi, pool, taken=()):
    """Changes to plan for after an hour. xi: [(slot, player)]. pool: who could come on. taken: names already coming on or off. -> [{on, off, slot, why}]"""
    out, used = [], set(taken) | {p["name"] for _, p in xi}
    for slot, p in sorted((x for x in xi if tires(x[1]) and x[1]["name"] not in taken), key=lambda x: (not needs(x[1]), x[1]["attrs"].get("stamina", 11))):
        code = next(iter(parse_positions(slot)))
        able = [b for b in pool if b["name"] not in used and b.get("attrs") and picker.available(b) and not tires(b) and picker.fit(b, slot) >= .85
                and market.quality(b, code) >= market.quality(p, code) - CLOSE]
        if able and len(out) < OFF:
            on = max(able, key=lambda b: picker.value(b, slot))
            used.add(on["name"])
            out.append({"on": on["name"], "off": p["name"], "slot": slot, "why": tires(p)})
    return out


def apply(players, marks, now):
    """Put the marks that still count onto the players. marks: the store's. now: a date like '31 Aug 2026'"""
    when = lambda d: datetime.strptime(d, "%d %b %Y")
    for p in players:
        m = marks.get(p.get("uid")) if p.get("uid") else None
        if m and m["status"] == "rest" and when(m["until"]) > when(now):
            p |= {"fatigue": 0., "rest_until": m["until"]}


def on_day(p, day):
    """The player on a later day, when the rest may be over."""
    return p | {"fatigue": None, "rest_until": None} if p.get("rest_until") and datetime.strptime(p["rest_until"], "%d %b %Y") <= day else p


def tagged(words, names):
    """What FM27's squad list says. words: [[x0, y0, x1, y1, text]]. -> ({tagged with Rst}, {on screen without it}), both empty if this isn't a list with tags"""
    middle = lambda w: (w[1] + w[3]) / 2
    rows = {}
    for w in words:
        text = w[4].strip()
        for name in names:
            last, first = name.split()[-1], name.split()[0]
            if text.lower().endswith(last.lower()[-4:]) and (same_player(text, name) or f"{first[0]}. {last}".lower() in text.lower() or name.lower() in text.lower()):
                rows.setdefault(name, []).append(w)
    rows = {n: w[0] for n, w in rows.items() if len(w) == 1}  # a name in two places could be two different lists
    tags = [w for w in words if w[4].strip() in (*BADGES, "PR")]
    if len(rows) < 5 or not tags:
        return set(), set()
    resting = {n for n, r in rows.items() if any(t[4].strip() == "Rst" and abs(middle(t) - middle(r)) < (r[3] - r[1]) * .7 for t in tags)}
    return resting, rows.keys() - resting
