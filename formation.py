"""Compares formations by how well your players suit each one, with the ball and without it.

A shape is a list of 11 slots in order. A guard lists where each of those same players stands without the ball."""
from functools import lru_cache

import market
import picker
import ui
from reader import parse_positions
from ui import grid, head, link, muted, note

_B4, _WIDE = ["D (R)", "D (C)", "D (C)", "D (L)"], ["AM (R)", "AM (L)"]
PRESETS = {
    "4-2-3-1 DM": _B4 + ["DM", "DM", "AM (C)", "ST (C)"] + _WIDE,
    "4-2-3-1": _B4 + ["M (C)", "M (C)", "AM (C)", "ST (C)"] + _WIDE,
    "4-3-3": _B4 + ["DM", "M (C)", "M (C)", "ST (C)"] + _WIDE,
    "4-4-2": _B4 + ["M (R)", "M (C)", "M (C)", "M (L)", "ST (C)", "ST (C)"],
    "4-4-1-1": _B4 + ["M (R)", "M (C)", "M (C)", "M (L)", "AM (C)", "ST (C)"],
    "4-1-4-1": _B4 + ["DM", "M (R)", "M (C)", "M (C)", "M (L)", "ST (C)"],
    "4-5-1": _B4 + ["M (R)", "M (C)", "M (C)", "M (C)", "M (L)", "ST (C)"],
    "4-2-4": _B4 + ["M (C)", "M (C)", "ST (C)", "ST (C)"] + _WIDE,
    "4-4-2 diamond": _B4 + ["DM", "M (C)", "M (C)", "AM (C)", "ST (C)", "ST (C)"],
    "3-5-2": ["D (C)"] * 3 + ["WB (R)", "WB (L)", "DM", "M (C)", "M (C)", "ST (C)", "ST (C)"],
    "3-4-3": ["D (C)"] * 3 + ["WB (R)", "WB (L)", "M (C)", "M (C)", "ST (C)"] + _WIDE,
    "3-4-1-2": ["D (C)"] * 3 + ["WB (R)", "WB (L)", "M (C)", "M (C)", "AM (C)", "ST (C)", "ST (C)"],
    "5-4-1": ["D (R)", "D (C)", "D (C)", "D (C)", "D (L)", "M (R)", "M (C)", "M (C)", "M (L)", "ST (C)"],
}
CENTRAL = {"DC", "DM", "MC", "AMC", "STC"}


def tidy(shape):
    return sorted(shape, key=picker.ORDER.index)


PRESETS = {k: tidy(["GK"] + v) for k, v in PRESETS.items()}


def valid(shape):
    return (isinstance(shape, list) and len(shape) == 11 and all(isinstance(s, str) and s in picker.ORDER for s in shape) and shape.count("GK") == 1
            and all(shape.count(s) <= room(s) for s in shape))


def code_of(slot):
    return next(iter(parse_positions(slot)))


def room(slot):
    return 3 if code_of(slot) in CENTRAL else 1


def name(shape):
    """The usual name, or the number of players in each line."""
    known = next((k for k, v in PRESETS.items() if v == tidy(shape)), None)
    if known:
        return known
    lines = {}
    for s in shape:
        if s != "GK":
            lines[ui.ROW[code_of(s)]] = lines.get(ui.ROW[code_of(s)], 0) + 1
    return "-".join(str(lines[r]) for r in sorted(lines))


def targets(shape, i):
    """Where the player in position i could move to. -> [slot]"""
    left = shape[:i] + shape[i + 1:]
    return [s for s in picker.ORDER if s not in ("GK", shape[i]) and left.count(s) < room(s)] if shape[i] != "GK" else []


def move(shape, i, slot):
    """-> (the new shape in order, where that player is in it)"""
    out = tidy(shape[:i] + [slot] + shape[i + 1:])
    return out, len(out) - 1 - out[::-1].index(slot)


def guards(shape, guard):
    """Whether a guard can be used with a shape."""
    return isinstance(guard, list) and valid(guard) and guard.index("GK") == shape.index("GK")


def guard_for(shape, *known):
    """The guard that goes with a shape: from the first of known [[slot, slot]] with the same shape, or everyone staying put."""
    for pairs in known:
        pairs = sorted(pairs or [], key=lambda p: picker.ORDER.index(p[0]))
        if [a for a, _ in pairs] == shape and guards(shape, [b for _, b in pairs]):
            return [b for _, b in pairs]
    return list(shape)


def shift(shape, guard, i, slot):
    """Move a player with the ball. Whoever defends where they attack keeps doing so if there is room. -> (shape, guard, where that player is now)"""
    new, at = move(shape, i, slot)
    left = [g for j, g in enumerate(guard) if j != i]
    mine = slot if guard[i] == shape[i] and left.count(slot) < room(slot) else guard[i]
    rest = sorted(((s, g) for j, (s, g) in enumerate(zip(shape, guard)) if j != i), key=lambda t: picker.ORDER.index(t[0]))
    return new, [g for _, g in rest[:at]] + [mine] + [g for _, g in rest[at:]], at


def drop_into(shape, target):
    """The guard for defending in another formation, with everyone moving as little as possible."""
    def far(a, b):
        a, b = code_of(a), code_of(b)
        return 1000 * (("GK" in (a, b)) and a != b) + 9 * (ui.SPOT[a] - ui.SPOT[b]) ** 2 + (ui.ROW[a] - ui.ROW[b]) ** 2 / 4

    @lru_cache(None)
    def best(i, used):
        if i == len(shape):
            return 0, ()
        return min((far(shape[i], s) + (rest := best(i + 1, used | 1 << j))[0], (s,) + rest[1]) for j, s in enumerate(target) if not used >> j & 1)
    return list(best(0, 0)[1])


def assess(shape, players, levels):
    """Your best XI in a formation with everyone fit. -> {xi: [(slot, name, edge, familiar)], score, odd: slots filled out of position} or None"""
    pool = [p | {"con": 1, "shp": 1, "fatigue": None, "mor": None, "form": None} for p in players if p.get("attrs") and not (p.get("deal") or {}).get("trial")]
    try:
        xi = picker.pick_xi(pool, shape)
    except ValueError:
        return None
    return _rate([(s, p) for s, p, _ in xi], levels)


def without(now, guard, players, levels):
    """The same XI as assess() found, each rated where they stand without the ball."""
    by = {p["name"]: p for p in players}
    return now and _rate([(s, by[r[1]]) for s, r in zip(guard, now["xi"])], levels)


def _rate(xi, levels):
    rows = [(s, p["name"], market.quality(p, code_of(s)) - (levels or {}).get(code_of(s), 0), picker.fit(p, s)) for s, p in xi]
    return {"xi": rows, "score": sum(r[2] for r in rows) / len(rows), "odd": [r[0] for r in rows if r[3] < .9]}


def signed(v, places=1):
    return f"{v:+.{places}f}" if abs(v) >= .5 * 10 ** -places else f"{0:.{places}f}"


def pill(v):
    return ui.pill(signed(v, 2), ui.grade(v, 1, .2, -.2, -1))


def page(draft, guard, out, spot, mine, in_use, every, players, levels, who, known=True):
    """The builder below the pitch. draft and guard: the shapes on show. out: whether the pitch shows the one without the ball. mine and in_use: (shape, guard)
    as set in FM27, and as the assistant uses them. every: {name: assess()}. known: whether the save says how you defend"""
    now, base = assess(draft, players, levels), assess(in_use[0], players, levels)
    if out:
        now, base = without(now, guard, players, levels), without(base, in_use[1], players, levels)
    links, changed, on_show = [], (draft, guard) != in_use, guard if out else draft
    if changed:
        links += [link("Use this formation", "shape:use"), link("Start again", "shape:reset", ui.MUTED)]
    if in_use != mine:
        links.append(link(f"Back to FM27's {name(mine[0])}", "shape:clear"))
    parts = [head(name(on_show), "in use now" if not changed else "drag a position to move it")]
    if now:
        weak = min(now["xi"], key=lambda r: r[2])
        rows = [(muted("Against your league"), f"<span>{pill(now['score'])}&nbsp;&nbsp;" + muted("a player, on average") + "</span>")]
        if changed and base and on_show != in_use[out]:
            rows.append((muted(f"Against your {name(in_use[out])}"), f"<span>{pill(now['score'] - base['score'])}</span>"))
        rows += [(muted("Weakest position"), f"<span>{weak[0]}, {who(weak[1])}</span>"),
                 (muted("Out of position"), ", ".join(dict.fromkeys(now["odd"])) or "Nobody")]
        if out:
            moves = [f"{who(r[1])}&nbsp;&nbsp;" + muted(f"{a} to {b}") for a, b, r in zip(draft, guard, now["xi"]) if a != b]
            rows.append((muted("Changes position"), "<br>".join(moves) or "Nobody"))
        else:
            rows.append((muted("Out of possession"), link("same shape" if guard == draft else name(guard), "shape:side:out")))
        parts.append(grid(rows, None, (), (185, None)))
    if links:
        parts.append("<p style='margin:8px 2px 6px 2px'>" + "&nbsp;&nbsp;&nbsp;".join(links) + "</p>")
    slot = on_show[spot]
    if slot != "GK":
        parts += [head(f"Move this {slot} to"), "<p style='margin:4px 2px 6px 2px'>" + "&nbsp;&nbsp; ".join(link(s.replace(" ", "\u00a0"), f"shape:move:{s}") for s in targets(on_show, spot)) + "</p>"]
    if out:
        shown = tidy(guard)
        return parts + [
            head("Defend as", "everyone moves as little as possible"),
            "<p style='margin:4px 2px 6px 2px'>" + "&nbsp;&nbsp;&nbsp; ".join(link(k.replace(" ", "\u00a0").replace("-", "\u2011"), f"shape:load:{k}", ui.ACCENT if v == shown else ui.TEXT) for k, v in PRESETS.items()) + "</p>",
            note(("" if known else "Your save was imported before the assistant could read how you defend. Import it again to start from your own shape. ")
                 + "The same XI as in possession, each rated for the position they drop into. It's their all-round rating there, not only their defending.")]
    ranked = sorted(((k, a) for k, a in every.items() if a), key=lambda t: -t[1]["score"])
    return parts + [
        head("Every formation", "best suited to your players first"),
        grid([(f"<b>{link(k, 'shape:load:' + k, ui.ACCENT if PRESETS[k] == draft else ui.TEXT)}</b>" + ("&nbsp;&nbsp;" + muted("in use") if PRESETS[k] == in_use[0] else "")
               + ("&nbsp;&nbsp;" + muted("out of position: " + ", ".join(dict.fromkeys(a["odd"]))) if a["odd"] else ""), pill(a["score"])) for k, a in ranked], None, (1,), (None, 60)),
        note("Compares each player's rating in the position with your league's average, with everyone fit. It can't judge roles, partnerships or how a "
             "formation plays, so close scores mean very little.")]
