"""The swap checker: what one player for another does to the team, with the fitness each will have on the day."""
from statistics import mean

import picker
import rest as resting
import rotation
import ui
from reader import parse_positions
from ui import grid, head, link, muted, note

LITTLE = .3  # rating points: a smaller difference than this is too close to call
KNOWS, COULD = .85, .7  # how well someone must know a position to be suggested there, or at least listed
SHOWN = 4


def arrange(names, spot, name, slots, by, pool):
    """Put a player in a position. If he is already in the team, whoever has that position takes his old one, or the best free player if he can't play there."""
    out = list(names)
    if name in out:
        at, old = out.index(name), out[spot]
        if picker.fit(by[old], slots[at]) < COULD:
            free = [p for p in pool if p["name"] not in names and picker.available(p)]
            old = max(free, key=lambda p: picker.value(p, slots[at]))["name"] if free else old
        out[at] = old
    out[spot] = name
    return out


def undo(names, first, spot):
    """Go back to the suggestion in one position, and in any other that would leave a player in the team twice."""
    out = list(names)
    while True:
        out[spot], again = first[spot], [i for i, n in enumerate(out) if n == first[spot] and i != spot]
        if not again:
            return out
        spot = again[0]


def strength(names, slots, by):
    return sum(picker.value(by[n], s) for n, s in zip(names, slots))


def _form(p, matches):
    got = [r["rating"] for m in matches[:5] for r in m["ratings"] if r["name"] == p["name"]]
    return mean(got) if got else None


def quality(p, slot):
    code = next(iter(parse_positions(slot)))
    return picker.role_rating(p, code) * picker.familiar(p, code) if p.get("attrs") else picker.rating(p)


def reason(new, old, slot, matches=()):
    """Where two players differ enough to matter, in words."""
    if not (new.get("attrs") and old.get("attrs")):
        return ""
    out, a, b = [], quality(new, slot), quality(old, slot)
    if abs(a - b) >= .2:
        out.append(f"{'better' if a > b else 'weaker'} there, {a:.1f} against {b:.1f}")
    if picker.fit(new, slot) < .95 <= picker.fit(old, slot):
        out.append("less used to the position")
    for key, least, up, down in (("condition", 5, "fresher", "more tired"), ("sharpness", 10, "sharper", "less sharp")):
        a, b = new[key] // 100, old[key] // 100
        if abs(a - b) >= least:
            out.append(f"{up if a > b else down}, {a}% against {b}%")
    a, b = _form(new, matches), _form(old, matches)
    if a and b and abs(a - b) >= .4:
        out.append(f"{'better' if a > b else 'worse'} form, {a:.1f} against {b:.1f}")
    text = "; ".join(out) or "little between them"
    return text[0].upper() + text[1:] + "."


def options(names, slots, spot, by, pool):
    """Everyone who could take a position, best for the team first. -> [{name, gap, fit, now: the position he has in the team, if any, fill: who would take that}]"""
    out, base = [], strength(names, slots, by)
    for p in pool:
        at = names.index(p["name"]) if p["name"] in names else None
        if p["name"] == names[spot] or not picker.available(p) or picker.fit(p, slots[spot]) < COULD or at is not None and slots[at] == slots[spot]:
            continue
        after = arrange(names, spot, p["name"], slots, by, pool)
        if at is None or picker.fit(by[after[at]], slots[at]) >= COULD:
            out.append({"name": p["name"], "gap": strength(after, slots, by) - base, "fit": picker.fit(p, slots[spot]), "now": None if at is None else slots[at],
                        "fill": None if at is None else after[at]})
    return sorted(out, key=lambda o: (o["fit"] < KNOWS, -o["gap"]))


def badge(gap):
    return ui.pill(f"{gap:+.1f}".replace("-0.0", "0.0").replace("+0.0", "0.0"), ui.grade(gap, 1, LITTLE, -LITTLE, -1))


def position(names, slots, spot, by, pool, levels, matches, who, more, tried=False):
    """The player in one position, and what each alternative would change."""
    slot, p, found = slots[spot], by[names[spot]], options(names, slots, spot, by, pool)
    level = (levels or {}).get(next(iter(parse_positions(slot)))) if p.get("attrs") else None

    def row(q, change, last, about=""):
        form = _form(q, matches)
        return ("<span>" + who(q["name"]) + (f"<br>{muted(about)}" if about else "") + "</span>", ui.pill(f"{quality(q, slot):.1f}", ui.level_grade(quality(q, slot), level)),
                ui.rated(form) if form else "–", f"{q['condition'] // 100}% / {q['sharpness'] // 100}%" if q.get("attrs") else "", change, last)
    other = lambda o: row(by[o["name"]], badge(o["gap"]), link("Try", f"try:{o['name']}"), f"{o['fill'].split()[-1]} to {o['now']}" if o["now"] else "" if o["fit"] >= KNOWS else "less used to it")
    top = [o for o in found if o["fit"] >= KNOWS][:SHOWN]
    rest = [o for o in found if o not in top]
    widths, right = (None, 50, 45, 85, 45, 30), (1, 2, 3, 4, 5)
    return [head(slot, (f"League average {level:.1f}. " if level else "") + ("Your pick." if tried else "Best overall for role, fitness and form.")),
            grid([row(p, "", "")] + [other(o) for o in top], ("Your pick, then the others" if tried else "Picked first, then the alternatives", "Rating", "Form", "Fit / sharp", "Team", ""), right, widths),
            *(more("next.others", f"{len(rest)} more who could play there", [grid([other(o) for o in rest], None, right, widths)]) if rest else [])]


def verdict(total):
    return "About as strong as the suggested team." if abs(total) < LITTLE else f"{'Stronger' if total > 0 else 'Weaker'} than the suggested team, {total:+.1f}."


def yours(names, first, slots, by, matches, who):
    """What the user's own changes do, one by one and together."""
    changed = [i for i, n in enumerate(names) if n != first[i]]
    if not changed:
        return []
    rows = []
    for i in changed:
        new, old = by[names[i]], by[first[i]]
        warn = " Too tired to last the match." if new.get("attrs") and new["condition"] < rotation.WORN * 1e4 else f" {new['name'].split()[-1]} {resting.tires(new)}, so plan to make a change after an hour." if resting.tires(new) else ""
        rows.append((f"<span>{who(new['name'])} for {who(old['name'])}, {slots[i]}<br>{muted(reason(new, old, slots[i], matches) + warn)}</span>",
                     badge(picker.value(new, slots[i]) - picker.value(old, slots[i])), link("Undo", f"undo:{i}")))
    return [head("Your changes", verdict(strength(names, slots, by) - strength(first, slots, by))), grid(rows, None, (1, 2), (None, 50, 40)),
            "<p>" + link("Back to the suggested team", "try:") + "</p>", note("In rating points, from ability in the position, fitness and form. It can't judge partnerships or your tactics.")]
