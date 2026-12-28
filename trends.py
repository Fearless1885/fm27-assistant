"""How the season is going: each measure match by match, and whether it has really changed."""
from datetime import datetime
from math import sqrt
from statistics import mean, stdev

import ui
from analysis import is_friendly
from ui import grid, head, link, muted, note, para

ENOUGH, LATELY = 6, 5  # matches before calling a trend, and the most that count as recent
CLEAR = 2  # standard errors a change must exceed. Several measures are checked at once, so a lower bar would cry wolf
SMOOTH = 10  # from this many matches the line is a five-match average
MEASURES = {  # name, how to write a value, decimals on the axis, better when: 1 higher, -1 lower, 0 neither
    "position": ("League position", "{:.0f}", -1), "points": ("Points a match", "{:.1f}", 1), "goals": ("Goals", "{:.1f}", 1), "xg": ("xG", "{:.2f}", 1),
    "shots": ("Shots", "{:.0f}", 1), "possession": ("Possession", "{:.0f}%", 0), "passes": ("Passes completed", "{:.0f}%", 1),
    "rating": ("Average rating", "{:.2f}", 1)}
TWO = ("goals", "xg", "shots")  # worth showing against the opponent


def when(date):
    return datetime.strptime(date, "%d %b %Y")


def season(matches, now, friendlies=False):
    """This season's matches, oldest first, each with its place in the full list. -> [(index, match)]"""
    d = when(now)
    start = datetime(d.year if d.month >= 7 else d.year - 1, 7, 1)
    return [(i, m) for i, m in enumerate(matches) if m["date"] and when(m["date"]) >= start and (friendlies or not is_friendly(m))][::-1]


def value(m, key, side=0):
    us, them = m["score"]
    if key == "points":
        return 3 if us > them else int(us == them)
    if key == "goals":
        return m["score"][side]
    if key == "rating":
        rated = [r["rating"] for r in m["ratings"] if r["rating"] and (r.get("minutes") is None or r["minutes"] >= 45)]
        return mean(rated) if len(rated) >= 7 else None
    return (m["stats"].get(key) or [None, None])[side]


def change(values):
    """Has it really moved lately? -> (before, lately, size) where size is the gap in standard errors, or None with too few matches"""
    v = [x for x in values if x is not None]
    if len(v) < ENOUGH:
        return None
    k = min(LATELY, len(v) // 2)
    a, b = v[:-k], v[-k:]
    noise = sqrt(stdev(a) ** 2 / len(a) + stdev(b) ** 2 / len(b))
    gap = mean(b) - mean(a)
    return mean(a), mean(b), gap / noise if noise else 0. if abs(gap) < 1e-9 else 99. * (1 if gap > 0 else -1)


def verdict(got, better):
    """-> a badge: a change counts once it is bigger than matches usually vary by"""
    if not got:
        return ""
    if abs(got[2]) < CLEAR:
        return ui.pill("Steady", "plain")
    up = got[2] > 0
    return ui.pill("Up" if up else "Down", "plain" if not better else "good" if up == (better > 0) else "poor")


def chart(ms, key, history):
    """What the chart draws. -> {title, fmt, points: [{at, date, name, values}], names, ...} or None with nothing to draw"""
    title, fmt, better = MEASURES[key]
    if key == "position":
        at = {m["date"]: (i, m) for i, m in ms}
        points = [{"at": at[h["date"]][0], "date": h["date"], "name": _result(at[h["date"]][1]), "values": [h["position"]]} for h in history.get("history") or () if h["date"] in at]
        return {"title": title + " after each match", "fmt": fmt, "points": points, "names": ["You"], "low": 1, "high": history["of"], "flip": True, "smooth": False} if points else None
    sides = (0, 1) if key in TWO else (0,)
    points = [{"at": i, "date": m["date"], "name": _result(m), "values": [value(m, key, s) for s in sides]} for i, m in ms]
    if not any(v is not None for p in points for v in p["values"]):
        return None
    return {"title": title, "fmt": fmt.replace(".1f", ".0f") if key in ("points", "goals") else fmt, "points": points, "names": ["You", "Opponents"][:len(sides)],
            "low": 0 if key in (*TWO, "points") else None, "high": 3 if key == "points" else None, "flip": False, "smooth": len(points) >= SMOOTH}


def _result(m):
    return f"{m['opponent']} {m['score'][0]}–{m['score'][1]}"


def record(ms):
    n = [value(m, "points") for m in ms]
    return f"{n.count(3)} won, {n.count(1)} drawn, {n.count(0)} lost"


def players(ms):
    """-> [{name, apps, starts, goals, assists, rating, change}], best average first"""
    seen = {}
    for _, m in ms:
        for r in m["ratings"]:
            seen.setdefault(r["name"], []).append(r)
    out = []
    for name, rs in seen.items():
        rated = [r["rating"] for r in rs if r["rating"]]
        if rated:
            out.append({"name": name, "apps": len(rs), "starts": sum(bool(r.get("started", 1)) for r in rs), "goals": sum(r["goals"] or 0 for r in rs),
                        "assists": sum(r["assists"] or 0 for r in rs), "rating": mean(rated), "change": change(rated)})
    # One good match shouldn't top the list, so anyone who has played under a third of them comes after the rest.
    return sorted(out, key=lambda p: (p["apps"] * 3 < len(ms), -p["rating"]))


def page(ms, standing, key, friendlies, who, more):
    """The page under the chart. ms: from season(). who(name): his name as a link. more(key, title, parts): something folded away"""
    pick = "&nbsp;&nbsp; ".join(link(v[0].replace(" ", "\u00a0"), f"trend:{k}", ui.ACCENT if k != key else ui.TEXT) if k != key else f"<b>{v[0]}</b>"
                                for k, v in MEASURES.items() if k != "position" or standing.get("history"))
    toggle = link("Leave out friendlies" if friendlies else "Include friendlies", "trend:friendlies")
    out = [f"<p style='margin:4px 2px 4px 2px'>{pick}</p>", f"<p style='margin:4px 2px 6px 2px'>{toggle}</p>"]
    if not ms:
        return out + [para("No competitive matches yet this season. The trends start with your first one.")]
    games = [m for _, m in ms]
    n = len(games)
    home, away = ([m for m in games if m["venue"] == v] for v in ("home", "away"))
    goals = lambda x: f"{sum(m['score'][0] for m in x)}–{sum(m['score'][1] for m in x)}"
    rows = [(label, record(x), len(x), goals(x), f"{mean(value(m, 'points') for m in x):.1f}") for label, x in (("All", games), ("Home", home), ("Away", away)) if x]
    out += [head("Season so far", "with friendlies" if friendlies else ""), grid(rows, ("", "", "Played", "Goals", "Points a match"), (2, 3, 4), (60, None, 60, 60, 105))]
    if standing.get("history") and standing["played"] >= 10 and standing.get("matches"):
        pace = standing["points"] / standing["played"] * standing["matches"]
        out.append(para(f"At this rate you'd finish on about {pace:.0f} points."))
    cells = []
    for k, (title, fmt, better) in MEASURES.items():
        if k == "position":
            continue
        for side in (0, 1) if k in TWO else (0,):
            v = [value(m, k, side) for m in games]
            have = [x for x in v if x is not None]
            if have:
                got, f = change(v), fmt if k != "shots" else "{:.1f}"
                cells.append((title + (" against" if side else ""), f.format(mean(have)), f.format(got[0]) if got else "", f.format(got[1]) if got else "", verdict(got, -better if side else better)))
    lately = min(LATELY, n // 2)
    if n >= ENOUGH:
        out += [head("What has changed", f"your last {lately} matches against the {n - lately} before"), grid(cells, ("", "Season", "Before", "Lately", ""), (1, 2, 3, 4), (None, 60, 60, 60, 65))]
    else:
        out += [head("Averages"), grid([c[:2] for c in cells], None, (1,), (None, 70)),
                note(f"Up and down start after {ENOUGH} matches. Until then one result changes too much.")]
    ps = players(ms)
    table = lambda ps: grid([(who(p["name"]), f"{p['apps']}" + (f" ({p['apps'] - p['starts']} sub)" if p["apps"] > p["starts"] else ""), p["goals"] or "–", p["assists"] or "–",
                              ui.rated(p["rating"]), verdict(p["change"], 1)) for p in ps], ("", "Played", "Goals", "Assists", "Rating", ""), (1, 2, 3, 4, 5), (None, 75, 48, 55, 50, 65))
    if ps:
        out += [head("Players", "by average rating"), table(ps[:11])]
        if ps[11:]:
            out += more("report.players", f"{len(ps) - 11} more player{'s' if len(ps) > 12 else ''}", [table(ps[11:])])
    if n >= ENOUGH:
        out.append(note("Steady means the change is no bigger than your matches normally vary by. It doesn't allow for how good the opponents were" + (", and friendlies are often against smaller clubs." if friendlies else ".")))
    return out
