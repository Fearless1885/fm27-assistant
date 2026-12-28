"""Writes the post-match report from the match stats and player ratings. Fixed rules, so every sentence traces to a number."""
from datetime import datetime
from statistics import mean

from analysis import is_friendly
from reader import parse_positions

ROWS = [("possession", "Possession", "{:.0f}%"), ("shots", "Shots", "{:.0f}"), ("on_target", "On target", "{:.0f}"), ("xg", "xG", "{:.2f}"),
        ("clear_cut", "Clear-cut chances", "{:.0f}"), ("passes", "Passes completed", "{:.0f}%"), ("corners", "Corners", "{:.0f}")]


def _get(m, stat, side=0):
    v = (m["stats"].get(stat) or [None, None])[side]
    return v


def table(matches):
    """Rows of (label, [(ours, theirs) for each match])."""
    out = []
    for key, label, fmt in ROWS:
        cells = [tuple("–" if v is None else fmt.format(v) for v in (_get(m, key), _get(m, key, 1))) for m in matches]
        if any(c != ("–", "–") for c in cells):
            out.append((label, cells))
    return out


def names(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def headline(m, before=None):
    xg, xga, poss = _get(m, "xg"), _get(m, "xg", 1), _get(m, "possession")
    us, them = m["score"]
    if xg is None or xga is None:
        return f"A {us}-{them} {'win' if us > them else 'defeat' if us < them else 'draw'} against {m['opponent']}."
    was = _get(before, "xg") if before else None
    start = (f"Better chances than against {before['opponent']}" if was is not None and xg >= was + .4 else
             f"Fewer chances than against {before['opponent']}" if was is not None and xg <= was - .4 else
             "Plenty of chances created" if xg >= 1.5 else "A quiet day going forward" if xg < .8 else "A fair number of chances")
    good = start.startswith(("Better", "Plenty", "A fair"))
    problem = ("you gave up too many at the other end" if xga >= 1.3 else "you struggled to keep the ball" if poss is not None and poss < 42 else
               "the finishing let you down" if xg - us >= 1 else "you created very little" if xg < .8 else None)
    plus = ("you were in control" if xg - xga >= .8 else "you were hard to break down" if xga < .6 else None)
    if problem:
        return f"{start}, {'but' if good else 'and'} {problem}."
    return f"{start}, {'and' if good else 'but'} {plus}." if plus else f"{start}, in an even match."


def points(matches, players=(), best=()):
    """What stood out in the latest match. best: names in the strongest XI. -> [(bold lead, rest)]"""
    m, before = matches[0], matches[1] if len(matches) > 1 else None
    out, by = [], {p["name"]: p for p in players}
    xg, xga, shots, shots_a, clear = _get(m, "xg"), _get(m, "xg", 1), _get(m, "shots"), _get(m, "shots", 1), _get(m, "clear_cut", 1)
    if xg is not None and xga is not None and shots and shots_a:
        if xg > xga + .2 and shots < shots_a:
            out.append(("You made the better chances from fewer attacks:", f"{xg:.2f} xG from {shots:.0f} shots, against {xga:.2f} from {shots_a:.0f}."))
        elif xg < .8:
            out.append(("The problem was supply, not finishing:", f"{xg:.2f} xG across {shots:.0f} shots gave your forwards little to work with."))
        elif xg - m["score"][0] >= 1:
            out.append(("The chances were there:", f"{xg:.2f} xG brought {m['score'][0] or 'no'} goal{'s' if m['score'][0] != 1 else ''}."))
        if xga < .8 and not clear:
            out.append(("The defence held up,", f"allowing {xga:.2f} xG and no clear-cut chances."))
        elif xga >= 1.3 or (clear or 0) >= 3:
            out.append(("The defence was exposed:", f"{xga:.2f} xG" + (f" and {clear:.0f} clear-cut chance{'s' if clear != 1 else ''}" if clear else "") + " allowed."))
    rated = sorted(m["ratings"], key=lambda r: -r["rating"])
    did = lambda r: "".join(f", {r[k]} {w}{'s' if r[k] > 1 else ''}" for k, w in (("goals", "goal"), ("assists", "assist")) if r[k])
    top = [r for r in rated if r["rating"] >= 7.3][:3]
    if top:
        out.append(("Stood out:", names(f"{r['name']} ({r['rating']:.1f}{did(r)})" for r in top) + "."))
    subs = [r for r in rated if r["goals"] and r.get("started") == 0]
    if subs:
        out.append(("Scored after coming on:", names(r["name"] for r in subs) + ". Worth another look."))
    if before:
        last = {r["name"]: r["rating"] for r in before["ratings"]}
        again = [r["name"] for r in rated if r["rating"] >= 7.2 and last.get(r["name"], 0) >= 7.2]
        if again:
            out.append(("Two good games running:", names(again[:4]) + "."))
    low = [r for r in rated[::-1] if r["rating"] <= 6.4 and (r.get("minutes") is None or r["minutes"] >= 45)][:4]
    if low:
        out.append(("Struggled:", names(f"{r['name']} ({r['rating']:.1f})" for r in low) + "."))
    odd = []
    for r in m["ratings"]:
        codes = parse_positions(r.get("position") or "")
        fam = by.get(r["name"], {}).get("familiarity")
        if codes and fam and fam[next(iter(codes))] < 12:
            odd.append(f"{r['name']} at {r['position']}")
    if odd:
        out.append(("Out of position:", names(odd[:3]) + ". Judge " + ("those ratings" if len(odd) > 1 else "that rating") + " with that in mind."))
    started = {r["name"] for r in m["ratings"] if r.get("started")}
    if len(started) >= 9 and best:
        n = len(started & set(best))
        if n <= 7:
            out.append(("This was a mixed side:", f"{n or 'none'} of your strongest eleven started, so it isn't a full test of them."))
    if before and m["date"] and before["date"]:
        gap = (datetime.strptime(m["date"], "%d %b %Y") - datetime.strptime(before["date"], "%d %b %Y")).days
        both = {r["name"] for r in m["ratings"]} & {r["name"] for r in before["ratings"]}
        if 0 < gap <= 3 and len(both) >= 5:
            out.append((f"Only {gap} day{'s' if gap > 1 else ''} after the last match,", f"with {len(both)} players featuring in both. Allow for tired legs."))
    if is_friendly(m):
        out.append(("It was a friendly,", "so treat all of this as a guide."))
    return out
