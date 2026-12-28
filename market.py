"""Suggests signings: where the squad is weak next to its league rivals, and which realistic players would improve it.

save_export.market() decides who is realistic (budget, wages, reputation, work permits). This ranks them with the same
position ratings the team picker uses. Potential and other hidden values are never used.
"""
from statistics import mean

import picker
from reader import parse_positions

KNOWS = .85  # familiarity needed to count as able to play a position (about 14 of 20)
CLEAR, SOME = 1.0, .4  # rating points (on the 1-20 scale) that make a clear upgrade, or an upgrade worth having


def quality(p, code):
    """How good a player is in a position, ignoring current fitness and form."""
    return picker.role_rating(p, code) * picker.familiar(p, code)


def _codes(p):
    return parse_positions(p["position"]) & picker.WEIGHTS.keys()


def needs(players, rivals, shape):
    """One entry per position in the shape, weakest first, ranked against every other club in the league."""
    clubs = {}
    for r in rivals:
        clubs.setdefault(r["team"], []).append(r)
    slots = {}
    for s in shape:
        slots[s] = slots.get(s, 0) + 1
    ours = [p for p in players if p.get("attrs") and p["senior"]]
    left, out = list(ours), []
    level = lambda ps, code, n: mean(sorted((quality(p, code) for p in ps), reverse=True)[:n])
    # The best eleven when everyone is fit, so one good player isn't counted in two positions.
    xi = picker.pick_xi([p | {"hurt": None, "badge": "", "con": 1, "shp": 1, "fatigue": None, "mor": 1, "form": None} for p in ours], shape)
    names, plays = {p["name"] for _, p, _ in xi}, {p["name"]: s for s, p, _ in xi}
    left = [p for p in ours if p["name"] not in names]
    for slot, n in slots.items():
        code = next(iter(parse_positions(slot)))
        starters = sorted(((quality(p, code), p["name"]) for s, p, _ in xi if s == slot), reverse=True)
        cover = max(((quality(p, code), p["name"]) for p in left), default=(0, None))
        # Real cover: knows the position and isn't already first choice in another one.
        spare = [quality(p, code) for p in left if picker.familiar(p, code) >= KNOWS]
        state = "none" if not spare else "weak" if max(spare) < starters[-1][0] - CLEAR else "good"
        mine = mean(q for q, _ in starters)
        better = sum(level(ps, code, n) > mine for ps in clubs.values() if len(ps) >= n)
        out.append({"slot": slot, "code": code, "starter": starters[-1], "cover": cover, "rank": better + 1, "of": len(clubs) + 1, "count": n, "spare": len(spare), "state": state,
                    "depth": [{"name": p["name"], "age": p["age"], "rating": round(quality(p, code), 1), "expires": p["expires"], "on_loan": p["on_loan"],
                               "elsewhere": plays.get(p["name"]) if plays.get(p["name"]) != slot else None,
                               "first": p["name"] in {s[1] for s in starters}}
                              for p in sorted(ours, key=lambda p: (p["name"] not in {s[1] for s in starters}, -quality(p, code)))
                              if picker.familiar(p, code) >= KNOWS][:5]})
    return sorted(out, key=lambda x: -x["rank"])


def suggest(players, market, shape, each=3, loans=2, skip=(), ages=(17, 36)):
    """-> [{slot, rank, of, starter, signings: [...], loans: [...]}], weakest position first.
    Players you can afford on both fee and wages always come before those you can't."""
    found = needs(players, market["rivals"], shape)
    by_code = {n["code"]: n for n in found}
    for n in found:
        n["signings"], n["loans"] = [], []
    for t in market["targets"]:
        if t["uid"] in skip or not ages[0] <= t["age"] <= ages[1]:
            continue
        options = []
        for code in _codes(t) & by_code.keys():
            n, q = by_code[code], quality(t, code)
            gain, cover = q - n["starter"][0], q - n["cover"][0]
            if gain >= SOME:
                options.append((gain, code, f"{'clear upgrade' if gain >= CLEAR else 'upgrade'} on {n['starter'][1]}"))
            elif cover >= CLEAR and gain > -SOME:
                options.append((gain, code, f"level with {n['starter'][1]}" + (f", better cover than {n['cover'][1]}" if n["cover"][1] else "")))
        if not options:
            continue
        gain, code, why = max(options)
        later = t["how"] == "ending" and t["fee"] > market["budget"]  # only affordable once his contract is up
        extra = max((t["wage"] or 0) - market["wage_room"], 0)
        score = gain - .5 * t["ambitious"] - .5 * bool(extra) - .5 * later
        by_code[code]["loans" if t["how"] == "loan" else "signings"].append(
            {k: t.get(k) for k in ("uid", "name", "age", "club", "how", "fee", "wage", "wage_guess", "until", "ambitious", "unwanted", "position", "namesakes")}
            | {"why": why, "gain": round(gain, 2), "score": round(score, 2), "rating": round(quality(t, code), 1), "over_wage": extra, "later": later, "affordable": not extra and not later})
    for n in found:
        for k, limit in (("signings", each), ("loans", loans)):
            n[k] = sorted(n[k], key=lambda t: (not t["affordable"], -t["score"]))[:limit]
        n["starter_name"] = n["starter"][1]
        n["starter"], n["cover"] = n["starter"][1], n["cover"][1]
    return found


def bill(targets, market):
    """What signing all of these would cost together. -> {fees, wages, fee_left, wage_left, unknown}"""
    fees, wages = sum(t["fee"] for t in targets), sum(t["wage"] or 0 for t in targets)
    return {"fees": fees, "wages": wages, "fee_left": market["budget"] - fees, "wage_left": market["wage_room"] - wages,
            "unknown": sum(not t["wage"] for t in targets)}


def compare(target, starter, code, rivals, limit=14):
    """The attributes that matter most in a position. -> [(name, target, starter, league average)]"""
    w = (picker.LEARNED or {}).get("weights", {}).get(code) or picker.WEIGHTS[code]
    league = [r["attrs"] for r in rivals if picker.familiar(r, code) >= .98]
    return [(a.replace("_", " ").capitalize(), target["attrs"][a], starter["attrs"][a], mean(r[a] for r in league) if league else None)
            for a in sorted((a for a in w if w[a] > 0), key=lambda a: -w[a])[:limit]]


def warning(t):
    """The player database can hold several people with one name."""
    n = t.get("namesakes") or []
    return f"Not the {t['name']} at {' or '.join(n[:3])}. Check the club and age." if n else ""


def terms(t):
    """What it would take, in words."""
    pay = f"£{t['wage']:,} a week" if t["wage"] else "wage unknown"
    out = [{"free": "free agent", "loan": f"loan from {t['club']}", "ending": f"{t['club']}, contract ends {t['until']}, "
            + (f"over budget before then (valued at £{t['fee']:,})" if t["later"] else f"valued at £{t['fee']:,}"),
            "fee": f"{t['club']}, valued at £{t['fee']:,}"}[t["how"]], ("roughly " if t.get("wage_guess") else "on ") + pay if t["wage"] else pay]
    if t["over_wage"]:
        out.append(f"£{t['over_wage']:,} a week over your spare wages" + (" if you pay it all" if t["how"] == "loan" else ""))
    if t["unwanted"] and t["how"] != "free":
        out.append("not in their plans")
    if t["ambitious"]:
        out.append("may want a bigger club")
    return out
