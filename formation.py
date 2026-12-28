"""Compares formations by how well your players suit each one."""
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


def assess(shape, players, levels):
    """Your best XI in a formation with everyone fit. -> {xi: [(slot, name, edge, familiar)], score, odd: slots filled out of position} or None"""
    pool = [p | {"con": 1, "shp": 1, "fatigue": None, "mor": None, "form": None} for p in players if p.get("attrs") and not (p.get("deal") or {}).get("trial")]
    try:
        xi = picker.pick_xi(pool, shape)
    except ValueError:
        return None
    rows = [(s, p["name"], market.quality(p, code_of(s)) - (levels or {}).get(code_of(s), 0), picker.fit(p, s)) for s, p, _ in xi]
    return {"xi": rows, "score": sum(r[2] for r in rows) / len(rows), "odd": [r[0] for r in rows if r[3] < .9]}


def signed(v, places=1):
    return f"{v:+.{places}f}" if abs(v) >= .5 * 10 ** -places else f"{0:.{places}f}"


def pill(v):
    return ui.pill(signed(v, 2), ui.grade(v, 1, .2, -.2, -1))


def page(draft, spot, mine, in_use, every, players, levels, who):
    """The builder below the pitch. draft: the shape on show. mine: FM27's. in_use: the shape the assistant works from. every: {name: assess()}"""
    now, base = assess(draft, players, levels), assess(in_use, players, levels)
    links = []
    if draft != in_use:
        links += [link("Use this formation", "shape:use"), link("Start again", "shape:reset", ui.MUTED)]
    if in_use != mine:
        links.append(link(f"Back to FM27's {name(mine)}", "shape:clear"))
    out = [head(name(draft), "in use now" if draft == in_use else "drag a position to move it")]
    if now:
        weak = min(now["xi"], key=lambda r: r[2])
        rows = [(muted("Against your league"), f"<span>{pill(now['score'])}&nbsp;&nbsp;" + muted("a player, on average") + "</span>")]
        if draft != in_use and base:
            rows.append((muted(f"Against your {name(in_use)}"), f"<span>{pill(now['score'] - base['score'])}</span>"))
        rows += [(muted("Weakest position"), f"<span>{weak[0]}, {who(weak[1])}</span>"),
                 (muted("Out of position"), ", ".join(dict.fromkeys(now["odd"])) or "Nobody")]
        out.append(grid(rows, None, (), (185, None)))
    if links:
        out.append("<p style='margin:8px 2px 6px 2px'>" + "&nbsp;&nbsp;&nbsp;".join(links) + "</p>")
    slot = draft[spot]
    if slot != "GK":
        out += [head(f"Move this {slot} to"), "<p style='margin:4px 2px 6px 2px'>" + "&nbsp;&nbsp; ".join(link(s.replace(" ", "\u00a0"), f"shape:move:{s}") for s in targets(draft, spot)) + "</p>"]
    ranked = sorted(((k, a) for k, a in every.items() if a), key=lambda t: -t[1]["score"])
    out += [head("Every formation", "best suited to your players first"),
            grid([(f"<b>{link(k, 'shape:load:' + k, ui.ACCENT if PRESETS[k] == draft else ui.TEXT)}</b>" + ("&nbsp;&nbsp;" + muted("in use") if PRESETS[k] == in_use else "")
                   + ("&nbsp;&nbsp;" + muted("out of position: " + ", ".join(dict.fromkeys(a["odd"]))) if a["odd"] else ""), pill(a["score"])) for k, a in ranked], None, (1,), (None, 60)),
            note("Compares each player's rating in the position with your league's average, with everyone fit. It can't judge roles, partnerships or how a "
                 "formation plays, so close scores mean very little.")]
    return out
