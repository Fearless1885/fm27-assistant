"""What to do now, and the card for one player. Pure text building: no reading or saving here."""
from statistics import mean

import market
import picker
import rotation
import ui
from reader import parse_positions
from ui import grid, head, muted, para

DONE_FOR = 28  # in-game days before advice marked done may come back
WAIT = 30  # in-game days before trying again after a refusal. A rough guess: the save doesn't hold the real date
REFUSED = {"contract": "Rejected your contract", "club": "His club said no"}


def advice(changes, opponent, sessions, notes, plan, marks, retry=(), deals=(), ahead=(), young=()):
    """Everything worth doing, most urgent first. -> [{key, kind, title, why, go, colour}]
    Keys for match advice name the match, so marking one only hides it for that match."""
    out, game = [], (opponent or {}).get("date", "")

    def add(key, kind, title, why, go, colour=ui.LINE):
        out.append({"key": key, "kind": kind, "title": title, "why": why[:1].upper() + why[1:], "go": go, "colour": colour})

    for s in [s for s in changes if not s["close"]][:2]:
        add(f"{game}|swap|{s['in']}|{s['out']}", "Team", f"Start {s['in']} for {s['out']}, {s['slot']}", s["why"] + ".", "go:next",
            ui.POOR if "injured" in s["why"] else ui.FAIR)
    for m in [m for m in ahead if m["rest"]][:1]:
        f, names = m["fixture"], [r["out"] for r in m["rest"]]
        add(f"{f['date']}|rest|{'|'.join(names)}", "Fitness", f"Rest {rotation.names_of(names)} against {f['opponent']}",
            (f"{m['gap']} days after the match before. " if m["gap"] else "") + ". ".join(
                f"{r['out']} should be {rotation.about(r['fit'])} fit by then, so start {r['in']}" for r in m["rest"][:2]) + ".", "go:next", ui.FAIR)
    for d in [d for d in deals if d["group"] == "now" and d["urgent"]][:2]:
        add(f"deal|{d['uid']}", "Contracts", f"Decide on {d['name']}", d["text"], "go:contracts", ui.POOR)
    for t in ((opponent or {}).get("read") or {}).get("tips", [])[:1]:
        add(f"{game}|tip|{t['change']}", "Tactics", t["change"], t["why"], "go:next")
    for s in sessions[:1]:
        add(f"train|{s['key']}", "Training", s["change"], s["why"], "go:training", ui.FAIR)
    for n in notes[:1]:
        title, _, why = n.partition(": " if ": " in n else ". ")
        add(f"note|{title}", "Fitness" if "minutes" in n else "Training", title, why, "go:training", ui.FAIR)
    for d in [d for d in deals if d["group"] == "now" and not d["urgent"]][:1]:
        add(f"deal|{d['uid']}", "Contracts", f"Open contract talks with {d['name']}", d["text"], "go:contracts", ui.FAIR)
    for r in [r for r in young if r["pro"] or r["group"] == "ready"][:1]:
        add(f"youth|{r['uid']}|{r['group']}", "Youth", f"Keep hold of {r['name']}" if r["pro"] else f"Give {r['name']} a chance", f"{r['age']}, {picker.SLOT[r['code']]}. {r['text']}", "go:youth", ui.FAIR if r["pro"] else ui.LINE)
    for uid, m in list(retry)[:2]:
        slot = next((n["slot"] for n in plan for t in n["signings"] + n["loans"] if t["uid"] == uid), None)
        add(f"retry|{uid}|{m['until']}", "Signings", f"Try {m['name']} again", f"{REFUSED[m['status']]} on {m['since']}. Your reminder was for {m['until']}.",
            f"pos:{slot}" if slot else "go:planner")
    weak = next((n for n in plan if n["signings"] or n["loans"]), None)
    if weak:
        ours = [t for t in weak["signings"] + weak["loans"] if marks.get(t["uid"], {}).get("status") == "short"]
        t = (ours or weak["signings"] or weak["loans"])[0]
        add(f"sign|{weak['slot']}|{t['uid']}", "Signings", f"Strengthen {weak['slot']}: look at {t['name']}",
            f"your first choice is {ui.nth(weak['rank'])} of {weak['of']} in the league. {t['name']} is {t['age']}, {', '.join(market.terms(t))}.",
            f"pos:{weak['slot']}", ui.standing(weak["rank"], weak["of"]))
    return out


def hidden(settled, days_since):
    """Keys to leave out: ignored ones for good, done ones for a while."""
    return {k for k, (status, date) in settled.items() if status == "ignore" or 0 <= days_since(date) <= DONE_FOR}


def attribute_bars(attrs, average, key):
    """The attributes that matter most where he plays, each against the league."""
    bar = lambda v: ("<table width='100%' cellspacing='0' cellpadding='0'><tr>" + f"<td width='{v * 5}%' bgcolor='{ui.ACCENT}' style='font-size:3pt'>&nbsp;</td>"
                     + (f"<td width='{100 - v * 5}%' bgcolor='{ui.LINE}' style='font-size:3pt'>&nbsp;</td>" if v < 20 else "") + "</tr></table>")
    return grid([(a.replace("_", " ").capitalize(), bar(attrs[a]), ui.pill(attrs[a], ui.attribute_grade(attrs[a], average[a])), muted(f"league {average[a]:.0f}"))
                 for a in key], None, (2, 3), (125, None, 40, 80))


def rows(todo, start=0):
    """Advice as rows with a thin coloured edge. Links carry the row's number."""
    out = ""
    for i, t in enumerate(todo, start):
        out += (f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-bottom:9px'><tr><td width='3' bgcolor='{t['colour']}'></td>"
                f"<td style='padding-left:10px'>{muted(t['kind'])}<br><b>{ui.link(t['title'], t['go'], ui.TEXT)}</b><br>{ui.esc(t['why'])}<br>"
                + "&nbsp;&nbsp;&nbsp;".join((ui.link("Details", t["go"]), ui.link("Done", f"done:{i}"), ui.link("Ignore", f"ignore:{i}", ui.MUTED)))
                + "</td></tr></table>")
    return out


def card(p, shape, levels, rivals, matches, moved, deal=None):
    """Everything about one of our players. rivals: {code: average attributes in the league}"""
    code, now = picker.best_role(p, shape)
    level = lambda c: f"league average {levels[c]:.1f}" if levels and c in levels else ""
    out = [f"<table width='100%'><tr><td><span style=\"font: 15pt {ui.HEAD}\">{ui.esc(p['name'])}</span>&nbsp;&nbsp;{muted(p['age'])}</td>"
           f"<td align='right'>{ui.link('Close', 'close:', ui.MUTED)}</td></tr></table>", f"<p style='margin:0 0 8px 0'>{muted('Can play ' + p['position'])}</p>"]
    band = lambda v, good, poor: ui.GOOD if v >= good else ui.POOR if v < poor else ui.TEXT
    tint = lambda text, c: f"<span style='color:{c}'><b>{ui.esc(str(text))}</b></span>"
    facts = []
    if code:
        facts.append((f"Rating at {picker.SLOT[code]}", ui.pill(f"{now:.1f}", ui.level_grade(now, (levels or {}).get(code))), level(code)))
    played = [r["rating"] for m in matches[:5] for r in m["ratings"] if r["name"] == p["name"]]
    if played:
        facts.append(("Recent match ratings", "<span>" + "&nbsp;".join(ui.rated(v) for v in played) + "</span>", f"average {mean(played):.1f}, newest first"))
    facts.append(("Condition", tint(f"{p['condition'] // 100}%", band(p["condition"], 10001, 8000)), "injured lately, check in FM27" if p["hurt"] else ""))
    facts.append(("Match sharpness", tint(f"{p['sharpness'] // 100}%", band(p["sharpness"], 10001, 7000)), ""))
    if p["mor"] is not None:
        facts.append(("Morale", tint("Good" if p["mor"] >= .6 else "Fair" if p["mor"] >= .45 else "Poor", band(p["mor"], 2, .45)), ""))
    d = p.get("deal") or {}
    if d.get("loan_from"):
        facts.append(("On loan from", d["loan_from"], ""))
    else:
        facts.append(("Contract", p["expires"] or "?", f"£{int(p['wage']):,} a week" if p["wage"] else "trial" if d.get("trial") else ""))
    out.append(grid([(muted(a), b, muted(c)) for a, b, c in facts], None, (), (140, None, None)))
    if code and code in rivals:
        w = (picker.LEARNED or {}).get("weights", {}).get(code) or picker.WEIGHTS[code]
        key = sorted((a for a in w if w[a] > 0), key=lambda a: -w[a])[:14]
        gap = {a: p["attrs"][a] - rivals[code][a] for a in key}
        say = lambda pick: ", ".join(f"{a.replace('_', ' ')} {p['attrs'][a]}" for a in pick)
        best, worst = [a for a in sorted(key, key=lambda a: -gap[a]) if gap[a] >= 1][:4], [a for a in sorted(key, key=lambda a: gap[a]) if gap[a] <= -1][:4]
        out.append("<p style='margin:8px 0 4px 0'>" + (f"<b>Strengths</b> {ui.esc(say(best))}." if best else "No standout strengths for this league.") + "</p>")
        if worst:
            out.append(f"<p style='margin:0 0 4px 0'><b>Weaknesses</b> {ui.esc(say(worst))}.</p>")
    if code and code in rivals:
        out += [f"<p style='margin:10px 0 2px 0'><b>What matters most at {picker.SLOT[code]}</b></p>", attribute_bars(p["attrs"], rivals[code], key[:9])]
    if deal:
        out.append(para(("Contract advice:", deal["text"])))
    if moved and (moved["up"] or moved["down"]):
        out.append(f"<p style='margin:0 0 4px 0'><b>Recently</b> {ui.esc(', '.join(moved['up'] + moved['down']))}.</p>")
    t = p.get("retrain")
    if t:
        out.append(para(("Retraining:", f"{picker.SLOT[t['code']]} suits him best, rated {t['rating']:.1f} once trained ({level(t['code']) or 'no league figure'}). "
                         f"Familiarity {t['familiarity']} of 20, {t['effort']}. " + ("Worth considering, as he'd stand out more there." if t["gain"] >= market.SOME else
                         "No real gain over where he plays now, so only for cover.")
                         + (" At his age, learning a new position is likely to be slow." if p["age"] >= 30 and t["familiarity"] < 15 else ""))))
    return ui.build(out)


def league_attributes(rivals):
    """{position code: {attribute: league average}} from rivals who know the position."""
    out = {}
    for r in rivals:
        for c in parse_positions(r["position"]) & picker.WEIGHTS.keys():
            out.setdefault(c, []).append(r["attrs"])
    return {c: {a: mean(x[a] for x in v) for a in v[0]} for c, v in out.items() if len(v) >= 10}


def pick(p, slot, players, chosen, levels, matches, tried=False):
    """Why a player was picked in a position, and who else could play there."""
    code = next(iter(parse_positions(slot)))
    score = lambda q: picker.role_rating(q, code) * picker.familiar(q, code) if q.get("attrs") else picker.rating(q)
    others = sorted((q for q in players if q["name"] not in chosen and picker.available(q) and picker.fit(q, slot) >= .85), key=lambda q: -picker.value(q, slot))[:3]
    average = f"League average {levels[code]:.1f}. " if levels and code in levels and p.get("attrs") else ""
    who = lambda q: f"<b>{ui.link(q['name'], 'player:' + str(q['uid']), ui.TEXT)}</b>" if q.get("uid") else f"<b>{ui.esc(q['name'])}</b>"
    form = {q["name"]: [r["rating"] for m in matches[:5] for r in m["ratings"] if r["name"] == q["name"]] for q in (p, *others)}
    fit = lambda q: f"{q['condition'] // 100}% / {q['sharpness'] // 100}%" if q.get("attrs") else ""
    return [head(slot, average + ("Your pick." if tried else "Best overall for role, fitness and form.")),
            grid([(who(q), ui.pill(f"{score(q):.1f}", ui.level_grade(score(q), (levels or {}).get(code) if q.get("attrs") else None)),
                   ui.rated(mean(form[q["name"]])) if form[q["name"]] else "–", fit(q), "" if q is p else ui.link("Try", f"try:{q['name']}")) for q in (p, *others)],
                 ("Your pick, then the others" if tried else "Picked first, then the alternatives", "Rating", "Form", "Fit / sharp", ""), (1, 2, 3, 4), (None, 50, 45, 85, 30))]
