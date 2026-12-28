"""Who to rest and who needs minutes over the next few matches. A forecast of fitness, then the usual team pick for each match."""
from datetime import datetime

import numpy as np

import market
import picker
import rest as resting
import ui
from reader import parse_positions
from ui import grid, head, link, muted, note, para

AHEAD, WITHIN = 3, 21  # matches to plan, and how many days ahead a match is still worth planning for
# Condition still missing a number of days after a full match, for a player with 11 stamina. Days 3, 5 and 6 are measured from saves
# (few players, so rough); the rest is filled in between.
DAYS, SHORT = (0, 1, 2, 3, 4, 5, 6, 7, 9), (.45, .4, .32, .24, .13, .06, .045, .035, .02)
# How much longer or shorter that takes by stamina, measured five days after a match.
STAMINA, SLOWER = (7, 9, 10, 11, 13), (2.1, 1.5, 1.1, .9, .8)
FADE, HOLDS = .01, 10  # sharpness lost each day, once this many days have passed since an hour or more on the pitch
GAIN = .4  # share of the missing sharpness a full match gives back
RUSTY = .75
TIRED, WORN = .8, .68  # condition: not fresh, and too low to last a match
EARLY, LATE = 65, 25  # minutes for someone taken off early, and for whoever comes on
CLOSE = 2  # rating points below the starter that still make a sensible substitute


def when(date):
    return datetime.strptime(date, "%d %b %Y")


def missing(p, days, minutes):
    """The share of condition a player is still short of, some days after playing."""
    if p["position"] == "GK":
        return .3 * float(np.interp(days, DAYS, SHORT)) * minutes / 90
    slower = float(np.interp(p["attrs"].get("stamina", 11), STAMINA, SLOWER))
    # At first everyone is tired; stamina tells more as the days pass.
    return float(np.interp(days, DAYS, SHORT)) * (1 + (slower - 1) * min(1, days / 5)) * minutes / 90


class Body:
    """One player's condition and sharpness, carried forward from the save."""

    def __init__(self, p, saved, matches):
        self.p, self.saved, self.played = p, saved, []
        self.condition, self.sharp = p["condition"] / 1e4, p["sharpness"] / 1e4
        before = [((saved - when(m["date"])).days, r["minutes"] or 0) for m in matches if m["date"] for r in m["ratings"] if r["name"] == p["name"]]
        before = [(d, m) for d, m in before if d >= 0]
        self.stuck = self.condition < .9 and not any(d <= 10 and m for d, m in before)  # not tired but unfit: a few days off won't fix it
        self.on, self.ago = saved, min((d for d, m in before if m >= 60), default=99)  # when sharpness was last known, and days since a proper match then
        self.tired = min((d for d, m in before if m >= 30), default=99)

    def at(self, day):
        """-> (condition, sharpness) expected on a day"""
        days = (day - self.saved).days
        curve = lambda n: float(np.interp(n, DAYS, SHORT))
        left = (1 - self.condition) * (1 if self.stuck else curve(self.tired + days) / curve(self.tired) if self.tired < 7 else .78 ** days)
        return max(.4, 1 - left - sum(missing(self.p, (day - d).days, m) for d, m in self.played)), self._sharp(day)

    def _sharp(self, day):
        idle = max(0, (day - self.on).days - max(0, HOLDS - self.ago))
        return max(min(self.sharp, .6), self.sharp - FADE * idle)

    def play(self, day, minutes):
        s = self._sharp(day)
        self.ago = 0 if minutes >= 60 else self.ago + (day - self.on).days
        self.sharp, self.on = s + GAIN * (1 - s) * minutes / 90, day
        if minutes:
            self.played.append((day, minutes))


def eligible(p, fixture):
    """Is he still at the club that day, and allowed to play? Deals run out, and players on trial may only play friendlies."""
    d, day = p.get("deal") or {}, when(fixture["date"])
    if d.get("trial") and fixture.get("competition") != "Friendly":
        return False
    ends = [e for e in (d.get("end"), d.get("loan_end") if d.get("loan_from") else None) if e]
    return not ends or f"{day:%Y-%m-%d}" <= min(ends)


def _as_of(p, condition, sharp):
    """The player as the team picker sees him, with the fitness expected on the day."""
    band = lambda v, lo, hi: max(0., min(1., (v - lo) / (hi - lo)))
    return p | {"con": max(.01, band(condition, .6, .9)), "shp": band(sharp, .5, 1), "condition": int(condition * 1e4), "sharpness": int(sharp * 1e4)}


def _swap_slots(full, xi):
    """Who comes in for whom, position by position. A regular may have moved across, so follow the chain."""
    now, out = {x[1]["name"]: x[0] for x in xi}, []
    full_names = {x[1]["name"] for x in full}
    new = [x for x in xi if x[1]["name"] not in full_names]
    for slot, p, _ in full:
        if p["name"] not in now:
            i = max(new, key=lambda x: (x[0] == slot, picker.fit(x[1], slot)))
            new.remove(i)
            out.append((slot, p, i))
    return out


def plan(players, shape, fixtures, now, saved, matches=(), waiting=(), picked=(), first=None, surplus=(), chosen=None):
    """-> [{fixture, gap, rest: [{out, in, slot, fit}], worn: [{name, fit}], tired: how many, minutes: [{on, off, slot, sharp}], xi, team}]
    team: {name: the player as he should be that day}, for everyone who may play.
    now: the date in FM27. saved: the date of the save the fitness comes from. waiting: matches played since, whose teams we don't know, so
    picked (names) is assumed to have played them. first: the names already suggested for the next match, so both pages agree.
    surplus: names you would rather sell, who need no minutes. chosen: {date: [(slot, name)]}, teams the user has settled on"""
    fit_to_play = [p for p in players if p.get("attrs") and picker.available(p) and p.get("condition") is not None and p.get("sharpness") is not None]
    pool = [p for p in fit_to_play if p.get("senior")]  # youth players are followed too, as the user may pick them, but not suggested here
    ahead = [f for f in fixtures if when(f["date"]) >= when(now) and (when(f["date"]) - when(now)).days <= WITHIN and f not in waiting][:AHEAD]
    if len(pool) < len(shape) or not ahead:
        return []
    body = {p["name"]: Body(p, when(saved), matches) for p in fit_to_play}
    for f in waiting:
        for name, b in body.items():
            b.play(when(f["date"]), 90 if name in picked else 0)
    earlier = [when(m["date"]) for m in matches if m["date"]] + [when(f["date"]) for f in waiting]
    last, came_on, out = max((d for d in earlier if d < when(ahead[0]["date"])), default=None), {}, []
    for n, f in enumerate(ahead):
        day = when(f["date"])
        state = {name: b.at(day) for name, b in body.items()}
        as_is = [_as_of(resting.on_day(p, day), *state[p["name"]]) for p in pool if eligible(p, f)]
        if len(as_is) < len(shape):
            break
        by = {p["name"]: _as_of(resting.on_day(p, day), *state[p["name"]]) for p in fit_to_play if eligible(p, f)}
        full = picker.pick_xi([p if body[p["name"]].stuck else p | {"con": 1.} for p in as_is], shape)
        told = (chosen or {}).get(f["date"]) or (first if n == 0 else None)
        if told and all(name in by for _, name in told):
            xi = [(s, by[name], picker.value(by[name], s)) for s, name in told]
        else:
            xi = picker.pick_xi(as_is, shape)
            if sum(v for *_, v in xi) - sum(picker.value(by[p["name"]], s) for s, p, _ in full) < .15:
                xi = [(s, by[p["name"]], picker.value(by[p["name"]], s)) for s, p, _ in full]  # not worth changing the team for
        fit = lambda name: state[name][0]
        names = {p["name"] for _, p, _ in xi}
        rest = [{"out": p["name"], "in": i[1]["name"], "slot": slot, "fit": fit(p["name"])} for slot, p, i in _swap_slots(full, xi) if fit(p["name"]) < .9]
        worn = [{"name": p["name"], "fit": fit(p["name"])} for _, p, _ in xi if fit(p["name"]) < WORN]
        tired = sum(fit(p["name"]) < TIRED for _, p, _ in xi)

        # Minutes from the bench for good players who are losing sharpness, taking off whoever tires most.
        def replaces(p):
            q = lambda x, s: market.quality(x, next(iter(parse_positions(s))))
            return [(s, x) for s, x, _ in xi if s != "GK" and x["name"] not in off and picker.fit(p, s) >= .9 and q(p, s) >= q(x, s) - CLOSE]
        minutes = [m | {"sharp": state[m["on"]][1]} for m in resting.early([(s, p) for s, p, _ in xi], [p for p in as_is if p["name"] not in surplus])]
        off, coming = {m["off"] for m in minutes}, {m["on"] for m in minutes}
        for name in coming:
            came_on[name] = came_on.get(name, 0) + 1
        rusty = [p for p in as_is if p["name"] not in names | coming and not resting.needs(p) and p["name"] not in surplus and state[p["name"]][1] < RUSTY and fit(p["name"]) >= .85]
        for p in sorted(rusty, key=lambda p: (came_on.get(p["name"], 0), -picker.best_role(p, shape)[1])):
            spots = replaces(p) if len(minutes) < 3 else []
            if spots:
                slot, x = min(spots, key=lambda t: (fit(t[1]["name"]), t[1]["attrs"].get("stamina", 11)))
                off.add(x["name"])
                came_on[p["name"]] = came_on.get(p["name"], 0) + 1
                minutes.append({"on": p["name"], "off": x["name"], "slot": slot, "sharp": state[p["name"]][1]})
        on = {m["on"] for m in minutes}
        for name, b in body.items():
            b.play(day, (EARLY if name in off else 90) if name in names else LATE if name in on else 0)
        out.append({"fixture": f, "gap": (day - last).days if last else None, "rest": rest, "worn": worn, "tired": tired, "minutes": minutes, "xi": [(s, p["name"]) for s, p, _ in xi], "team": by})
        last = day
    return out


def load(fixtures, now):
    """'3 matches in 8 days', when they come close together."""
    days = sorted(when(f["date"]) for f in fixtures if when(f["date"]) >= when(now))
    for n in (4, 3):
        if len(days) >= n and (days[n - 1] - days[0]).days + 1 <= n * 3 and (days[0] - when(now)).days <= 7:
            return f"{n} matches in {(days[n - 1] - days[0]).days + 1} days"
    return ""


def about(v):
    """A forecast, so to the nearest 5%."""
    return f"about {round(v * 20) * 5}%"


def names_of(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def section(plan, who, waiting=(), told=False):
    """The Next matches part of the Next match page. who(name): his name as a link. told: the first match's minutes are already on the page"""
    if not plan:
        return []
    cells = []
    for n, m in enumerate(plan):
        f, lines = m["fixture"], []
        for r in m["rest"]:
            lines.append(f"{ui.pill('Rest', 'watch')} {who(r['out'])}, {about(r['fit'])} fit by then. Start {who(r['in'])}, {r['slot']}.")
        for t in m["worn"]:
            lines.append(f"{ui.pill('Tired', 'poor')} {who(t['name'])}, {about(t['fit'])} fit, but nobody close enough to replace them. Take them off early if you can.")
        if m["tired"] >= 4:
            lines.append(f"{m['tired']} of the team will be under 80% fit, so use your substitutes early.")
        if m["minutes"] and not (told and n == 0):
            lines.append(f"{ui.pill('Minutes', 'good')} After an hour, " + names_of([f"{who(x['on'])} for {who(x['off'])}" for x in m["minutes"]]) + ".")
        where = f"{'at home' if f['home'] else 'away'}, {f['date'][:-5]}" + (f", {ui.nth(f['rank'])} in the league" if f.get("rank") else "")
        gap = f"{m['gap']}-day gap" if m["gap"] else ""
        cells.append((f"<b>{ui.esc(f['opponent'])}</b>&nbsp;&nbsp;{muted(where + (', ' + gap if gap else ''))}<br>"
                      + ("<br>".join(lines) or ("Everyone should be fit." + (" Minutes are under Substitutes above." if m["minutes"] else " No changes needed."))),))
    out = [head("Next matches", "who to rest, who needs minutes")]
    if waiting:
        them = names_of([f["opponent"] for f in waiting])
        out.append(para(f"This assumes the team you had picked played {them}. Save in FM27 for their real fitness."))
    return out + [grid(cells, None, (), (None,))]


ABOUT = ("Fitness for the coming matches is a forecast, worked out from how your players and the league have recovered so far, their stamina and the days between "
         "matches. Suspensions aren't included. It is redone after every save.")
