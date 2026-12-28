"""Turns logged matches into squad and tactics suggestions. Thresholds are starting guesses, to be tuned on your data."""
from statistics import mean

RECENT = 6


def is_friendly(m):
    return "friendly" in (m["competition"] or "").lower()


def form(matches):
    """{name: (average rating, matches, weight)}. Friendlies count half."""
    seen = {}
    for m in matches[:RECENT]:
        for r in m["ratings"]:
            seen.setdefault(r["name"], []).append((r["rating"], .5 if is_friendly(m) else 1))
    return {n: (sum(r * w for r, w in v) / sum(w for _, w in v), len(v), sum(w for _, w in v)) for n, v in seen.items()}


def form_factor(entry):
    """Small nudge from match ratings: at most 8% either way, and only after several competitive games."""
    if not entry:
        return 1.0
    avg, _, weight = entry
    return 1 + max(-.08, min(.08, (avg - 6.8) * .06)) * min(weight / 4, 1)


def _avg(ms, stat, side):
    v = [m["stats"][stat][side] for m in ms if m["stats"].get(stat) and m["stats"][stat][side] is not None]
    return mean(v) if v else None


def review(matches, tactic=None):
    """matches: newest first, stats as [us, them]. -> {'basis', 'tentative', 'squad', 'tactics'}"""
    ms = matches[:RECENT]
    if not ms:
        return None
    real = sum(not is_friendly(m) for m in ms)
    n = len(ms)
    parts = [f"{real} competitive match{'es' if real > 1 else ''}"] if real else []
    parts += [f"{n - real} friendl{'ies' if n - real > 1 else 'y'}"] if n > real else []
    basis = "Based on " + " and ".join(parts)
    ins = (tactic or {}).get("instructions", {})
    f = lambda s: _avg(ms, s, 0)
    a = lambda s: _avg(ms, s, 1)
    tips = []

    def tip(change, why, setting=None, already=()):
        now = ins.get(setting) if setting else None
        if now and now.lower() in already:
            return
        tips.append({"change": change, "why": why + (f" You have {setting} on {now}." if now else "")})

    xgf, xga, shots, shots_a = f("xg"), a("xg"), f("shots"), a("shots")
    gf, ga = mean(m["score"][0] for m in ms), mean(m["score"][1] for m in ms)
    if xgf is not None and shots and shots >= 10 and xgf / shots < .085:
        tip("Discourage shots from distance, or work the ball into the box",
            f"You take {shots:.0f} shots a game but each is worth only {xgf / shots:.2f} xG.",
            "Shots from Distance", ("discourage",))
    if shots is not None and shots < 9 and xgf is not None and xgf < 1:
        tip("Raise your mentality or tempo", f"You're creating little: {shots:.0f} shots and {xgf:.1f} xG a game.",
            "Tempo", ("higher", "much higher"))
    if xga is not None and xga >= 1.5:
        tip("Protect the defence more, with a lower line or a more cautious mentality",
            f"You're allowing {xga:.1f} xG a game.")
    elif shots_a is not None and shots_a >= 14:
        tip("Press more or hold more midfield cover", f"Opponents get {shots_a:.0f} shots a game.")
    ours, theirs = f("oppda"), f("possession")
    if ours is not None and ours > 15 and theirs is not None and theirs < 48:
        tip("Trigger the press more often",
            f"Opponents make {ours:.0f} passes for each of your defensive actions, and you have {theirs:.0f}% possession.")
    if f("passes") is not None and f("passes") < 72:
        tip("Shorten your passing", f"You complete only {f('passes'):.0f}% of passes.",
            "Passing Directness", ("shorter", "much shorter"))
    if f("crosses") is not None and f("crosses") < 15:
        tip("Change your crossing style, or attack more through the middle",
            f"Only {f('crosses'):.0f}% of crosses find a team-mate.", "Crossing Style")
    if (f("yellows") or 0) >= 3:
        tip("Ease off the tackling", f"You're averaging {f('yellows'):.1f} yellow cards.")

    squad = []
    if xgf is not None and n >= 3 and gf < xgf - .6:
        squad.append(f"Look at your finishers before the tactic: {gf:.1f} goals a game from {xgf:.1f} xG.")
    if xga is not None and n >= 3 and ga > xga + .6:
        squad.append(f"Look at your goalkeeper: {ga:.1f} conceded a game from {xga:.1f} xG.")
    rated = form(ms)
    for name, (avg, k, _) in sorted(rated.items(), key=lambda t: t[1][0]):
        if k >= 2 and avg < 6.5:
            squad.append(f"{name} is averaging {avg:.1f} over {k} matches. Consider a change.")
    best = sorted(((avg, name, k) for name, (avg, k, _) in rated.items() if avg >= 7.4), reverse=True)[:4]
    if best:
        squad.append("In form: " + ", ".join(f"{name} ({avg:.1f})" for avg, name, _ in best) + ".")
    if not tips:
        if xgf is not None and xga is not None and xgf > xga:
            tips.append({"change": "Keep the current tactic", "why": f"You're ahead on chances, {xgf:.1f} xG to {xga:.1f}, and nothing else stands out."})
        else:
            tips.append({"change": "No clear tactical change", "why": "Nothing in the match stats stands out."})
    return {"basis": basis, "tentative": real < 3, "squad": squad, "tactics": tips}
