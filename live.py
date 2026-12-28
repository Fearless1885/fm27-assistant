"""What to do while a match is being played: reads FM27's match screen, and suggests changes. Rules, not AI.

Only pictures of the game's own window are used: the clock and score at the top, the squad strip along the bottom and, when they are on show, the match stats.
"""
import re

import cv2
import numpy as np

import market
import picker
import reader
import rest
import ui
from match import STATS, _cx, _cy, _key, _num, same_player
from reader import parse_positions

TOP, DOCK = .05, .845  # the clock's strip ends here and the squad strip starts here, as parts of the window's height
SPOT = r"GK|D[RLC]|WB[RL]|DM|M[RLC]|AM[RLC]|STC"
LEGS = {0: "fresh", 1: "fine", 2: "tiring", 3: "exhausted"}
FEW = 3  # suggestions shown at once
SENSE = 2.0  # rating points below the man he replaces at which a change stops making sense
_dock, _panel = None, None  # where things were last found, so that later looks are quick


# --- reading (in the helper process)

def bar(img, part=1.0):
    """The clock and score, top middle."""
    H, W = img.shape[0] / part, img.shape[1]
    return img[:int(H * min(TOP, part)), int(W * .4):int(W * .62)].copy()


def read_bar(strip):
    """-> {minute, clock, home, away, score} or None if no match is being played"""
    square = reader._square(strip)
    words = [w for w in reader.ocr_words(square, min(1.0, 640 / square.shape[1])) if len(w[4].strip()) > 1]
    score = next(((w, m) for w in words if (m := re.fullmatch(r"\W*(\d{1,2})\s*[-–]\s*(\d{1,2})\W*", w[4]))), None)
    time = next((m for w in words if (m := re.search(r"\b(\d{1,3}):(\d\d)\b", w[4]))), None)
    if not score or not time or int(time[1]) > 130:
        return None
    s, m = score
    left = [w for w in words if w[2] <= s[0] and re.fullmatch(r"[^\W\d_]{2,4}", w[4].strip())]
    right = [w for w in words if w[0] >= s[2] and re.fullmatch(r"[^\W\d_]{2,4}", w[4].strip())]
    if not left or not right:
        return None
    return {"minute": int(time[1]), "clock": time[0], "home": max(left)[4].strip().upper(), "away": min(right)[4].strip().upper(), "score": [int(m[1]), int(m[2])]}


def _legs(cell):
    """How tired a player is, from the colour of his heart. 0 green to 3 red, or None if there is no heart"""
    hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV)
    on = hsv[(hsv[..., 1] > 120) & (hsv[..., 2] > 110)]
    if len(on) < 25:
        return None
    hue = float(np.median(on[:, 0]))
    return 0 if 55 <= hue < 95 else 1 if 31 <= hue < 55 else 2 if 14 <= hue < 31 else 3 if hue < 14 or hue > 165 else None


def _find_dock(strip):
    """Where each player's box is -> (pitch, [centres], (three lines of text), subs box)"""
    words = reader.ocr_words(strip, 1.0)
    H = strip.shape[0]
    tags = [w for w in words if re.match(rf"({SPOT}|sub\s*\d)(?![a-z])", w[4].strip(), re.I) and _cy(w) < H * .3]
    left = next((w for w in words if re.search(r"\d\s*/\s*\d\s*subs", w[4], re.I)), None)
    if len(tags) < 9:
        return None
    y = float(np.median([_cy(w) for w in tags]))
    marks = [w for w in words if re.fullmatch(r"\d[.,]\d", w[4].strip()) and _cy(w) > H * .6]
    names = [w for w in words if re.search(r"[^\W\d_]{3}", w[4]) and H * .42 < _cy(w) < H * .72]
    if len(marks) < 7 or len(names) < 7:
        return None
    xs = sorted(_cx(w) for w in names)
    pitch = float(np.median(np.diff(xs)))
    near = [d for d in np.diff(xs) if abs(d - pitch) < pitch * .12]
    pitch = float(np.mean(near)) if near else pitch
    return pitch, xs, (y, float(np.median([_cy(w) for w in names])), float(np.median([_cy(w) for w in marks]))), left and tuple(int(v) for v in left[:4])


def read_dock(strip):
    """Your players, from the strip along the bottom -> {subs left, on: [{slot, name, rating, legs}], bench: [...]} or None if it isn't there"""
    global _dock
    for fresh in (False, True):
        if fresh or _dock is None or _dock[0] != strip.shape:
            _dock, found = None, _find_dock(strip)
            if not found:
                return None
            _dock = (strip.shape, found)
            fresh = True
        pitch, xs, (y1, y2, y3), subs = _dock[1]
        h = strip.shape[0]
        cut = lambda x, y, wide, tall: strip[max(0, int(y - tall * h)):int(y + tall * h), max(0, int(x - wide * pitch)):int(x + wide * pitch)]
        cells = [c for x in xs for c in (cut(x, y1, .42, .085), cut(x, y2, .5, .085), cut(x, y3, .17, .07))]
        if subs:
            cells.append(strip[subs[1] - 2:subs[3] + 2, max(0, subs[0] - 4):subs[2] + 8])
        texts = [t for t, _ in reader.recognise([reader._fit(c) for c in cells])]
        on, bench = [], []
        for i, x in enumerate(xs):
            tag, name, mark = texts[i * 3:i * 3 + 3]
            tag, name = re.sub(r"\s+", " ", tag.strip()), name.strip(" .-_|")
            m = re.match(rf"({SPOT})(?![A-Z])", tag.upper())
            rating = re.search(r"\b(10|\d)[.,](\d)\b", mark)
            if not re.search(r"[^\W\d_]{2}", name):
                continue
            row = {"slot": m[1] if m else None, "name": name, "rating": float(f"{rating[1]}.{rating[2]}") if rating else None,
                   "legs": _legs(cut(x - .35 * pitch, y3, .13, .09))}
            if m:
                on.append(row if rating else row | {"legs": None})  # his mood is showing in its place for a moment
            elif re.match(r"sub", tag, re.I):
                bench.append(row)
        if len(on) >= 7:
            n = re.search(r"(\d)\s*/\s*(\d)", texts[-1]) if subs else None
            return {"subs": int(n[1]) if n else None, "on": on, "bench": bench}
        if fresh:
            break
    _dock = None
    return None


def _find_panel(img):
    """Where each stat's two numbers are, on the page with a column of stats for each team -> {stat: [(label box, number box), ...]} or None"""
    words = reader.ocr_words(img, .6)
    found = {}
    for w in words:
        k = _key(w[4], STATS)
        if k and k != "distance":
            found.setdefault(k, []).append(w)
    out, h = {}, None
    for k, ws in found.items():
        ws.sort()
        boxes = []
        for w in ws:
            h = w[3] - w[1]
            same = [v for v in words if v[0] > w[2] and v[0] - w[2] < h * 9 and abs(_cy(v) - _cy(w)) < h * .5 and _num(v[4]) is not None]
            if same:
                v = min(same)
                boxes.append((w[:4], (v[2] - h * 2.6, _cy(v) - h * .55, v[2] + h * .45, _cy(v) + h * .55)))
        if len(boxes) == 2:
            out[k] = boxes
    return out if len(out) >= 4 else None


def read_panel(img, search):
    """The match stats if that page is on show -> {stat: [home, away]}. search: look for them if we don't know where they are, which takes seconds"""
    global _panel
    if _panel is None or _panel[0] != img.shape:
        found = _find_panel(img) if search else None
        if not found:
            return {}
        _panel = (img.shape, found)
    keys = list(_panel[1])
    crop = lambda b: reader._fit(img[max(0, int(b[1])):int(b[3]) + 1, max(0, int(b[0])):int(b[2]) + 1])
    first = _panel[1][keys[0]][0][0]
    if _key(reader.recognise([crop(first)])[0][0], STATS) != keys[0]:  # a highlight is playing, or another page is open
        return {}
    # Only the bright digits: FM27 draws a faint box around the better number, which reads as another digit.
    texts = iter(reader.recognise([cv2.convertScaleAbs(cv2.subtract(crop(b), (140, 140, 140, 0)), alpha=2.2) for k in keys for _, b in _panel[1][k]]))
    out = {}
    for k in keys:
        pair = [_num(next(texts)[0]) for _ in range(2)]
        if None not in pair:
            out[k] = pair
    return out


def read(img, search=False):
    """Everything on FM27's match screen, or None if no match is being played"""
    now = read_bar(bar(img))
    if not now:
        return None
    H = img.shape[0]
    return now | {"squad": read_dock(img[int(H * DOCK):].copy()), "stats": read_panel(img[int(H * TOP):int(H * DOCK)].copy(), search)}


# --- advice

def _find(name, players):
    """The player a surname on the strip belongs to."""
    hits = [p for p in players if same_player(name, p["name"]) or name.lower() == p["name"].split()[-1].lower()]
    return hits[0] if len(hits) == 1 else next((p for p in hits if p.get("picked")), None)


def _worth(p, code):
    return market.quality(p, code)


def _best(bench, code, gone):
    """The best man to come on in a position."""
    options = [(p, r) for p, r in bench if p["name"] not in gone and picker.familiar(p, code) >= .8 and r["legs"] in (None, 0, 1) and not rest.needs(p)]
    return max(options, key=lambda t: _worth(t[0], code), default=(None, None))[0]


def advise(now, home, players):
    """now: read(). home: are we at home. -> [{title, why, colour}], most urgent first"""
    minute, (us, them) = now["minute"], now["score"] if home else now["score"][::-1]
    stats = {k: v if home else v[::-1] for k, v in (now.get("stats") or {}).items()}
    squad, out, gone, off, plan = now.get("squad"), [], set(), set(), []  # plan: how to approach the game, said before any change
    lead, last = us - them, (lambda n: n.split()[-1])

    def add(title, why, colour, to=out):
        to.append({"title": title, "why": why, "colour": colour})

    def change(p, code, on, why, colour):
        gone.add(on["name"])
        off.add(p["name"])
        add(f"{last(on['name'])} for {last(p['name'])}", why, colour)
    on, bench = [], []
    if squad:
        on = [(p, r) for r in squad["on"] if (p := _find(r["name"], players)) and p.get("attrs")]
        bench = [(p, r) for r in squad["bench"] if r["rating"] is None and (p := _find(r["name"], players)) and p.get("attrs")]
    left = squad["subs"] if squad and squad["subs"] is not None else 3 if squad else 0
    changes = lambda: left - len(off)
    if left and minute >= 45:
        # Tired or struggling, worst first. Nobody comes off for someone far worse.
        for p, r in sorted(on, key=lambda t: (-(t[1]["legs"] or 0), t[1]["rating"] or 7)):
            code, tired, poor = r["slot"], (r["legs"] or 0) >= (2 if minute >= 55 else 3), r["rating"] is not None and r["rating"] <= (6.2 if minute >= 55 else 5.9)
            if code == "GK" or not (tired or poor) or not changes():
                continue
            sub = _best(bench, code, gone)
            if sub and _worth(sub, code) >= _worth(p, code) - SENSE - (r["legs"] == 3):
                change(p, code, sub, f"{last(p['name'])} is {LEGS[r['legs']]}" + (f" and rated {r['rating']:.1f}." if poor else ".") if tired else f"{last(p['name'])} is having a poor game, rated {r['rating']:.1f}.",
                       ui.POOR if r["legs"] == 3 else ui.FAIR)
    if left and minute >= 58:  # those who can't last, before it shows
        for p, r in sorted(on, key=lambda t: (not rest.needs(t[0]), t[0]["attrs"].get("stamina", 11))):
            why = rest.tires(p)
            if not why or r["slot"] == "GK" or p["name"] in off or not changes() or not rest.needs(p) and r["legs"] == 0:
                continue
            sub = _best(bench, r["slot"], gone)
            if sub and _worth(sub, r["slot"]) >= _worth(p, r["slot"]) - rest.CLOSE:
                change(p, r["slot"], sub, f"{last(p['name'])} {why}, so shouldn't play the full 90 minutes.", ui.FAIR)
    xg, shots = stats.get("xg"), stats.get("shots")
    behind = xg and xg[1] - xg[0] >= .7 or not xg and shots and shots[1] - shots[0] >= 7
    if lead < 0 and minute >= 55 or lead == 0 and minute >= 75 and not behind:
        want = "Attacking" if minute >= 75 and lead < 0 else "Positive"
        add(f"Go {want.lower()}", f"{'You need a goal' if lead < 0 else 'There is a winner to be had'} {f'with {90 - minute} minutes left' if minute <= 85 else 'and little time left'}.", ui.ACCENT, plan)
        if changes():  # a fresh forward for the least effective one
            front = [(p, r) for p, r in on if r["slot"] in ("AMR", "AML", "AMC", "STC", "MR", "ML") and p["name"] not in off]
            options = [(_worth(b, r["slot"]) - .93 * _worth(p, r["slot"]), i, p, r, b) for i, (p, r) in enumerate(sorted(front, key=lambda t: t[1]["rating"] or 7))
                       if (b := _best(bench, r["slot"], gone))]
            if options and (top := max(options, key=lambda o: o[:2]))[0] > -1:
                change(top[2], top[3]["slot"], top[4], "Fresh legs in attack to chase the goal.", ui.ACCENT)
    elif lead == 1 and minute >= 78:
        add("Protect the lead", "Go cautious and waste a little time." + (" Use your changes to slow the game." if changes() > 0 else ""), ui.GOOD, plan)
    elif lead >= 2 and minute >= 60 and changes() > 0:
        tiring = min((t for t in on if t[1]["slot"] != "GK" and t[0]["name"] not in off), key=lambda t: t[0]["attrs"].get("stamina", 11), default=None)
        sub = tiring and _best(bench, tiring[1]["slot"], gone)
        if sub:
            change(tiring[0], tiring[1]["slot"], sub, "The game is nearly safe, so save some legs for the next one.", ui.GOOD)
    if minute >= 25 and behind and lead >= 0:
        add("Tighten up", (f"They lead {xg[1]:.1f} to {xg[0]:.1f} on xG" if xg else f"They have {shots[1]:.0f} shots to your {shots[0]:.0f}") + ", so drop the mentality or defensive line a step.", ui.FAIR, plan)
    elif minute >= 25 and shots and xg and shots[0] >= 7 and xg[0] / shots[0] < .07:
        add("Work the ball into the box", f"{shots[0]:.0f} shots but only {xg[0]:.1f} xG, so you're shooting from too far out.", ui.FAIR, plan)
    elif minute >= 25 and xg and xg[0] - xg[1] >= .7 and lead <= 0 and not plan:
        add("Keep going", f"You lead {xg[0]:.1f} to {xg[1]:.1f} on xG. The goal should come, so don't change the tactic.", ui.GOOD, plan)
    return (plan[:1] + out)[:FEW]


def keep(now, before):
    """What this look couldn't see, from the one before: another page may be open, a mood may cover a rating, or a window may dim the strip."""
    if not before or before["minute"] > now["minute"]:
        return now
    squad = now["squad"]
    if squad and before["squad"]:
        old = {p["name"]: p for p in before["squad"]["on"]}
        squad = squad | {"on": [old.get(p["name"], p) | {"slot": p["slot"]} if p["rating"] is None else p | {"legs": old.get(p["name"], p)["legs"] if p["legs"] is None else p["legs"]}
                                for p in squad["on"]]}
    return now | {"squad": squad or before["squad"], "stats": now["stats"] or before["stats"]}


def title(now):
    """-> (score line, minute)"""
    return f"{now['home']} {now['score'][0]}–{now['score'][1]} {now['away']}", f"{now['minute']}'"


def section(now, tips):
    """The panel above the tabs while a match is on."""
    line, minute = title(now)
    squad = now.get("squad")
    left = f"{squad['subs']} sub{'s' if squad['subs'] != 1 else ''} left" if squad and squad["subs"] is not None else ""
    rows = "".join(f"<p style='margin:5px 0 0 0'><span style='color:{t['colour']}'>&#9632;</span>&nbsp; <b>{ui.esc(t['title'])}.</b> {ui.esc(t['why'])}</p>" for t in tips)
    if not rows:
        rows = f"<p style='margin:5px 0 0 0'>{ui.muted('No change needed yet.' if squad else 'Open the Squad strip along the bottom of FM27 for substitution advice.')}</p>"
    return (f"<table width='100%' cellspacing='0' cellpadding='0'><tr><td><span style=\"font: 13pt {ui.HEAD}\">{ui.esc(line)}</span>&nbsp;&nbsp;"
            f"<span style='color:{ui.ACCENT}'><b>{minute}</b></span></td><td align='right'>{ui.muted(left)}</td></tr></table>{rows}")
