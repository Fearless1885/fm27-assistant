"""Your own players of 21 and under: how each compares with others the same age at your league rivals, and what to do next.
Uses only attributes and records a manager can see. Potential is hidden in the game, so it is never used."""
from datetime import datetime

import coach
import market
import picker
import ui
from report import names
from ui import grid, head, link, muted, note, para

FEW = 20  # players of one age needed for a fair comparison; with fewer, a year either side is added
USABLE, CLOSE, FAR = -.5, -1.2, -2.5  # rating against the league's average: could start, could cover, too far off for a loan to a decent club
AHEAD, FAIR, BEHIND = .6, .35, .25  # share of the same age they are better than
SLIP, GROW = -5, 4  # attribute points since the earlier save worth pointing out
ENDING = 12  # months left when a decision on the deal is due


def _peers(peers, shape, levels):
    """{age: [rating against the league's average, best position]}"""
    out = {}
    for p in peers:
        code, q = picker.best_role(p, shape)
        if code and code in levels:
            out.setdefault(p["age"], []).append(q - levels[code])
    return out


def advice(found, players, rivals, shape, levels, now):
    """found: the youth part of the market file. players: the first-team squad. -> [{uid, name, age, code, rating, gap, beats, group, text, moved, ...}], best for their age first
    group: first, ready, loan, away, grow, wait, go"""
    if not found or not levels:
        return []
    ages, out = _peers(found["peers"], shape, levels), []
    seniors = {p["uid"]: p for p in players if p.get("senior") and p.get("attrs") and not (p.get("deal") or {}).get("trial")}
    spots = {}
    for s in shape:
        c = next(iter(market.parse_positions(s)))
        spots[c] = spots.get(c, 0) + 1
    before = {int(k): v for k, v in found["before"].items()}
    moves = {p["uid"]: next(iter(coach.progress([p], before)), None) for p in found["players"]}
    train = {f["name"]: f for f in coach.focus([p | {"senior": True, "on_loan": False} for p in found["players"]], {"rivals": rivals}, limit=99)}
    for p in found["players"]:
        code, q = picker.best_role(p, shape)
        if not code or code not in levels:
            continue
        gap, same = q - levels[code], ages.get(p["age"], [])
        if len(same) < FEW:
            same = [g for a in (p["age"] - 1, p["age"], p["age"] + 1) for g in ages.get(a, [])]
        beats = sum(g < gap for g in same) / len(same) if len(same) >= 10 else None
        better = [s for u, s in seniors.items() if u != p["uid"] and picker.familiar(s, code) >= market.KNOWS and market.quality(s, code) > q]
        better.sort(key=lambda s: -market.quality(s, code))
        d, slot, moved = p["deal"] or {}, picker.SLOT[code], moves[p["uid"]]
        months = (datetime.fromisoformat(d["end"]).date() - now).days / 30.4 if d.get("end") else 99
        ends = datetime.fromisoformat(d["end"]).strftime("%B %Y") if d.get("end") else ""
        used, share = code in spots, beats if beats is not None else .5
        next_up = used and len(better) <= spots[code] and gap >= CLOSE
        soon = months <= ENDING
        first = p["squad"] == 0
        tell = []
        if p["away"]:
            group = "away"
            tell.append(f"At {p['away']}" + (f" until {p['back']}" if p["back"] else "") + (f". The save shows only {p['minutes']} minutes so far, so check they are playing." if p["minutes"] < 180 else ". Getting games, so leave them there."))
        elif first and (gap >= USABLE or p["minutes"] >= 270):
            group = "first"
            tell.append("Getting regular games. Keep it up." if p["minutes"] >= 270 else "Good enough to play, but not match fit. Build up in reserve games first." if p["condition"] < 8000 or p["sharpness"] < 5000
                        else "Good enough to play, but hasn't played yet. Start with minutes off the bench." if not p["minutes"]
                        else "Good enough to play more. Look for chances off the bench.")
        elif gap >= USABLE or next_up:
            group = "ready"
            tell.append((f"Next in line at {slot}" if len(better) == spots.get(code) and used else f"As good as your first choice at {slot}" if used and len(better) < spots[code] else f"Near your league's level at {slot}")
                        + ". Give minutes off the bench.")
        elif share < BEHIND and p["age"] >= 18:
            group = "go" if soon else "wait"
            tell.append("Well behind others the same age. " + (f"The deal ends in {ends}. Let it run out unless that changes by spring." if soon else f"Under contract until {ends}, so look again next summer."))
        elif share >= AHEAD and p["age"] >= 18 and gap >= FAR and code != "GK":
            group = "loan"
            tell.append(f"Ahead for their age, but behind {names([s['name'] for s in better[:2]])} at {slot}. Loan out for senior games." if better else "Ahead for their age. Loan out for senior games.")
        elif share >= AHEAD:
            group = "grow"
            tell.append("Ahead for their age. Keep in training and give friendly minutes.")
        elif share >= FAIR:
            group = "wait"
            tell.append("About right for their age.")
        else:
            group = "wait"
            tell.append("A little behind for their age." + (" Too early to judge." if p["age"] <= 17 else ""))
        pro = soon and group != "go" and share >= AHEAD
        if pro:
            tell.append(f"The {'youth ' if p['terms'] == 'YOUTH' else ''}deal ends in {ends}. Offer new terms before a bigger club does.")
        if moved and moved["net"] <= SLIP:
            tell.append(f"Slipping: down in {len(moved['down'])} attributes. Check morale, training and playing time.")
        elif moved and moved["net"] >= GROW:
            tell.append(f"Improving: {', '.join(moved['up'][:3])}.")
        focus = train.get(p["name"])
        out.append({"uid": p["uid"], "name": p["name"], "age": p["age"], "code": code, "rating": q, "gap": gap, "beats": beats, "group": group, "text": " ".join(tell), "moved": moved, "pro": pro,
                    "slipping": bool(moved and moved["net"] <= SLIP), "focus": focus and focus["focus"], "apps": p["apps"], "minutes": p["minutes"], "rated": p["rated"]})
    return sorted(out, key=lambda r: (-(r["beats"] if r["beats"] is not None else .5), -r["gap"]))


GROUPS = (("ready", "Ready for minutes", "good enough to help the first team now"), ("loan", "Loan out", "need senior football"), ("first", "In your first-team squad", ""),
          ("away", "Out on loan", ""), ("grow", "Keep developing", ""), ("wait", "No hurry", ""), ("go", "Consider letting go", ""))
FOLDED = {"wait": "players there is no hurry over", "go": "players to consider letting go"}


def grade(beats):
    return "plain" if beats is None else ui.grade(beats, .9, AHEAD, FAIR, .15)


def page(rows, since, more):
    """The Youth watch page. more(key, title, parts): something folded away"""
    if not rows:
        return [para("Save your game in FM27 and your young players appear here.")]

    def table(group):
        cells = []
        for r in (r for r in rows if r["group"] == group):
            age = (f"Better than every {r['age']}-year-old at your rivals. " if r["beats"] == 1 else f"Better than {r['beats']:.0%} of {r['age']}-year-olds at your rivals. ") if r["beats"] is not None else ""
            games = f"{r['apps']} match{'es' if r['apps'] != 1 else ''}, {r['minutes']} minutes" + (f", averaging {r['rated']:.1f}" if r["rated"] else "") + "." if r["apps"] else "No matches yet this season."
            cells.append((f"<b>{link(r['name'], 'player:' + str(r['uid']), ui.TEXT)}</b>, {r['age']}&nbsp;&nbsp;{muted(picker.SLOT[r['code']])}<br>{ui.esc(r['text'])}<br>"
                          + muted(age + games + (f" Train: {r['focus'].lower()}." if r["focus"] and group != "go" else "")), ui.pill(f"{r['rating']:.1f}", grade(r["beats"]))))
        return grid(cells, None, (1,), (None, 45))
    have = {}
    for r in rows:
        have[r["group"]] = have.get(r["group"], 0) + 1
    ahead, slipping = sum((r["beats"] or 0) >= AHEAD for r in rows), [r for r in rows if r["slipping"]]
    facts = [(muted("Young players"), f"{len(rows)}, {ahead} of them ahead for their age")]
    if slipping:
        facts.append((muted("Slipping"), "<span>" + ", ".join(f"<b>{link(r['name'], 'player:' + str(r['uid']), ui.TEXT)}</b>" for r in slipping[:4]) + "</span>"))
    out = [head("Your young players", "21 and under"), grid(facts, None, (), (130, None))]
    for group, title, about in GROUPS:
        if group in have:
            out += more(f"youth.{group}", f"{have[group]} {FOLDED[group]}", [head(title, about), table(group)]) if group in FOLDED and have[group] > 1 else [head(title, about), table(group)]
    out.append(note("Colours compare each player with others the same age at your league rivals, not with your first team." + (f" Progress is since {since}." if since else "")
                    + " Matches include friendlies and youth games the save keeps. Potential is hidden in the game, so it isn't used."))
    return out
