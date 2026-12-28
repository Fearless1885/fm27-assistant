"""Who to renew, sell or let go. Fixed rules on what a manager can see: rating against the league, age, wage, value and dates."""
from datetime import date, timedelta
from statistics import median, quantiles

import market
import picker
import ui
from ui import grid, head, link, muted, note, para

SOON, WINDOW = 6, 14  # months left: foreign clubs may talk to him, and when a new deal starts to matter
FRESH = 180  # days after signing before most players will talk about new terms again. A guess: the save doesn't say
NEAR = .5  # rating points either way that count as a similar player


def _day(d):
    return f"{d.day} {d:%b %Y}"


def _money(v):
    return f"£{round(v / 50) * 50:,}"


def _pay(rivals, known):
    """-> f(rating, code): (usual, top) weekly wage of similar players at rival clubs, or None if there are too few to go by.
    known: filled in as it goes, and worth keeping while the save is the same"""

    def pay(q, code):
        if code not in known:
            known[code] = [(market.quality(r, code), r["wage"]) for r in rivals if r.get("wage") and picker.familiar(r, code) >= market.KNOWS]
        near = [w for x, w in known[code] if abs(x - q) <= NEAR]
        return (median(near), quantiles(near, n=4)[2]) if len(near) >= 8 else None
    return pay


def _years(age, keeper, first=True):
    age -= 3 * keeper
    if not first:
        return "2 years" if age <= 21 else "1 year"
    return "3 years" if age <= 24 else "2 years" if age <= 29 else "1 or 2 years" if age <= 31 else "1 year"


def advice(players, rivals, shape, levels, now, decided=None, known=None):
    """-> [{uid, name, age, code, rating, grade, group, urgent, text, wage, offer, end}], most pressing first in each group.
    group: now, later, spring, sell, loan, settled, wait, leaving. decided: {uid: 'done' (asked, refused) or 'ignore' (not keeping)}"""
    decided, pay, out, ours = decided or {}, _pay(rivals, {} if known is None else known), [], []
    spots = {}
    for s in shape:
        c = next(iter(market.parse_positions(s)))
        spots[c] = spots.get(c, 0) + 1
    for p in players:
        d = p.get("deal")
        if not p.get("senior") or not p.get("attrs") or not d or not d["end"]:
            continue
        # Judge him where the formation could use him, at the position where he stands out most from the league.
        knows = [c for c in spots if picker.familiar(p, c) >= market.KNOWS]
        code = max(knows, key=lambda c: market.quality(p, c) - (levels or {}).get(c, 0)) if knows else picker.best_role(p, shape)[0]
        if code:
            ours.append((p, d, code, market.quality(p, code)))
    for p, d, code, q in ours:
        level, keeper = (levels or {}).get(code), code == "GK"
        gap = q - level if level is not None else 0
        # Loan players go back, so rank him only among those who are ours to keep.
        rank = 1 + sum(c == code and x > q for o, e, c, x in ours if not e["loan_from"])
        first, cover = rank <= spots.get(code, 0), code in spots and rank <= spots[code] + 1
        end, begun = date.fromisoformat(d["end"]), date.fromisoformat(d["start"]) if d["start"] else None
        months, usual, wage = (end - now).days / 30.4, pay(q, code), p["wage"] and int(p["wage"])
        old = p["age"] - 3 * keeper >= 32
        fresh = begun and (now - begun).days < FRESH
        value, slot = d["value"] or 0, picker.SLOT[code]
        role = f"First choice at {slot} among the players you own" if first else f"Cover at {slot}" if cover else f"{ui.nth(rank)} in line at {slot}" if code in spots else f"Plays at {slot}, which your formation doesn't use"
        offer = None
        if usual:
            offer = max(usual[1] if first else usual[0], 0)
            offer = min(offer, wage * 1.25) if wage and offer > wage else offer
        ask = f"Offer {_years(p['age'], keeper, first)}" + (
            "" if not usual else f" at up to {_money(offer)} a week." if not wage or offer > wage * 1.03 else
            f" without a rise: {_money(wage)} a week is already at the top of the range for this level." if wage >= usual[1] else f" at about the current {_money(wage)} a week.")
        ask = ask if ask.endswith(".") else ask + "."
        if d["trial"]:
            behind = max(((o["wage"] or 0, o) for o, e, c, x in ours if not e["loan_from"] and not e["trial"]
                          and picker.familiar(o, code) >= market.KNOWS and market.quality(o, code) < q - .2), key=lambda t: t[0], default=None)
            keep = code in spots and gap >= -.7 and (cover or behind)
            than = f", but rated above {behind[1]['name']} ({behind[1]['age']}, £{int(behind[0]):,} a week)" if behind and not first else ""
            group, text = "now", (f"No contract terms in the save, so this looks like a trial, ending {_day(end)}. " + (
                f"{role}{than}. Worth keeping. {ask}" if keep else f"{role}" + (", and well below your league's level. Let it end." if gap < -.7 else ", and no better than the players you have. Let it end unless you are short of cover.")))
            offer = offer if keep else None
        elif d["loan_from"]:
            back = date.fromisoformat(d["loan_end"]) if d["loan_end"] else None
            owned = [x for o, e, c, x in ours if c == code and not e["loan_from"]]
            better = gap >= -.3 and (not owned or q > max(owned))
            group, text = "loan", f"Back to {d['loan_from']}" + (f" on {_day(back)}" if back else "") + ". " + (
                (f"Better than anyone you own at {slot}, so you'll need a replacement or a permanent deal. " if owned else f"You own nobody else at {slot}, so you'll need a replacement or a permanent deal. ")
                + (f"The contract there ends on {_day(end)}, so there may be no fee by then." if (end - now).days <= 400 else f"Under contract there until {_day(end)}, so it would take a fee.") if better else
                "No need to plan for a permanent move.")
            offer = None
        elif decided.get(p["uid"]) == "ignore":
            group, text = "leaving", f"Your decision. " + (f"Valued at {_money(value)}, so try to sell before {_day(end)}." if value >= 5000 else f"The deal ends {_day(end)}.")
        elif not cover and gap < .3 and not (p["age"] <= 21 and gap >= -.7):
            dear = f" {_money(wage)} a week is a lot for this level (usually {_money(usual[0])})." if usual and wage and wage > usual[0] * 1.3 else ""
            group, text = "sell", f"{role}.{dear} " + (f"Sell while there is a fee: valued at {_money(value)}." if value >= 5000 and months > 1 else f"Let the deal run out on {_day(end)}.")
        elif months > WINDOW:
            group, text = "settled", f"Under contract until {_day(end)}."
        elif gap < -1:
            group, text = "spring", f"{role}, but well below your league's average. Look for someone better before offering anything."
        elif d["option"] and months > 2:
            n = d["option"]
            group, text = "later", f"{role}. No rush: you hold an option to add {n} year{'s' if n > 1 else ''}. Use it before {_day(end)}."
        elif d["option"]:
            group, text = "now", f"{role}. Use your option to extend before {_day(end)}."
        elif not first and not (p["age"] <= 23 and gap >= -.7):
            group, text = "spring", f"{role}."
        elif old and months > SOON:
            group, text = "later", f"{role}, but {p['age']}. Wait until the new year to see how the season goes, then offer {_years(p['age'], keeper)}."
        else:
            why = f"{role}." if first else f"{role}, and only {p['age']}."
            if months <= SOON:
                group, text = "now", f"{why} Only {max(round(months), 1)} month{'s' if round(months) > 1 else ''} left, so foreign clubs can already make an approach. {ask}" + (" It is a recent deal, so talks may be refused at first." if fresh else "")
            elif fresh:
                group, text = "later", f"{why} Signed {_day(begun)}, so may not want new terms yet. Try from {begun + timedelta(days=FRESH):%B %Y}. {ask}"
            else:
                group, text = "now", f"{why} {ask}"
        if group == "now" and decided.get(p["uid"]) == "done":
            group = "wait"
        urgent = group == "now" and ((end - now).days <= 14 or months <= SOON)
        out.append({"uid": p["uid"], "name": p["name"], "age": p["age"], "code": code, "rating": q, "grade": ui.level_grade(q, level), "group": group, "urgent": urgent,
                    "text": text, "wage": wage, "offer": offer, "end": end, "loan": bool(d["loan_from"]), "trial": d["trial"]})
    return sorted(out, key=lambda x: (not x["urgent"], x["end"] if x["urgent"] else date.max, -x["rating"]))


GROUPS = (("now", "Act now", ""), ("wait", "Asked and refused", "back under Act now after about four weeks"), ("later", "Decide later", "nothing to do yet"),
          ("sell", "Sell or let go", "more players than you need there"), ("leaving", "Not keeping", "your decision"), ("loan", "On loan to you", ""),
          ("spring", "Can wait until spring", "cover players: decide when you know who else is coming in"), ("settled", "Settled", ""))


def summary(rows, room):
    """The squad's wages, and what the advice would add to them."""
    ours = [r for r in rows if not r["loan"]]
    if not ours:
        return []
    ends = {}
    for r in ours:
        ends.setdefault((r["end"].year, r["end"].month), []).append(r)
    (y, m), most = max(ends.items(), key=lambda t: len(t[1]))
    out = [head("Your contracts"), grid([
        (muted("Players you own"), f"{len(ours)}, on £{sum(r['wage'] or 0 for r in ours):,} a week between them"),
        (muted("Biggest month"), f"{len(most)} deals end in {date(y, m, 1):%B %Y}"),
        (muted("Spare wages"), f"£{room:,} a week")], None, (), (130, None))]
    rise = sum(max((r["offer"] or 0) - (r["wage"] or 0), 0) for r in rows if r["group"] == "now" and r["offer"])
    if rise >= 50:
        out.append(para(f"Everything under Act now would add up to about {_money(rise)} a week" + (", which you can afford." if rise <= room else ", more than you have spare. Start at the top.")))
    return out


def page(rows, room, more):
    """The Contracts page. more(key, title, parts): something folded away"""
    if not rows:
        return [para("Save your game in FM27 and contract advice appears here.")]
    out = summary(rows, room)

    def table(group):
        cells = []
        for r in (r for r in rows if r["group"] == group):
            links = {"now": (link("Rejected", f"deal:done:{r['uid']}"), link("Not keeping", f"deal:ignore:{r['uid']}", ui.MUTED)),
                     "later": (link("Not keeping", f"deal:ignore:{r['uid']}", ui.MUTED),), "spring": (link("Not keeping", f"deal:ignore:{r['uid']}", ui.MUTED),),
                     "wait": (link("Ask again", f"deal:undo:{r['uid']}"),), "leaving": (link("Undo", f"deal:undo:{r['uid']}"),)}.get(group, ())
            about = f"{picker.SLOT[r['code']]}. " + (f"£{r['wage']:,} a week, " if r["wage"] and not r["loan"] else "") + (f"ends {_day(r['end'])}" if not r["loan"] else "on loan")
            cells.append((f"<b>{link(r['name'], 'player:' + str(r['uid']), ui.TEXT)}</b>, {r['age']}&nbsp;&nbsp;{muted(about)}<br>{ui.esc(r['text'])}"
                          + ("<br>" + "&nbsp;&nbsp;&nbsp;".join(links) if links else ""), ui.pill(f"{r['rating']:.1f}", r["grade"])))
        return grid(cells, None, (1,), (None, 45))
    have = {r["group"] for r in rows}
    if "now" not in have:
        out += [head("Act now"), para("Nothing needs a decision yet.")]
    for group, title, about in GROUPS:
        if group in have:
            n = sum(r["group"] == group for r in rows)
            fold = {"spring": f"{n} cover player{'s' if n > 1 else ''} who can wait until spring", "settled": f"{n} player{'s' if n > 1 else ''} with nothing to decide"}.get(group)
            out += more(f"contracts.{group}", fold, [head(title, about), table(group)]) if fold else [head(title, about), table(group)]
    out.append(note("Wages are compared with similar players at your league rivals. The save doesn't show what a player will ask for, whether they want to stay, or the retry date after a refusal."))
    return out
