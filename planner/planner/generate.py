"""Three varied, checked plans without an LLM (PlanGenerator.md, NLDayTrip.md 8).

Drafts are built from the pack alone (estimate, randomised greedy), then only a few of the best are run through the real
scheduler, which stays the only judge of validity."""
from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass, field

from .fallback import LEAD_S, MARGIN_S, _minutes
from .schedule import required_meals
from .timeutil import at
from .validate import MAX_STOPS

WALK_LEG_MIN = 25      # a leg this short is taken to be walk-only (the scheduler's 2 km walk limit) for the dinner free-time rule
DEFAULTS = {"draws": 48, "temperature": 1.0, "travel_weight": 0.006, "wait_weight": 0.01, "theme_boost": 2.0,
            "novelty_shown": 0.3, "verify_max": 10, "slack_min": 5, "mmr_lambda": 0.5, "min_diff_sights": 2}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("generator", {})}


def pack_config(cfg: dict) -> dict:
    """The planner config with the generator's pack size ([generator] sights, food) in place of [pack]'s."""
    g = cfg.get("generator", {})
    pc = {**cfg.get("pack", {})}
    for k in ("sights", "food"):
        if k in g:
            pc[k] = g[k]
    return {**cfg, "pack": pc}


# ---- 3.1 estimate ---------------------------------------------------------
@dataclass
class Est:
    ok: bool
    end: int | None = None            # epoch seconds the last stop ends
    wait_min: int = 0
    travel_min: int = 0
    meals: tuple = ()                 # required meals the draft serves
    starts: list = field(default_factory=list)
    legs: list = field(default_factory=list)     # minutes of each leg
    why: str = ""


def _cand(pack) -> dict:
    m = pack.__dict__.get("_cand_by_id")
    if m is None:
        m = pack.__dict__["_cand_by_id"] = {c["id"]: c for c in pack.candidates}
    return m


def _open_until(pack, pid, d, t) -> int | None:
    """The closing time of the opening interval that contains t (the place's own hours, not the shortlist's meal-window
    slot), or None when it is closed at t. Public holidays are not considered: the scheduler still checks every draft."""
    m = pack.__dict__.setdefault("_opening", {})
    if pid not in m:
        from places.hours import HoursError, parse
        from places.shortlist import wall
        try:
            m[pid] = [(wall(d, a), wall(d, b)) for a, b in parse(pack.items[pid].place.get("hours") or "").intervals(d, False)]
        except HoursError:
            m[pid] = []
    return next((b for a, b in m[pid] if a <= t < b), None)


def _windows(pack, req, meals_cfg):
    from places.shortlist import wall_window
    d = dt.date.fromisoformat(req.date)
    if meals_cfg is None:
        meals_cfg = {m["meal"]: m["window"] for m in pack.request.get("day", {}).get("meals_required", [])}
    return {m: wall_window(d, w) for m, w in meals_cfg.items()}


def estimate(draft, pack, req, cfg, meals_cfg=None, partial=False) -> Est:
    return _estimate(draft, pack, req, cfg, _windows(pack, req, meals_cfg), partial)


def _estimate(draft, pack, req, cfg, wins, partial=False) -> Est:
    """Simulate [(place_id, minutes)] with the pack only: arrival at the first stop is its earliest_arrival, later legs are the
    pack's travel hints. partial=True skips the 'at least 2 stops' rule (a draft still being built)."""
    g = settings(cfg)
    slack = int(g["slack_min"]) * 60
    max_wait = int(cfg.get("schedule", {}).get("max_wait_min", 45)) * 60
    free_max = int(cfg.get("schedule", {}).get("max_free_time_min", 120)) * 60
    cands = _cand(pack)
    need = required_meals(req, {m: None for m in wins})
    if len(draft) > MAX_STOPS[req.pace]:
        return Est(False, why="too_many_stops")
    if not partial and len(draft) < 2:
        return Est(False, why="too_few_stops")
    t, prev, wait, trav, served = None, None, 0, 0, []
    out = Est(True)
    for pid, minutes in draft:
        c, item = cands.get(pid), pack.items.get(pid)
        if c is None or item is None:
            return Est(False, why="unknown_place")
        if prev is None:
            arr = item.arrive
            leg = max(0, round((item.arrive - at(dt.date.fromisoformat(req.date), req.leave_after)) / 60))
        else:
            leg = pack.hints.get(prev, {}).get(pid)
            if leg is None:
                return Est(False, why="no_hint")
            arr = t + leg * 60
        fixed = "fixed_entry_times" in c
        food = c["kind"] in ("food", "drink")
        start, slot = None, None
        if food and not fixed:
            # as the scheduler judges a meal: it starts inside a meal window (checked below) and ends before the place
            # closes (checked at the end). The shortlist's slot also ends with the meal window, which would reject a late
            # lunch after a long visit that the scheduler accepts.
            start = arr
        for s in ([] if food and not fixed else item.slots):
            if fixed:
                if s.start >= arr:
                    start, slot = s.start, s
                    break
            elif arr <= s.latest_start - slack:
                start, slot = max(arr, s.start), s
                break
        if start is None:
            return Est(False, why="closed")
        meal, allowed = None, max_wait
        if food:
            # the scheduler does not wait for a meal window to open: the visit must already start inside it, with slack.
            # One exception it has: a dinner place reached on foot (a short leg) early becomes free time, up to max_free_time_min
            for m, (a, b) in sorted(((m, wins[m]) for m in c.get("meals", []) if m in wins), key=lambda x: x[1][0]):
                if a + slack <= arr <= b - slack:
                    meal = m
                    break
                if m == "dinner" and prev is not None and leg <= WALK_LEG_MIN and 0 < a - arr <= free_max and not fixed:
                    meal, start, allowed = m, max(start, a), free_max
                    break
            if meal is None:
                return Est(False, why="meal_window")
        end = start + minutes * 60
        if food and not fixed:
            close = _open_until(pack, pid, dt.date.fromisoformat(req.date), start)
            if close is None or end > close:
                return Est(False, why="closed")
        elif not fixed and end > slot.end:
            return Est(False, why="closed")
        if start - arr > allowed:
            return Est(False, why="wait")
        if end > item.leave - slack:
            return Est(False, why="late")
        wait += round((start - arr) / 60)
        trav += leg
        out.starts.append(start)
        out.legs.append(leg)
        if meal in need and meal not in served:
            served.append(meal)
        t, prev = end, pid
    out.end, out.wait_min, out.travel_min, out.meals = t, wait, trav, tuple(served)
    return out


# ---- 3.3 themes -----------------------------------------------------------
def _matches(c, theme) -> bool:
    return bool(set(c.get("tags", ())) & set(theme.get("tags", ()))) or c.get("category") in theme.get("categories", ())


def pick_themes(pack, g) -> list:
    """Up to two themes with at least 2 matching sights, ranked by the matching sights' scores; then None (pure best)."""
    sights = [c for c in pack.candidates if c["kind"] in ("sight", "activity")]
    ranked = []
    for key, th in g.get("themes", {}).items():
        m = [c for c in sights if _matches(c, th)]
        if len(m) >= 2:
            ranked.append((-sum(pack.items[c["id"]].score for c in m), key))
    ranked.sort()
    return [k for _, k in ranked[:2]] + [None]


# ---- 3.2 randomised drafts ------------------------------------------------
@dataclass
class Draft:
    stops: list
    theme: str | None
    est: Est
    value: float                 # with the theme's weights: orders the drafts of one theme
    neutral: float               # without them: compares drafts of different themes
    sights: frozenset = frozenset()

    @property
    def key(self):
        return tuple(p for p, _ in self.stops)


def _utilities(pack, g, theme_key, exclude) -> dict:
    th = g.get("themes", {}).get(theme_key) if theme_key else None
    out = {}
    for c in pack.candidates:
        u = pack.items[c["id"]].score
        if th and c["kind"] in ("sight", "activity") and _matches(c, th):
            u *= float(g["theme_boost"])
        if c["id"] in exclude:
            u *= float(g["novelty_shown"])
        out[c["id"]] = u
    top = max(out.values(), default=0) or 1.0
    return {k: v / top for k, v in out.items()}


def _value(stops, est, util, g) -> float:
    return sum(util[p] for p, _ in stops) - float(g["wait_weight"]) * est.wait_min - float(g["travel_weight"]) * est.travel_min


def _one(rng, pack, req, cfg, g, wins, util, need, cap):
    d = dt.date.fromisoformat(req.date)
    cands = _cand(pack)
    sights = [c for c in pack.candidates if c["kind"] in ("sight", "activity")]
    foods = [c for c in pack.candidates if c["kind"] in ("food", "drink")]
    T, tw = float(g["temperature"]), float(g["travel_weight"])
    stops, done, cur = [], set(), Est(True)
    now = at(d, req.leave_after)

    def choose(pool, missing=(), want=None, ahead=None):
        opts = []
        for c in pool:
            if c["id"] in done:
                continue
            trial = stops + [(c["id"], _minutes(c, req.pace, False))]
            e = _estimate(trial, pack, req, cfg, wins, partial=True)
            if not e.ok:
                continue
            if want and want not in e.meals:
                continue
            if any(e.end > wins[m][0] and e.end > wins[m][1] - MARGIN_S for m in missing):
                continue
            if ahead and len(trial) >= cap - len(missing) and not any(f["id"] not in done and ahead in f.get("meals", []) and
                                 ahead in _estimate(trial + [(f["id"], _minutes(f, req.pace, False))], pack, req, cfg, wins, True).meals
                                 for f in foods):
                continue        # the last sight there is room for: the owed meal must be possible right after it
            opts.append((c, trial, e))
        if not opts:
            return None
        w = [math.exp((util[c["id"]] - tw * e.legs[-1]) / T) for c, _, e in opts]
        return rng.choices(opts, weights=w)[0]

    while len(stops) < cap:
        have = set(cur.meals)
        missing = [m for m in need if m not in have]
        due = next((m for m in missing if now + LEAD_S >= wins[m][0]), None)
        if due:
            pick = choose([c for c in foods if due in c.get("meals", [])], want=due)
            if pick:
                c, stops, cur = pick[0], pick[1], pick[2]
                done.add(c["id"])
                now = cur.end
                continue
        elif len(stops) >= cap - len(missing):
            # only room for the meals still owed: place the next one now (a dinner place reached early gives free time)
            pick = choose([c for c in foods if missing[0] in c.get("meals", [])], want=missing[0]) if missing else None
            if pick is None:
                break
            c, stops, cur = pick[0], pick[1], pick[2]
            done.add(c["id"])
            now = cur.end
            continue
        pick = choose(sights, missing, ahead=missing[0] if missing else None)
        if not pick:
            break
        c, stops, cur = pick[0], pick[1], pick[2]
        done.add(c["id"])
        now = cur.end
    if len(stops) < 2 or any(m not in cur.meals for m in need):
        return None
    return stops, cur


def draw_drafts(pack, req, cfg, theme_key, draws, rng, exclude=(), meals_cfg=None) -> list:
    """Randomised greedy drafts for one theme (None = pure best), best value first, without duplicates."""
    g = settings(cfg)
    wins = _windows(pack, req, meals_cfg)
    need = required_meals(req, {m: None for m in wins})
    util, neutral = _utilities(pack, g, theme_key, set(exclude)), _utilities(pack, g, None, set(exclude))
    cap = MAX_STOPS[req.pace]
    seen, out = set(), []
    for _ in range(draws):
        r = _one(rng, pack, req, cfg, g, wins, util, need, cap)
        if r is None:
            continue
        stops, est = r
        key = tuple(p for p, _ in stops)
        if key in seen:
            continue
        seen.add(key)
        out.append(Draft(stops, theme_key, est, _value(stops, est, util, g), _value(stops, est, neutral, g),
                         frozenset(p for p, _ in stops if _cand(pack)[p]["kind"] in ("sight", "activity"))))
    out.sort(key=lambda x: (-x.value, x.key))
    return out


# ---- 3.4, 3.5 verify and pick ----------------------------------------------
@dataclass
class Generated:
    plans: list = field(default_factory=list)        # [(Draft, Result)] picked
    themes: list = field(default_factory=list)
    drawn: int = 0                                   # drafts found by the estimate (after de-duplication)
    verified: int = 0                                # real scheduler calls
    passed: int = 0
    failed: list = field(default_factory=list)       # [{"stops": [...], "theme": ..., "errors": [codes]}]


def _diff_ok(a, b, k) -> bool:
    return min(len(a - b), len(b - a)) >= k


def jaccard(a, b) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def generate(sched, pack, req, cfg, n=3, seed=0, exclude=()) -> Generated:
    g = settings(cfg)
    themes = pick_themes(pack, g)
    per = max(1, int(g["draws"]) // len(themes))
    lists = {t: draw_drafts(pack, req, cfg, t, per, random.Random(f"{seed}:{t}"), exclude, sched.lib.cfg.meals) for t in themes}
    out = Generated(themes=[t for t in themes if t])
    out.drawn = sum(len(v) for v in lists.values())
    ok, seen = [], set()
    budget = int(g["verify_max"])
    while out.verified < budget:
        progressed = False
        for t in themes:
            nxt = next((x for x in lists[t] if x.key not in seen), None)
            if nxt is None:
                continue
            seen.add(nxt.key)
            progressed = True
            res = sched.schedule(req, nxt.stops, pack_ids=pack.ids, pool=pack)
            out.verified += 1
            if res.errors:
                out.failed.append({"stops": [list(s) for s in nxt.stops], "theme": t, "errors": sorted({e.code for e in res.errors})})
            else:
                out.passed += 1
                ok.append((nxt, res))
            if out.verified >= budget:
                break
        if not progressed:
            break
    k = int(g["min_diff_sights"])
    picked: list = []
    pool = sorted(ok, key=lambda x: (-x[0].neutral, x[0].key))
    while pool and len(picked) < n:
        cand = [x for x in pool if all(_diff_ok(x[0].sights, p[0].sights, k) for p in picked)]
        if not cand:
            break
        best = max(cand, key=lambda x: x[0].neutral - float(g["mmr_lambda"]) * max((jaccard(x[0].sights, p[0].sights) for p in picked),
                                                                                    default=0.0))
        picked.append(best)
        pool.remove(best)
    out.plans = picked
    return out
