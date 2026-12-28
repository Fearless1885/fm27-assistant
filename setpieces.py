"""Who should take set pieces, who to aim for and who stays back, from the team on show. Rules, not AI."""
from statistics import mean

from reader import parse_positions
from ui import grid, head, muted, note

# What each job takes, and how much each attribute counts. The first is the one shown.
JOBS = {"Corners": {"corners": .7, "crossing": .15, "technique": .15}, "Free kicks": {"free_kick_taking": .7, "technique": .15, "crossing": .15},
        "Penalties": {"penalty_taking": .7, "composure": .3}, "Long throws": {"long_throws": 1}}
AIR, COVER = {"jumping_reach": .5, "heading": .35, "bravery": .15}, {"pace": .4, "acceleration": .2, "tackling": .2, "positioning": .2}
FAR = 12  # long throws under this rarely reach the box
AIM, BACK, GAP = 3, 2, 1  # how many to aim for, how many stay back, and the gap in the air that is worth acting on
NEED = {a for job in (*JOBS.values(), AIR, COVER) for a in job}


def _worth(p, job):
    return sum(p["attrs"][a] * w for a, w in job.items())


def air(players):
    """How good a side's best four are in the air."""
    best = sorted((mean((p["attrs"]["jumping_reach"], p["attrs"]["heading"])) for p in players), reverse=True)[:4]
    return mean(best) if len(best) == 4 else None


def plan(xi):
    """xi: [(slot, player)] -> {jobs: {job: [(name, attribute)]}, aim: [names], back: [names], air} or None"""
    out = [(s, p) for s, p in xi if s != "GK"]
    if len(out) < 10 or any(NEED - (p.get("attrs") or {}).keys() for _, p in out):
        return None
    team = [p for _, p in out]
    tall = sorted(team, key=lambda p: -_worth(p, AIR))[:AIM]
    jobs = {}
    for job, takes in JOBS.items():
        first = next(iter(takes))
        able = team if job == "Penalties" else [p for p in team if p not in tall[:2]]  # the best headers are needed in the box
        if job == "Long throws":
            able = [p for p in able if p["attrs"][first] >= FAR]
        jobs[job] = [(p["name"], p["attrs"][first]) for p in sorted(able, key=lambda p: -_worth(p, takes))[:2]]
    taker = {n for n, _ in jobs["Corners"][:1]}
    aim = [p for p in sorted(team, key=lambda p: -_worth(p, AIR)) if p["name"] not in taker][:AIM]
    behind = [p for s, p in out if parse_positions(s) & {"DR", "DL", "DC", "WBR", "WBL", "DM", "MC"} and p not in aim and p["name"] not in taker]
    return {"jobs": jobs, "aim": [p["name"] for p in aim], "back": [p["name"] for p in sorted(behind, key=lambda p: -_worth(p, COVER))[:BACK]], "air": air(team)}


def section(p, who, theirs=None, name=""):
    """The Next match page's part. theirs: how good the opponent's regulars are in the air"""
    if not p:
        return []
    rows = [(muted(job), "<span>" + (", then ".join(who(n) + "&nbsp;" + muted(str(v)) for n, v in got) or "Nobody throws far enough. Keep them short") + "</span>") for job, got in p["jobs"].items()]
    rows += [(muted("Aim for"), "<span>" + ", ".join(map(who, p["aim"])) + "</span>"), (muted("Stay back"), "<span>" + ", ".join(map(who, p["back"])) + "</span>")]
    out = [head("Set pieces", "for this team"), grid(rows, None, (), (105, None))]
    if theirs and p["air"] and abs(p["air"] - theirs) >= GAP:
        out.append(note(f"You're stronger in the air than {name}, so put corners into the box." if p["air"] > theirs else f"{name} are stronger in the air, so take some corners short."))
    return out
