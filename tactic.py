"""Which style of play and team instructions suit your players, compared with the rest of your league.

Rules, not AI. What each style needs is my own list, so it's written out on the page. The save holds the style and mentality, but the
instructions only as unnamed numbers: those are known once the tactics screen has been scanned.
"""
from statistics import mean, pstdev

import coach
import market
import picker
import rest
import ui
from formation import code_of, signed
from ui import grid, head, items, lead, link, muted, note

CLOSE, FAR, EDGE = .3, .8, .5  # points: styles nearer than CLOSE are as good as level, further than FAR is a poor match, and an instruction needs a gap of EDGE
# Where to look: (what to call them, positions, how many players)
WHO = {"gk": ("Goalkeeper", ("GK",), 1), "cb": ("Centre-backs", ("DC",), 2), "fb": ("Full-backs", ("DR", "DL", "WBR", "WBL"), 2), "cm": ("Central midfielders", ("DM", "MC"), 2),
       "am": ("Attacking midfielder", ("AMC",), 1), "wide": ("Wide players", ("AMR", "AML", "MR", "ML"), 2), "st": ("Striker", ("STC",), 1),
       "right": ("Right side", ("DR", "WBR", "AMR", "MR"), 2), "left": ("Left side", ("DL", "WBL", "AML", "ML"), 2)}
# What each style asks for: (who, attributes, how much it matters)
STYLES = {
    "Control Possession": [("cm", ("passing", "first_touch", "decisions", "composure"), 3), ("cb", ("passing", "composure", "first_touch"), 2),
                           ("am", ("passing", "technique", "vision"), 1), ("wide", ("first_touch", "technique"), 1)],
    "Vertical Tiki-Taka": [("cm", ("passing", "vision", "technique"), 3), ("am", ("passing", "off_the_ball", "first_touch"), 2),
                           ("st", ("off_the_ball", "first_touch", "technique"), 2), ("wide", ("work_rate", "off_the_ball"), 1)],
    "Gegenpress": [("cm", ("work_rate", "stamina", "tackling"), 3), ("st", ("work_rate", "stamina", "acceleration"), 2),
                   ("wide", ("work_rate", "stamina", "acceleration"), 2), ("cb", ("pace", "acceleration", "anticipation"), 2)],
    "Wing Play": [("wide", ("crossing", "dribbling", "pace"), 3), ("fb", ("crossing", "stamina", "pace"), 2), ("st", ("heading", "jumping_reach", "off_the_ball"), 2)],
    "Route One": [("st", ("heading", "jumping_reach", "strength"), 3), ("cb", ("heading", "jumping_reach", "strength"), 2), ("cm", ("work_rate", "strength", "anticipation"), 2)],
    "Fluid Counter-Attack": [("wide", ("pace", "off_the_ball", "technique"), 3), ("cm", ("passing", "first_touch", "decisions"), 2),
                             ("st", ("pace", "first_touch", "off_the_ball"), 2), ("cb", ("positioning", "marking", "tackling"), 2)],
    "Direct Counter-Attack": [("st", ("pace", "acceleration", "off_the_ball"), 3), ("wide", ("pace", "acceleration", "dribbling"), 3),
                              ("cb", ("positioning", "marking", "tackling"), 2), ("cm", ("vision", "tackling", "work_rate"), 1)],
    "Park the Bus": [("cb", ("positioning", "marking", "heading"), 3), ("cm", ("positioning", "tackling", "concentration"), 3), ("fb", ("positioning", "marking", "tackling"), 2),
                     ("st", ("pace", "strength"), 1)]}
SAME = {"Tiki-Taka": "Control Possession", "Catenaccio": "Park the Bus"}  # ask for much the same players
BALL = [("cm", ("passing", "first_touch", "composure")), ("cb", ("passing", "composure"))]
RUN, AIR = [("st", ("pace", "acceleration")), ("wide", ("pace", "acceleration"))], [("st", ("heading", "jumping_reach"))]
FLANKS, MIDDLE = [("wide", ("crossing", "pace")), ("fb", ("crossing", "stamina"))], [("cm", ("passing", "vision")), ("am", ("passing", "technique"))]
# (instruction as FM27 names it, what argues for more, what argues for less, what to set for more and for less)
SETTINGS = [
    ("Passing Directness", RUN, BALL, "More direct", "Shorter"),
    ("Tempo", [("cm", ("decisions", "first_touch", "stamina")), ("wide", ("first_touch", "stamina"))], None, "Higher", "Lower"),
    ("Attacking Width", FLANKS, MIDDLE, "Wider", "Narrower"),
    ("Crossing Style", AIR, RUN[:1], "Floated", "Low"),
    ("Dribbling", [("wide", ("dribbling", "pace")), ("am", ("dribbling", "agility"))], None, "Run at defence", "Dribble less"),
    ("Shots from Distance", [("cm", ("long_shots",)), ("am", ("long_shots",)), ("wide", ("long_shots",))], None, "Encourage", "Discourage"),
    ("Defensive Line", [("cb", ("pace", "acceleration", "anticipation")), ("gk", ("rushing_out",))], None, "Higher", "Lower"),
    ("Trigger Press", [("cm", ("work_rate", "stamina")), ("wide", ("work_rate", "stamina")), ("st", ("work_rate", "stamina"))], None, "More often", "Less often"),
    ("Progress Through", [("right", ("pace", "crossing", "dribbling"))], [("left", ("pace", "crossing", "dribbling"))], "The right", "The left")]
ALREADY = {"More direct": "direct", "Shorter": "short", "Higher": "high", "Lower": "low", "Wider": "wide", "Narrower": "narrow", "Floated": "float", "Low": "low", "Run at defence": "run",
           "Dribble less": "less", "Encourage": "encourage", "Discourage": "discourage", "More often": "more", "Less often": "less", "The right": "right", "The left": "left"}  # how a scan would show it
# What a scanned instruction asks of one player: (instruction, how a scan shows it, who, attributes, what to call it)
ASKS = [("Crossing Style", "low", "st", ("pace", "acceleration"), "Low crosses"), ("Crossing Style", "float", "st", ("heading", "jumping_reach"), "Floated crosses"),
        ("Pass Reception", "space", "st", ("pace", "acceleration"), "Passing into space"), ("Dribbling", "encourage", "wide", ("dribbling", "pace"), "Running at defence")]
CLASH, BETTER, WORSE, MOST = 2.5, 2, 1, 2  # how far under the league a player must be, how much more an alternative must offer, what may be lost overall, and how many to show
LEVELS = ["Very defensive", "Defensive", "Cautious", "Balanced", "Positive", "Attacking", "Very attacking"]


def _say(attrs):
    names = [a.replace("_", " ") for a in attrs]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def check(players, rivals, now=None):
    """How the squad compares with the league, for every style and instruction. now: {style, mentality, instructions}
    -> {styles: [{name, score, parts: [(who, attributes, ours, league's)]}] best first, settings: [...], mentality, style} or None"""
    ours, clubs = [p for p in players if p.get("attrs") and p["senior"] and not (p.get("deal") or {}).get("trial")], coach._clubs({"rivals": rivals})
    if len(ours) < 11 or len(clubs) < 5:
        return None
    seen, now = {}, now or {}

    def look(who, attrs):
        """(ours, the league's average)"""
        if (who, attrs) not in seen:
            _, codes, n = WHO[who]
            seen[who, attrs] = coach._unit(ours, codes, n, attrs), mean(coach._unit(c, codes, n, attrs) for c in clubs)
        return seen[who, attrs]

    def edge(parts):
        """The gap to the league, counting each player once."""
        gaps = [(a - b, WHO[x[0]][2]) for x in parts for a, b in [look(*x)]]
        return sum(g * n for g, n in gaps) / sum(n for _, n in gaps)

    style = (now.get("style") or "").removeprefix("Custom ").strip()
    asks = [(who, attrs, look(who, attrs)[1], style) for who, attrs, weight in STYLES.get(SAME.get(style, style), ()) if weight > 1]
    asks += [(who, attrs, look(who, attrs)[1], say) for name, shown, who, attrs, say in ASKS if shown in ((now.get("instructions") or {}).get(name) or "").lower()]
    styles = []
    for name, needs in STYLES.items():
        parts = [(who, attrs, *look(who, attrs)) for who, attrs, _ in needs]
        styles.append({"name": name, "parts": parts, "score": sum((a - b) * w for (*_, a, b), (*_, w) in zip(parts, needs)) / sum(w for *_, w in needs)})
    settings = []
    for name, up, down, more, less in SETTINGS:
        gap = edge(up) - (edge(down) if down else 0)
        want = more if gap >= EDGE else less if gap <= -EDGE else None
        # The evidence, strongest first, each marked with the way it points.
        parts = [(who, attrs, *look(who, attrs), sign) for sign, side in ((1, up), (-1, down or [])) for who, attrs in side]
        points = lambda x: (x[2] - x[3]) * x[4] * (1 if gap > 0 else -1)
        parts.sort(key=points, reverse=True)
        set_to = (now.get("instructions") or {}).get(name)
        settings.append({"name": name, "want": want, "gap": gap, "for": parts[0], "against": parts[-1] if points(parts[-1]) <= -EDGE else None,
                         "now": set_to, "done": bool(want and set_to and ALREADY[want] in set_to.lower())})
    levels = [coach._strength(c) for c in clubs]
    gap = (coach._strength(ours) - mean(levels)) / (pstdev(levels) or 1)
    return {"asks": asks, "styles": sorted(styles, key=lambda s: -s["score"]), "settings": sorted(settings, key=lambda s: -abs(s["gap"])), "style": style, "mentality": now.get("mentality"),
            "level": gap, "rank": sum(v > coach._strength(ours) for v in levels) + 1, "of": len(clubs) + 1}


def clashes(c, xi, pool):
    """Players in a team who are far from what the tactic asks of their position. xi: [(slot, player)]. pool: who else could play
    -> [{name, slot, by: what asks for it, who, attrs, ours, league, instead: (name, their figure) or None}] worst first"""
    out, playing = [], {p["name"] for _, p in xi}
    for slot, p in xi:
        if not p.get("attrs"):
            continue
        fits = lambda q, need: mean(q["attrs"][a] for a in need)
        found = [(league - fits(p, attrs), who, attrs, league, by) for who, attrs, league, by in (c or {}).get("asks", ()) if code_of(slot) in WHO[who][1]]
        if not found or max(found)[0] < CLASH:
            continue
        gap, who, attrs, league, by = max(found)
        able = [q for q in pool if q["name"] not in playing and q.get("attrs") and picker.available(q) and not rest.needs(q) and picker.fit(q, slot) >= .9
                and fits(q, attrs) >= fits(p, attrs) + BETTER and market.quality(q, code_of(slot)) >= market.quality(p, code_of(slot)) - WORSE]
        best = max(able, key=lambda q: picker.value(q, slot), default=None)
        out.append({"name": p["name"], "slot": slot, "by": by, "who": who, "attrs": attrs, "ours": fits(p, attrs), "league": league, "gap": gap, "instead": best and (best["name"], fits(best, attrs))})
    return sorted(out, key=lambda x: -x["gap"])[:MOST]


def clash_why(x):
    """The reason in words, and who would suit it better."""
    text = f"{x['by']} needs {_say(x['attrs'])} in this position. {x['name'].split()[-1]} averages {x['ours']:.1f}, against {x['league']:.1f} for the league."
    if x["instead"]:
        return text + f" {x['instead'][0]} suits it better ({x['instead'][1]:.1f})."
    return text + " Nobody else available suits it much better, so consider changing the instruction or style."


def compare(part):
    who, attrs, ours, theirs = part[:4]
    return f"{WHO[who][0].lower()}: {_say(attrs)} {ours:.0f}, league {theirs:.0f}" if round(ours) != round(theirs) else f"{WHO[who][0].lower()}: {_say(attrs)} {ours:.1f}, league {theirs:.1f}"


def why(s):
    text = compare(s["for"])
    return text[0].upper() + text[1:] + "." + (f" Against it, {compare(s['against'])}." if s["against"] else "")


def yours(c):
    """The style in use, as one of ours, or None."""
    name = SAME.get(c["style"], c["style"])
    return next((s for s in c["styles"] if s["name"] == name), None)


def verdict(c):
    """-> (the short answer, what to do about it)"""
    best, mine = c["styles"][0], yours(c)
    if not mine:
        return f"{best['name']} suits your players best.", ("Your own style isn't one I can compare." if c["style"] else "Your style will show here after your next save.")
    behind, place = best["score"] - mine["score"], f"{ui.nth(c['styles'].index(mine) + 1)} of {len(c['styles'])}"
    if behind < CLOSE:
        return f"{c['style']} suits your players.", "No other style is clearly better, so there's no reason to change."
    if behind < FAR:
        return f"{c['style']} is a fair match, {place}.", f"{best['name']} fits a little better. Try it in a friendly first, as your players need time to learn a new style."
    return f"{c['style']} isn't a good match, {place}.", f"{best['name']} fits your players much better."


def mentality(c):
    """-> (what to do, why) or None if the save doesn't say"""
    if c["mentality"] not in LEVELS:
        return None
    at, place = LEVELS.index(c["mentality"]), f"Your best team ranks {ui.nth(c['rank'])} of {c['of']} in the league"
    if c["level"] >= .75 and at < 4:
        return "Raise it to Positive", f"{place}, so most teams will sit back against you."
    if c["level"] <= -.75 and at > 3:
        return "Lower it to Balanced or Cautious", f"{place}, so most teams have better players."
    return f"{c['mentality']} is fine", place + "."


def cautions(tips, c):
    """The report's tips come from results. Say so where the players don't suit one. -> tips"""
    if not c:
        return tips
    by, out = {s["name"]: s for s in c["settings"]}, []
    for t in tips:
        clash = next((s for start, name, other in (("Trigger the press more", "Trigger Press", "Less often"), ("Shorten your passing", "Passing Directness", "More direct"),
                                                   ("Raise your mentality or tempo", "Tempo", "Lower")) if t["change"].startswith(start) and (s := by[name])["want"] == other), None)
        out.append(t | {"why": f"{t['why']} But your players don't suit it ({compare(clash['for'])}), so only do it in short spells."} if clash else t)
        cross = by["Crossing Style"]["want"]
        if cross and t["change"].startswith("Change your crossing"):
            out[-1] = t | {"why": f"{t['why']} {cross} crosses should suit your players best."}
    return out


def page(c, chosen, more):
    """chosen: the style to explain, or None for the one in use"""
    if not c:
        return [note("Save your game in FM27 first. The check compares your players' attributes with the rest of your league.")]
    say, then = verdict(c)
    mine = yours(c)
    shown = next((s for s in c["styles"] if s["name"] == chosen), None) or mine or c["styles"][0]
    out = [lead(say), f"<p style='margin:0 2px 8px 2px'>{ui.esc(then)}</p>",
           head("Styles", "best match first, click one to see why"),
           grid([(f"<b>{link(s['name'], 'tactic:' + s['name'], ui.ACCENT if s is shown else ui.TEXT)}</b>" + ("&nbsp;&nbsp;" + muted("in use") if s is mine else ""),
                  ui.pill(signed(s["score"], 1), ui.grade(s["score"], 1, .2, -.2, -1))) for s in c["styles"]], None, (1,), (None, 60)),
           head(f"What {shown['name']} needs"),
           grid([(f"<span><b>{WHO[who][0]}</b><br>{muted(_say(attrs))}</span>", f"{a:.1f}", muted(f"{b:.1f}"), ui.pill(signed(a - b), ui.grade(a - b, 1.5, .5, -.5, -1.5)))
                 for who, attrs, a, b in shown["parts"]], ("", "You", "League", ""), (1, 2, 3), (None, 50, 60, 60))]
    m = mentality(c)
    change, fine = [s for s in c["settings"] if s["want"] and not s["done"]], [s["name"].lower() for s in c["settings"] if not s["want"]]
    done = [f"{s['name'].lower()} ({s['now']})" for s in c["settings"] if s["done"]]
    out += [head("Team instructions", "what suits your players"),
            items(([(f"Mentality: {m[0]}.", m[1])] if m else []) + [(f"{s['name']}: {s['want'][0].lower() + s['want'][1:]}.", why(s) + (f" You have {s['now']}." if s["now"] else "")) for s in change])]
    if done:
        out.append(note("Already right: " + ", ".join(done) + "."))
    if fine:
        out.append(note("Leave on standard: " + ", ".join(fine) + "."))
    if not any(s["now"] for s in c["settings"]):
        out.append(note("The save doesn't name your instructions, so you may have some of these already. Open them in FM27 and press Scan to compare."))
    return out + more("tactic.how", "how this works", [note(
        "Each number compares your best players in a position with the best at every other club in your league, using only attributes you can see. What each style and "
        "instruction needs is a rule of thumb, not FM27's own formula. It can't see roles or how well your players know a tactic, so scores within "
        f"{CLOSE} of each other are level. Change one thing at a time and watch the next few reports.")])
