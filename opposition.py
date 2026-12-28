"""Opposition instructions for a coming match: who to press, mark, tackle or show onto the weaker foot. Rules, not AI.

Each of their regulars is compared with regulars across your league. Only attributes a scout could show you are used."""
from statistics import mean, pstdev

from reader import parse_positions
from ui import grid, head, muted, note

ENOUGH, MOST, EACH = 9, 5, 2  # regulars needed to say anything, players to list, and instructions for one player
WEAK, STRONG = 10, 15  # a foot out of 20: at or under WEAK is worth forcing them onto, if the other is STRONG
FRONT, MIDDLE = {"AMR", "AML", "AMC", "STC", "MR", "ML"}, {"MC", "DM", "AMC"}
CALM, QUICK, SKILL, CREATE, FINISH, SOLID = (("composure", "first_touch", "decisions"), ("pace", "acceleration"), ("dribbling", "agility", "technique"),
                                             ("passing", "vision", "technique"), ("finishing", "off_the_ball"), ("strength", "balance", "bravery"))
THREAT = {QUICK: "quick", SKILL: "good on the ball", CREATE: "a creator", FINISH: "a goal threat"}


def _codes(p):
    return parse_positions(p["position"])


def regulars(players):
    return [p for p in players if p.get("plays") and p.get("feet") and p.get("attrs") and "GK" not in _codes(p)]


def _say(p, attrs, low=False):
    """The two that make the point best."""
    return " and ".join(f"{a.replace('_', ' ')} {p['attrs'][a]}" for a in sorted(attrs, key=lambda a: p["attrs"][a], reverse=not low)[:2])


def read(them, rivals):
    """-> [{name, position, do: [(instruction, why)]}] most useful first, or None if we don't know who plays for them"""
    them, league = regulars(them), regulars(rivals)
    if len(them) < ENOUGH or len(league) < 5 * ENOUGH:
        return None
    spread = {}

    def z(p, attrs):
        """How far from the league's regulars, in standard deviations."""
        if attrs not in spread:
            every = [mean(q["attrs"][a] for a in attrs) for q in league]
            spread[attrs] = mean(every), pstdev(every) or 1
        return (mean(p["attrs"][a] for a in attrs) - spread[attrs][0]) / spread[attrs][1]

    out = []
    for p in them:
        codes, found, (left, right) = _codes(p), [], p["feet"]
        if z(p, CALM) <= -.8:
            found.append((-z(p, CALM), "Always press", "Uneasy on the ball: " + _say(p, CALM, low=True)))
        best = max(THREAT, key=lambda a: z(p, a))
        if codes & (FRONT | MIDDLE) and min(left, right) <= WEAK and max(left, right) >= STRONG and z(p, best) >= .4:
            found.append((z(p, best), f"Show onto {'left' if left < right else 'right'} foot", f"The weaker one, and {THREAT[best]}: {_say(p, best)}"))
        role = CREATE if codes & MIDDLE else FINISH
        if codes & (FRONT | MIDDLE) and z(p, role) >= .8 and z(p, QUICK) <= 0:  # marked tightly, a quick player turns and is gone
            found.append((z(p, role), "Mark tightly", f"{THREAT[role].capitalize()} without the pace to get away: {_say(p, role)}"))
        if codes & (FRONT | MIDDLE) and z(p, SOLID) <= -1 and z(p, SKILL) >= 0:
            found.append((-z(p, SOLID), "Tackle hard", "Easily knocked off the ball: " + _say(p, SOLID, low=True)))
        found.sort(key=lambda f: -f[0])
        if found:
            out.append((sum(f[0] for f in found[:EACH]), {"name": p["name"], "position": p["position"], "do": [f[1:] for f in found[:EACH]]}))
    return [row for _, row in sorted(out, key=lambda t: -t[0])[:MOST]]


def section(rows, name):
    """The Next match page's part. rows: from read(), or None"""
    if rows is None:
        return []
    out = [head("Opposition instructions", name)]
    if not rows:
        return out + [note("Nobody stands out, so there's no need for any.")]
    return out + [grid([(f"<span><b>{r['name']}</b><br>{muted(r['position'].split(', ')[0])}</span>",
                         "<span>" + "<br>".join(f"<b>{do}</b>&nbsp;&nbsp;" + muted(why) for do, why in r["do"]) + "</span>") for r in rows], None, (), (150, None)),
                  note("Based on who has been playing for them, so check their team sheet. Tackling hard risks cards.")]
