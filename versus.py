"""Two players side by side: anyone in your squads or among the suggested signings."""
from statistics import mean

import market
import picker
import ui
from reader import parse_positions
from ui import grid, link, muted, note

KNOWS = market.KNOWS
CLOSE = .3  # rating points: less than this is too close to call
SHOWN = 10


def positions(a, b, shape=()):
    """Positions worth comparing them in, best first: ones both know, then ones either does."""
    used = {c for s in shape for c in parse_positions(s)}
    know = lambda p, c: picker.familiar(p, c)
    codes = [c for c in picker.WEIGHTS if max(know(a, c), know(b, c)) >= KNOWS]
    both = [c for c in codes if min(know(a, c), know(b, c)) >= KNOWS]
    return sorted(both or codes, key=lambda c: (c not in used, -market.quality(a, c) - market.quality(b, c)))


def weights(code):
    return {k: v for k, v in ((picker.LEARNED or {}).get("weights", {}).get(code) or picker.WEIGHTS[code]).items() if v > 0}


def edges(a, b, code, limit=3):
    """The attributes that put a ahead of b in a position, most telling first."""
    w = weights(code)
    ahead = [k for k in w if a["attrs"][k] > b["attrs"][k]]
    return sorted(ahead, key=lambda k: -w[k] * (a["attrs"][k] - b["attrs"][k]))[:limit]


def verdict(a, b, code):
    """-> [sentence]"""
    qa, qb = market.quality(a, code), market.quality(b, code)
    slot, (up, down) = picker.SLOT[code], ((a, b) if qa >= qb else (b, a))
    out = [f"Little between them at {slot}." if abs(qa - qb) < CLOSE else f"{up['name']} is {'much ' if abs(qa - qb) >= 1 else ''}better at {slot}."]
    for p, q in ((up, down), (down, up)):
        best = edges(p, q, code)
        if best:
            out.append(f"{p['name'].split()[-1]} leads on " + ", ".join(f"{k.replace('_', ' ')} ({p['attrs'][k]} to {q['attrs'][k]})" for k in best) + ".")
    for p in (a, b):
        if picker.familiar(p, code) < KNOWS:
            out.append(f"{p['name'].split()[-1]} doesn't really know the position, which is counted in the rating.")
    return out


def suggestions(p, code, squad, young, targets):
    """Who to compare someone with. -> [(heading, [players])]"""
    seen, out = {p["uid"]}, []
    for title, group, n in (("Your squad", squad, 5), ("Suggested signings", targets, 4), ("Youth", young, 3)):
        found = sorted((q for q in group if q.get("uid") and q["uid"] not in seen and q.get("attrs") and picker.familiar(q, code) >= KNOWS), key=lambda q: -market.quality(q, code))[:n]
        seen |= {q["uid"] for q in found}
        if found:
            out.append((title, found))
    return out


def _top(title):
    return (f"<table width='100%'><tr><td><span style=\"font: 15pt {ui.HEAD}\">{ui.esc(title)}</span></td>"
            f"<td align='right'>{link('Close', 'close:', ui.MUTED)}</td></tr></table>")


def choose(p, code, groups):
    """The first step: who to compare him with."""
    rows = [(muted(title), "<span>" + "<br>".join(f"{link(q['name'], 'versus:' + str(q['uid']))}&nbsp;&nbsp;{muted(str(q['age']) + ', rated ' + format(market.quality(q, code), '.1f'))}" for q in found) + "</span>")
            for title, found in groups]
    return ui.build([_top(f"Compare {p['name']}"), "<p style='margin:0 0 8px 0'>" + muted(f"Click another player on any page, or choose one below. Ratings are at {picker.SLOT[code]}.") + "</p>",
                     grid(rows, None, (), (125, None)) if rows else "", "<p>" + link(f"Back to {p['name']}", f"player:{p['uid']}") + "</p>"])


def page(a, b, code, codes, levels, league, matches, more):
    """The comparison itself. levels, league: the league's average rating and attributes by position"""
    average, typical = (levels or {}).get(code), (league or {}).get(code)
    form = [[r["rating"] for m in matches[:5] for r in m["ratings"] if r["name"] == p["name"]] for p in (a, b)]
    better = lambda x, y: f"<span style='color:{ui.GOOD}'><b>{x}</b></span>" if x > y else f"<span>{x}</span>"
    money = lambda p: f"£{int(p['wage']):,}" + (" *" if p.get("wage_guess") else "") if p.get("wage") else "?"
    fact = lambda label, f: (muted(label), f(a), f(b), "")
    rows = [(muted("Rating here"), *(ui.pill(f"{market.quality(p, code):.1f}", ui.level_grade(market.quality(p, code), average)) for p in (a, b)), f"{average:.1f}" if average else ""),
            fact("Age", lambda p: p["age"])]
    if any(form):
        rows.append((muted("Form, last 5 matches"), *(ui.rated(mean(f)) if f else "–" for f in form), ""))
    if any(p.get("condition") is not None for p in (a, b)):
        rows.append(fact("Fit / sharp", lambda p: f"{p['condition'] // 100}% / {p['sharpness'] // 100}%" if p.get("condition") is not None else "–"))
    rows.append(fact("Wage a week", money))
    if any(p.get("fee") for p in (a, b)):
        rows.append(fact("Fee, by value", lambda p: f"£{p['fee']:,}" if p.get("fee") else "–"))
    rows.append(fact("Contract ends", lambda p: {"free": "Free agent", "loan": "Loan only"}.get(p.get("how")) or p.get("until") or p.get("expires") or "–"))
    w = weights(code)
    key = sorted(w, key=lambda k: -w[k])
    attrs = [(k.replace("_", " ").capitalize(), better(a["attrs"][k], b["attrs"][k]), better(b["attrs"][k], a["attrs"][k]), muted(f"{typical[k]:.0f}") if typical else "") for k in key]
    widths, right = (None, 110, 110, 55), (1, 2, 3)
    who = lambda p: link(p["name"].split()[-1], f"player:{p['uid']}", ui.TEXT) if "how" not in p else f"<b>{ui.esc(p['name'].split()[-1])}</b>"
    pick = "&nbsp;&nbsp;&nbsp;".join(f"<b>{picker.SLOT[c]}</b>" if c == code else link(picker.SLOT[c], f"versus:at.{c}") for c in codes)
    notes = " ".join(t for t, on in (("* Wage estimated from similar players.", any(p.get("wage_guess") for p in (a, b))),) if on)
    return ui.build([_top(f"{a['name']} or {b['name']}"), f"<p style='margin:0 0 6px 0'>{muted('Compare at')}&nbsp;&nbsp;{pick}</p>" if len(codes) > 1 else "",
                     "<p style='margin:0 0 8px 0; line-height:125%'><b>" + ui.esc((said := verdict(a, b, code))[0]) + "</b> " + ui.esc(" ".join(said[1:])) + "</p>",
                     _names(who(a), who(b), widths), grid(rows, None, right, widths),
                     f"<p style='margin:10px 0 2px 0'><b>What matters most at {picker.SLOT[code]}</b>&nbsp;&nbsp;{muted('most important first')}</p>", grid(attrs[:SHOWN], None, right, widths),
                     *(more("card.attributes", f"{len(attrs) - SHOWN} less important attributes", [grid(attrs[SHOWN:], None, right, widths)]) if len(attrs) > SHOWN else []),
                     "<p style='margin-top:8px'>" + link("Compare with someone else", "versus:pick") + "</p>", note(notes) if notes else ""])


def _names(a, b, widths):
    return grid([("", f"<span>{a}</span>", f"<span>{b}</span>", muted("League"))], None, (1, 2, 3), widths)
