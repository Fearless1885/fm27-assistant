"""Reads the post-match page and the tactics screens."""
import difflib
import re

import numpy as np

from reader import MONTHS, _cell, recognise

STATS = {"possession": "Possession", "shots": "Shots", "on_target": "Shots On Target", "xg": "xG", "oppda": "OPPDA",
         "clear_cut": "Clear Cut Chances", "corners": "Corners", "progressive": "Progressive Passes",
         "passes": "Passes Completed", "crosses": "Crosses completed", "fouls": "Fouls", "yellows": "Yellow cards",
         "reds": "Red Cards", "distance": "Distance Covered", "avg_rating": "Average Rating"}
COLUMNS = {"player": "Player", "goals": "Goals", "assists": "Assists", "rating": "Rating"}
INSTRUCTIONS = ["Passing Directness", "Tempo", "Attacking Width", "Attacking Transition", "Creative Freedom",
                "Time Wasting", "Play for Set Pieces", "Patience", "Shots from Distance", "Crossing Style",
                "Dribbling", "Supporting Runs", "Progress Through", "Pass Reception", "Build-Up Strategy",
                "Goal Kicks", "GK Distribution (Speed)", "GK Distribution"]


def _key(text, table, cut=.8):
    t = re.sub(r"[^a-z]", "", text.lower())
    if len(t) < 2:
        return None
    score, key = max((difflib.SequenceMatcher(None, t, re.sub(r"[^a-z]", "", v.lower())).ratio(), k)
                     for k, v in table.items())
    return key if score >= cut else None


def _num(text):
    t = text.strip().replace("O", "0").replace("o", "0").replace(",", ".")
    m = re.search(r"\d+(?:\.\d+)?", t)
    return float(m[0]) if m and re.fullmatch(r"\W*\d+(?:\.\d+)?\s*%?\W*", t) else None


def _cy(w):
    return (w[1] + w[3]) / 2


def _cx(w):
    return (w[0] + w[2]) / 2


def _stats(img, words):
    labels = {}
    for w in words:
        k = _key(w[4], STATS)
        if k and k not in labels:
            labels[k] = w
    gaps = [abs(_cx(labels[a]) - _cx(labels[b])) for a, b in (("possession", "clear_cut"), ("shots", "corners"),
            ("on_target", "progressive"), ("xg", "passes"), ("oppda", "crosses")) if a in labels and b in labels]
    if not gaps:
        return {}
    gap, found = float(np.median(gaps)), {}
    for k, l in labels.items():
        near = [(w, _num(w[4])) for w in words if -.02 * gap < _cy(w) - _cy(l) < .1 * gap]
        near = [(w, n) for w, n in near if n is not None and abs(_cx(w) - _cx(l)) < .5 * gap]
        a = [t for t in near if _cx(t[0]) < _cx(l) - .15 * gap]
        b = [t for t in near if _cx(t[0]) > _cx(l) + .15 * gap]
        found[k] = [max(a, key=lambda t: t[0][0])[1] if a else None, min(b, key=lambda t: t[0][0])[1] if b else None]
    # Lone digits are often missed by the page-wide pass, so look again exactly where they should be.
    jobs = []
    for k, pair in found.items():
        for side in (0, 1):
            if pair[side] is None:
                x = _cx(labels[k]) + (-.4 if side == 0 else .38) * gap
                c = _cell(img, _cy(labels[k]) + .05 * gap, .1 * gap, x - .08 * gap, x + .08 * gap, half=.5)
                if c is not None:
                    jobs.append((k, side, c))
    for (k, side, _), (t, conf) in zip(jobs, recognise([j[2] for j in jobs])):
        if conf > .5:
            found[k][side] = _num(t)
    return found


def _table(img, words, x0, x1):
    """One team's player table, between two x positions."""
    here = [w for w in words if x0 <= _cx(w) < x1]
    heads = [(w, _key(w[4], COLUMNS)) for w in here]
    players = [w for w, k in heads if k == "player"]
    if not players:
        return []
    top = min(players, key=_cy)
    h = top[3] - top[1]
    cols = {"player": top}
    for w, k in heads:
        if k and k != "player" and abs(_cy(w) - _cy(top)) < h * 1.2 and w[0] > top[0]:
            cols[k] = w
    if "rating" not in cols:
        return []
    rate = cols["rating"]
    rows = []
    for w in sorted(here, key=_cy):
        m = re.search(r"\b(10|\d)[.,](\d)\b", w[4])
        if m and _cy(w) > _cy(rate) + h * .5 and abs(_cx(w) - _cx(rate)) < h * 2:
            if rows and _cy(w) - rows[-1][0] > (rows[1][0] - rows[0][0] if len(rows) > 1 else h * 5) * 2.6:
                break
            rows.append((_cy(w), float(f"{m[1]}.{m[2]}")))
    if len(rows) < 2:
        return []
    pitch = float(np.median(np.diff([r[0] for r in rows])))
    jobs, out = [], []
    for i, (y, r) in enumerate(rows):
        names = [w for w in here if abs(_cy(w) - y) < pitch * .35 and top[0] - pitch * 1.8 < w[0] < top[2]]
        name = _name(" ".join(w[4] for w in sorted(names)))
        out.append({"name": name, "rating": r, "goals": None, "assists": None})
        for k in ("goals", "assists"):
            if k in cols:
                x = _cx(cols[k])
                c = _cell(img, y, pitch, x - pitch * .6, x + pitch * .6, half=.35)
                if c is not None:
                    jobs.append((i, k, c))
    for (i, k, _), (t, _c) in zip(jobs, recognise([j[2] for j in jobs])):
        n = _num(t)
        out[i][k] = int(n) if n is not None and n < 15 else None
    return [p for p in out if p["name"]]


def _name(t):
    """'e 3. Cousins' -> 'Cousins', 'A N. Townsend' -> 'N. Townsend'. The icon before each name reads as a stray letter."""
    m = re.search(r"(?:(\w)\s*\.\s*)?([^\W\d_][\w'’\-]+(?: [^\W\d_][\w'’\-]+)*)\W*$", t)
    if not m:
        return ""
    return (m[1].upper() + ". " if m[1] and m[1].isalpha() else "") + m[2]


def same_player(short, full):
    """Does 'A. Koiki' mean 'Ali Koiki'?"""
    m = re.match(r"(?:(\w)\. )?(.+)", short)
    parts = full.split(" ", 1)
    last = parts[-1].lower()
    if m[1] and len(parts) > 1 and m[1].lower() != parts[0][0].lower():
        return False
    return difflib.SequenceMatcher(None, m[2].lower(), last).ratio() >= .82


def read_match(img, words):
    """-> dict, or None if there's no final score on screen."""
    H, W = img.shape[:2]
    scores = []
    for w in words:
        m = re.fullmatch(r"\W*(\d{1,2})\s*[-–]\s*(\d{1,2})\W*", w[4])
        if m and _cy(w) < H * .35:
            scores.append((w[3] - w[1], w, (int(m[1]), int(m[2]))))
    if not scores:
        return None
    h, s, goals = max(scores, key=lambda t: t[0])
    line = [w for w in words if abs(_cy(w) - _cy(s)) < h * .6 and w is not s and re.search(r"[A-Za-z]{2}", w[4])]
    left, right = [w for w in line if w[2] < s[0]], [w for w in line if w[0] > s[2]]
    if not left or not right:
        return None
    tall = lambda ws: max(ws, key=lambda w: w[3] - w[1])
    home, away = tall(left), tall(right)
    above = [w for w in words if 0 < _cy(s) - _cy(w) < h * 1.6 and abs(_cx(w) - _cx(s)) < W * .06]
    comp = re.sub(r"^[^A-Za-z]+", "", max(above, key=_cy)[4]) if above else ""
    date = None
    for w in words:
        m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?[\s.\-]*([A-Z][a-z]{2})[a-z]*[\s.,\-]*(20\d\d)", w[4])
        if m and m[2] in MONTHS and abs(_cy(w) - _cy(s)) < h * 3:
            date = f"{int(m[1])} {m[2]} {m[3]}"
            break
    if not date:  # panels repeat it: "Home v Away, 15/7/2026"
        found = [m.groups() for w in words if " v " in w[4]
                 and (m := re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)", w[4])) and 1 <= int(m[2]) <= 12]
        if found:
            d, mon, y = max(set(found), key=found.count)
            date = f"{int(d)} {MONTHS[int(mon) - 1]} {y}"
    # Team stats sit under the score, with a player table on each side.
    mid = (_cx(s) - W * .16, _cx(s) + W * .16)
    centre = [w for w in words if mid[0] < _cx(w) < mid[1] and _cy(w) > _cy(s)]
    return {"home": home[4].strip(" ."), "away": away[4].strip(" ."), "score": list(goals), "competition": comp,
            "date": date, "stats": _stats(img, centre),
            "home_players": _table(img, words, 0, mid[0]), "away_players": _table(img, words, mid[1], W)}


def read_tactics(words):
    """Formation, mentality and in-possession instructions, where shown."""
    out = {"formation": None, "mentality": None, "instructions": {}}
    for w in words:
        t = w[4].strip()
        if not out["formation"] and (m := re.search(r"\b\d(?:-\d){2,4}\b[^-]*", t)):
            out["formation"] = m[0].strip()
        if m := re.fullmatch(r"(.+?)\s*Mentality", t):
            out["mentality"] = m[1]
        elif t == "Mentality":
            near = [v for v in words if v[2] <= w[0] + 3 and abs(_cy(v) - _cy(w)) < w[3] - w[1]]
            if near:
                out["mentality"] = max(near, key=lambda v: v[2])[4].strip()
        for label in INSTRUCTIONS:
            if t.lower().startswith(label.lower() + " ") and t[len(label) + 1:len(label) + 2] not in ("", "("):
                out["instructions"].setdefault(label, t[len(label):].strip())
                break
    return out
