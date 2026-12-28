"""Reads an FM27 save and prints what the assistant needs as two lines of JSON: the club and its results, then the player database. Runs in its own Python (3.13, with fmsave).

usage: save_export.py SAVE SNAPSHOT_DIR
Hidden values (exact ability, potential, personality, consistency and so on) never go into the JSON. They are only
kept in the snapshot, for training models later.
"""
import dataclasses
import gc
import gzip
import json
import sys
import warnings
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import fmsave

HIDDEN = {"consistency", "dirtiness", "important_matches", "injury_proneness", "versatility"}
SLOTS = {"GOALKEEPER": "GK", "DEFENDER_RIGHT": "D (R)", "DEFENDER_LEFT": "D (L)", "DEFENDER_CENTRE": "D (C)",
         "WING_BACK_RIGHT": "WB (R)", "WING_BACK_LEFT": "WB (L)", "DEFENSIVE_MIDFIELDER": "DM", "MIDFIELDER_RIGHT": "M (R)",
         "MIDFIELDER_LEFT": "M (L)", "MIDFIELDER_CENTRE": "M (C)", "ATTACKING_MIDFIELDER_RIGHT": "AM (R)",
         "ATTACKING_MIDFIELDER_LEFT": "AM (L)", "ATTACKING_MIDFIELDER_CENTRE": "AM (C)", "STRIKER_CENTRE": "ST (C)"}
POS = {"GK": "GK", "DR": "D (R)", "DL": "D (L)", "DC": "D (C)", "WBR": "WB (R)", "WBL": "WB (L)", "DM": "DM",
       "MR": "M (R)", "ML": "M (L)", "MC": "M (C)", "AMR": "AM (R)", "AML": "AM (L)", "AMC": "AM (C)", "STC": "ST (C)"}


def day(d):
    return f"{d.day} {d:%b %Y}" if d else None


def ratio(a, b):
    return round(100 * a / b) if b else None


BRITISH_IRISH = {765, 793, 801, 785, 789}  # England, Scotland, Wales, Northern Ireland, Ireland: no work permit needed in the UK
UNWANTED = {"SURPLUS_TO_REQUIREMENTS", "FRINGE_PLAYER", "EMERGENCY_BACKUP", "GOALKEEPER_EMERGENCY_BACKUP", "BACKUP"}
YOUNG = {"BREAKTHROUGH_PROSPECT", "FUTURE_PROSPECT", "YOUNGSTER"}


PROBLEMS = set()  # parts of the save this version of the reader couldn't make sense of


def positions(fixtures, team, now):
    """The team's league position after each of its matches, worked out from every result. now: the position today, which settles any tie.
    -> [{date, position, points}]"""
    done = sorted((f for f in fixtures if f.played and f.home_goals is not None), key=lambda f: f.date)
    clubs = {t: [0, 0, 0] for f in fixtures for t in (f.home_team_id, f.away_team_id)}  # points, goal difference, goals
    out, n = [], 0
    for date in sorted({f.date for f in done if team in (f.home_team_id, f.away_team_id)}):
        while n < len(done) and done[n].date <= date:
            f, n = done[n], n + 1
            for t, a, b in ((f.home_team_id, f.home_goals, f.away_goals), (f.away_team_id, f.away_goals, f.home_goals)):
                c = clubs[t]
                c[0] += 3 if a > b else a == b
                c[1] += a - b
                c[2] += a
        out.append({"date": day(date), "position": 1 + sum(c > clubs[team] for c in clubs.values()), "points": clubs[team][0]})
    if out and n == len(done):
        out[-1]["position"] = now
    return out


def optional(s, name):
    """A table we can do without: after an FM27 update one may stop reading, and the rest should still import."""
    try:
        return list(getattr(s, name)())
    except Exception:
        PROBLEMS.add(name.replace("_", " "))
        return []


def shapes(tactic):
    """Where each player lines up with the ball and without it. -> [[slot, slot]], or None unless all 11 can be read"""
    try:
        slots = {t.number: t for t in tactic.slots}
        out = [[SLOTS[t.in_possession_positions[0].label.name], SLOTS[slots[t.out_of_possession_position_index].out_of_possession_positions[0].label.name]] for t in slots.values()]
        return out if len(out) == 11 and len({t.out_of_possession_position_index for t in slots.values()}) == 11 else None
    except Exception:  # worth having, but not worth losing the rest for
        return None


def try_market(*args):
    try:
        return market(*args)
    except Exception:
        PROBLEMS.add("player database")
        return None


def market(s, everyone, club_uid, team, league_comp, hurt, limits):
    """Players we could realistically sign or borrow, and the squads of our league rivals to compare ourselves with."""
    today = s.info.game_date
    codes = {n.nation_id: n.database_id for n in s.nations()}
    ours = [p for p in everyone if p.team_id == team]
    me = ours[0]
    permit = codes.get(me.club_nation_id) in BRITISH_IRISH - {789}
    rivals = {t for f in s.fixtures() if f.competition_id == league_comp for t in (f.home_team_id, f.away_team_id)} - {team}
    money = max((f for f in optional(s, "finances") if f.club_uid == club_uid), key=lambda f: f.month, default=None)
    budget = max(money.transfer_budget_remaining or 0, 0) if money else 0
    room = max((money.wage_budget_weekly or 0) - (money.wage_payroll_weekly or 0), 0) if money else 0
    budget = budget if limits.get("budget") is None else limits["budget"]
    room = room if limits.get("wage_room") is None else limits["wage_room"]
    top_wage = max((p.contract.wage or 0 for p in ours if p.contract), default=0)
    top_rep, club_rep = max(p.reputation.current for p in ours), me.club_reputation or 0
    paid = [(p.reputation.current, p.contract.wage) for p in everyone if p.team_id in rivals and p.contract and p.contract.wage]
    women = {c.uid for c in s.clubs() if c.gender and c.gender.raw == 1}
    coaches = {x.uid for x in optional(s, "staff")} | {x.uid for x in optional(s, "staff_candidates")}

    def facts(p):
        return {"uid": p.uid, "name": p.name, "age": p.age, "club": p.club_short_name or p.club_name or "",
                "position": ", ".join(POS[x] for x in p.natural_positions + p.accomplished_positions if x in POS),
                "familiarity": {k.upper(): v for k, v in dataclasses.asdict(p.positions).items()},
                "attrs": {k: v for k, v in dataclasses.asdict(p.attributes).items() if k not in HIDDEN}}

    squads, playing = {}, set()
    for p in everyone:
        if p.team_id and p.attributes and p.positions and p.uid not in hurt:
            squads.setdefault(p.team_id, []).append(p)
    for squad in squads.values():  # whoever is match sharp has been playing: far quicker than reading every player's season
        playing |= {p.uid for p in sorted(squad, key=lambda p: -(p.raw_match_sharpness or 0))[:13] if (p.raw_match_sharpness or 0) >= 7000}

    def rival(p):
        return facts(p) | {"team": p.team_id, "feet": [p.left_foot, p.right_foot] if p.left_foot and p.right_foot else None, "plays": p.uid in playing}

    named = {}
    for p in everyone:
        named.setdefault(p.name, []).append(p)

    targets = []
    for p in everyone:
        c = p.contract
        if (p.club_uid == club_uid or p.club_uid in women or p.on_loan or not p.attributes or not p.positions or not p.natural_positions
                or not p.age or not 17 <= p.age <= 36 or p.retirement_date or p.retirement_announcement_date or p.uid in hurt
                or p.reputation.current > top_rep + 300 or p.uid in coaches):
            continue
        british = bool({codes.get(n) for n in (p.nation_id, *(p.second_nation_ids or ()))} & BRITISH_IRISH)
        if permit and not british:
            continue
        status = c.squad_status.label.name if c and c.squad_status else ""
        if not p.club_uid:
            if c and c.club_uid:  # the save disagrees with itself about whether he has a club
                continue
            near = sorted(w for r, w in paid if abs(r - p.reputation.current) <= 200)
            wage = near[len(near) // 2] if near else None
            deal = {"how": "free", "fee": 0, "wage": wage, "wage_guess": True}
        else:
            if not c or not c.wage or (p.club_join_date and today - p.club_join_date < timedelta(days=120)):
                continue
            ending = bool(c.end) and (c.end - today).days <= 180
            step_down = (p.club_reputation or 0) - club_rep
            if (p.club_nation_id == me.club_nation_id and step_down >= 500 and 18 <= p.age <= 23 and status in YOUNG | UNWANTED):
                deal = {"how": "loan", "fee": 0, "wage": c.wage}
            elif p.transfer_value and (p.transfer_value <= budget or ending) and (step_down <= 500 or status in UNWANTED):
                deal = {"how": "ending" if ending else "fee", "fee": round(p.transfer_value), "wage": c.wage}
            else:
                continue
            deal["until"] = day(c.end)
        if deal["how"] != "loan" and (deal["wage"] or 0) > max(top_wage, room):
            continue
        targets.append(facts(p) | deal | {"unwanted": status in UNWANTED, "ambitious": p.reputation.current > top_rep,
                                       "namesakes": [f"{q.club_short_name or 'no club'}, {q.age}" for q in named[p.name] if q.uid != p.uid]})
    coming = min((f for f in s.fixtures() if team in (f.home_team_id, f.away_team_id) and not f.played and f.date >= today),
                 key=lambda f: f.date, default=None)
    opponent = None
    if coming:
        home = coming.home_team_id == team
        them = coming.away_team_id if home else coming.home_team_id
        done = sorted((f for f in s.fixtures() if them in (f.home_team_id, f.away_team_id) and f.played and f.home_goals is not None),
                      key=lambda f: f.date, reverse=True)[:5]
        opponent = {"name": coming.away_club_short_name if home else coming.home_club_short_name, "date": day(coming.date), "home": home,
                    "players": [rival(p) for p in everyone if p.team_id == them and p.attributes and p.positions],
                    "results": [{"date": day(f.date), "opponent": f.away_club_short_name if f.home_team_id == them else f.home_club_short_name,
                                 "score": [f.home_goals, f.away_goals] if f.home_team_id == them else [f.away_goals, f.home_goals]} for f in done]}
    bids = {b.player_uid: b.status.label.name for b in optional(s, "transfer_offers") if b.buyer_club_uid == club_uid and b.player_uid}
    bids |= {b.player_uid: b.status.label.name for b in optional(s, "loan_offers") if b.borrower_club_uid == club_uid and b.player_uid}
    return {"bids": bids, "opponent": opponent, "budget": budget, "wage_room": room, "permit_rule": permit, "targets": targets,
            "rivals": [rival(p) | {"wage": p.contract.wage if p.contract and not p.on_loan else None} for p in everyone if p.team_id in rivals and p.attributes and p.positions]}


def facts_of(p):
    return {"uid": p.uid, "name": p.name, "age": p.age, "position": ", ".join(POS[x] for x in p.natural_positions + p.accomplished_positions if x in POS),
            "familiarity": {k.upper(): v for k, v in dataclasses.asdict(p.positions).items()},
            "attrs": {k: v for k, v in dataclasses.asdict(p.attributes).items() if k not in HIDDEN}}


def youth(s, everyone, club, league_comp, hurt, folder):
    """Our own players of 21 or under in every squad and out on loan, others of that age at rival clubs, and how ours were rated a while ago."""
    today = s.info.game_date
    known = [p for p in everyone if p.age and p.age <= 21 and p.attributes and p.positions and p.natural_positions]
    ours = [p for p in known if (p.club_uid == club.club_uid and not p.on_loan) or (p.on_loan and p.loan_parent_club_uid == club.club_uid)]
    rivals = {c for f in s.fixtures() if f.competition_id == league_comp for c in (f.home_club_uid, f.away_club_uid)} - {club.club_uid}
    ids, played = {p.uid for p in ours}, {}
    start = today.replace(month=7, day=1, year=today.year - (today.month < 7))
    for m in s.player_match_stats():
        if m.player_uid in ids and m.has_stats and m.minutes and m.date >= start:
            played.setdefault(m.player_uid, []).append((m.minutes, m.rating))
    before, since = {}, None
    names = [f.name for f in dataclasses.fields(type(ours[0].attributes))] if ours else []
    for f in sorted(folder.glob("*.json.gz")) if folder else ():  # the oldest import that is at least three weeks and at most four months back
        try:
            if 21 <= (today - date.fromisoformat(f.name[:10])).days <= 120:
                with gzip.open(f, "rt", encoding="utf-8") as g:
                    old = json.load(g)["players"]
                before = {p["uid"]: {k: v for k, v in zip(names, p["attrs"]) if k not in HIDDEN} for p in old if p["uid"] in ids and len(p["attrs"] or ()) == len(names)}
                since = day(date.fromisoformat(f.name[:10]))
                break
        except (OSError, ValueError, KeyError, EOFError):
            continue
    out = []
    for p in ours:
        c, games = p.contract, played.get(p.uid, [])
        rated = [r for _, r in games if r]
        out.append(facts_of(p) | {
            "squad": p.team_slot if not p.on_loan else None, "away": (p.club_short_name or p.club_name) if p.on_loan else None, "back": day(p.loan_end) if p.on_loan and p.loan_end else None,
            "condition": p.raw_condition, "sharpness": p.raw_match_sharpness, "morale": p.raw_morale, "hurt": hurt.get(p.uid), "deal": deal(p),
            "wage": c.wage if c else None, "expires": f"{c.end:%d/%m/%Y}" if c and c.end else "", "terms": c.kind.label.name if c and c.kind else "",
            "apps": len(games), "minutes": sum(m for m, _ in games), "rated": round(sum(rated) / len(rated), 2) if rated else None})
    return {"players": out, "since": since, "before": before,
            "peers": [{k: v for k, v in facts_of(p).items() if k not in ("uid", "name")} for p in known if p.club_uid in rivals]}


def values(record):
    return [getattr(record, f.name) for f in dataclasses.fields(record)] if record else None


def deal(p):
    """The terms a manager can see on the player's contract screen."""
    c, iso = p.contract, lambda d: d.isoformat() if d else None
    if not c:
        return None
    parent = p.loan_parent_club_name if p.on_loan else None
    return {"start": iso(c.start), "end": iso(c.end), "value": round(p.transfer_value) if p.transfer_value else None, "loan_from": parent,
            "loan_end": iso(p.loan_end) if parent else None, "trial": not c.wage and not c.kind and not parent,
            "option": next((x.parameter for x in c.clauses if x.kind.label.name == "OPTIONAL_EXTENSION_BY_CLUB" and x.parameter), None)}


def export(path, limits):
    """Yields the club and its results, then the player database, then the snapshot for training, so nobody waits for what comes later."""
    with fmsave.open(path) as s:
        club = next(iter(s.managed_clubs()), None)
        if club is None:
            raise ValueError("You don't manage a club in this save.")
        today, everyone = s.info.game_date, list(s.players())
        ours = [p for p in everyone if p.club_uid == club.club_uid]
        team = next((p.team_id for p in ours if p.team_slot == 0), None)
        if team is None:
            raise ValueError("Couldn't find your senior squad in this save.")

        tactic = next((t for t in optional(s, "tactics") if t.team_id == team and t.index == 0), None)
        labels = {t.number: SLOTS.get(t.in_possession_positions[0].label.name if t.in_possession_positions else "")
                  for t in (tactic.slots if tactic else ())}
        picked = {}
        for x in optional(s, "selections"):
            if x.team_id == team:
                picked[x.player_uid] = f"S{x.slot + 1}" if x.substitute else labels.get(x.slot) or ""

        hurt, long_term = {}, set()
        for i in optional(s, "injuries"):  # the save lists past injuries, but not who is fit again
            sev = i.severity.raw if i.severity else 0
            if i.date and sev >= 3 and today - i.date <= timedelta(days=60):
                long_term.add(i.player_uid)
            if i.club_uid == club.club_uid and i.date and today - i.date <= timedelta(days=35 if sev >= 3 else 12) and sev >= 2:
                hurt[i.player_uid] = day(i.date)

        players = []
        for p in ours:
            if p.team_slot != 0 and p.uid not in picked:
                continue
            c = p.contract
            players.append({
                "uid": p.uid, "name": p.name, "age": p.age, "picked": picked.get(p.uid, ""), "senior": p.team_slot == 0,
                "position": ", ".join(POS[x] for x in p.natural_positions + p.accomplished_positions if x in POS),
                "familiarity": {k.upper(): v for k, v in dataclasses.asdict(p.positions).items()},
                "attrs": {k: v for k, v in dataclasses.asdict(p.attributes).items() if k not in HIDDEN},
                "condition": p.raw_condition, "sharpness": p.raw_match_sharpness, "fatigue_raw": p.raw_fatigue,
                "morale": p.raw_morale, "hurt": hurt.get(p.uid), "on_loan": bool(p.on_loan),
                "deal": deal(p),
                "wage": c.wage if c else None, "expires": f"{c.end:%d/%m/%Y}" if c and c.end else ""})

        league = {t.competition_id for t in optional(s, "league_tables")
                  if any(getattr(r, "team_id", None) == team for r in getattr(t, "rows", ()))}
        ours_in = Counter(f.competition_id for f in s.fixtures() if team in (f.home_team_id, f.away_team_id) and f.competition_id != 131)
        main_comp = ours_in.most_common(1)[0][0] if ours_in else None
        if ours_in[main_comp] >= 10:  # before the season starts there is no league table to go by
            league.add(main_comp)
        kind = lambda cid: "Friendly" if cid == 131 else "League" if cid in league else "Competitive"
        table = next((t.rows for t in optional(s, "league_tables") if t.competition_id == main_comp and any(r.team_id == team for r in t.rows)), ())
        place = {r.team_id: r.position for r in table if r.played}
        standing = next(({"position": r.position, "of": len(table), "points": r.points, "played": r.played} for r in table if r.team_id == team), None)
        if standing:
            standing |= {"history": positions([f for f in s.fixtures() if f.competition_id == main_comp], team, standing["position"]), "matches": ours_in[main_comp]}
        teams = {}
        for t in optional(s, "team_match_stats"):
            if team in (t.home_team_id, t.away_team_id):
                teams.setdefault((t.date, t.home_team_id, t.away_team_id), {})[t.team_id] = t
        ids = {p.uid for p in ours}
        by_game = {}
        for m in s.player_match_stats():
            if m.player_uid in ids and m.has_stats and m.rating:
                by_game.setdefault((m.date, m.opponent_team_id), []).append(m)
        matches, coming = [], []
        for f in s.fixtures():
            if team not in (f.home_team_id, f.away_team_id):
                continue
            home = f.home_team_id == team
            opp = f.away_team_id if home else f.home_team_id
            names = (f.home_club_short_name, f.away_club_short_name)
            if not f.played or f.home_goals is None:
                if f.date >= today:
                    coming.append((f.date, {"date": day(f.date), "opponent": names[home], "home": home, "competition": kind(f.competition_id),
                                            "rank": place.get(opp) if f.competition_id == main_comp else None}))
                continue
            both, stats = teams.get((f.date, f.home_team_id, f.away_team_id), {}), {}
            if len(both) == 2:
                h, a = both[f.home_team_id], both[f.away_team_id]
                pair = lambda fn: [fn(h), fn(a)]
                stats = {"possession": pair(lambda t: t.possession_percent), "shots": pair(lambda t: t.shots),
                         "on_target": pair(lambda t: t.shots_on_target), "xg": pair(lambda t: round(t.expected_goals, 2)),
                         "clear_cut": pair(lambda t: t.clear_cut_chances), "corners": pair(lambda t: t.corners),
                         "progressive": pair(lambda t: t.progressive_passes),
                         "passes": pair(lambda t: ratio(t.passes_completed, t.passes_attempted)),
                         "crosses": pair(lambda t: ratio(t.crosses_completed, t.crosses_attempted)),
                         "fouls": pair(lambda t: t.fouls_made), "yellows": pair(lambda t: t.yellow_cards),
                         "reds": pair(lambda t: t.red_cards), "distance": pair(lambda t: round(t.distance_km))}
            matches.append({"date": day(f.date), "home": names[0], "away": names[1], "score": [f.home_goals, f.away_goals],
                            "side": "home" if home else "away", "competition": kind(f.competition_id), "stats": stats,
                            "ratings": [{"name": m.player_name, "rating": round(m.rating, 1), "goals": m.goals,
                                         "assists": m.assists, "minutes": m.minutes,
                                         "started": m.entered_at_minute is None,
                                         "position": SLOTS.get(m.position.label.name) if m.position else None} for m in by_game.get((f.date, opp), ())]})
        training = next((t for t in optional(s, "training") if t.team_id == team), None)
        weeks = [{"start": day(w.week_start), "name": w.schedule_name,
                  "days": [{"date": day(d.day), "sessions": [c.label.name.replace("_", " ").capitalize() if c.label.name != "UNKNOWN"
                                                              else "Other" for c in d.sessions]} for d in w.days]}
                 for w in (training.weeks if training else ())
                 if w.week_start and today - timedelta(days=6) <= w.week_start <= today + timedelta(days=13)]
        yield {"club": club.club_name, "game_date": day(today), "build": s.info.build,
               "tactic": {"formation": tactic.name.split(" - ")[0], "mentality": tactic.mentality.label.name.replace("_", " ").capitalize(),
                          "style": tactic.style_name or "", "instructions": {}, "shapes": shapes(tactic)} if tactic else None,
               "players": players, "matches": matches, "fixtures": [f for _, f in sorted(coming, key=lambda t: t[0])[:8]], "training": weeks, "standing": standing}
        found = try_market(s, everyone, club.club_uid, team, main_comp, long_term, limits)
        if found:
            try:
                found["youth"] = youth(s, everyone, club, main_comp, hurt, limits.get("snapshots"))
            except Exception:  # worth having, but not worth losing the rest for
                PROBLEMS.add("youth squads")
        yield {"market": found}
        snapshot = {"game_date": today.isoformat(), "build": s.info.build,
                    "players": [{"uid": p.uid, "name": p.name, "age": p.age, "height": p.height_cm, "club": p.club_uid,
                                 "team": p.team_id, "ca": p.ability.current if p.ability else None,
                                 "pa": p.ability.potential if p.ability else None,
                                 "positions": values(p.positions),
                                 "attrs": values(p.attributes),
                                 "personality": values(p.personality),
                                 "feet": [p.left_foot, p.right_foot], "condition": p.raw_condition,
                                 "sharpness": p.raw_match_sharpness, "morale": p.raw_morale} for p in everyone]}
        for name in ("player_season_stats", "team_match_stats", "player_match_stats"):
            snapshot[name] = [{f.name: getattr(r, f.name) for f in dataclasses.fields(r) if f.name != "unknown"}
                              for r in optional(s, name)]
        yield snapshot


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    sys.stdout.reconfigure(encoding="utf-8")
    gc.set_threshold(200_000, 20, 50)  # millions of small records: looking for unused ones too often is a tenth of the run
    try:
        parts = export(sys.argv[1], (json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}) | {"snapshots": Path(sys.argv[2])})
        for _ in range(2):
            print(json.dumps(next(parts) | {"problems": sorted(PROBLEMS)}, ensure_ascii=False), flush=True)
        snap = next(parts)
    except (fmsave.FmSaveError if hasattr(fmsave, "FmSaveError") else Exception, ValueError, OSError) as e:
        sys.exit(f"{type(e).__name__}: {e}")
    folder = Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    if not PROBLEMS & {"player season stats", "team match stats", "player match stats"}:  # don't train on, or replace a good one with, half a snapshot
        with gzip.open(folder / f"{snap['game_date']}.json.gz", "wt", encoding="utf-8", compresslevel=5) as f:
            f.write(json.dumps(snap, default=str, separators=(",", ":")))
