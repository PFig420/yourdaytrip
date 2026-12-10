"""The code-only plan generator (PlanGenerator.md): estimate, drafts, verification, picking, interfaces. Offline."""
import dataclasses
import datetime as dt
import json
import random

import pytest
from fastapi.testclient import TestClient

from conftest import forced_fallback, request
from places.shortlist import Slot
from planner import generate as gen
from planner import pack as packmod
from planner.cli import main
from planner.models import ORIGINS
from planner.timeutil import at
from planner.validate import MAX_STOPS
from planner.web import create_app


@pytest.fixture(scope="module")
def built(pl):
    req = request()
    return req, packmod.build(pl.lib, pl.engine, req, gen.pack_config(pl.cfg))


def est(pl, built, draft, **kw):
    req, pk = built
    return gen.estimate(draft, pk, req, pl.cfg, pl.lib.cfg.meals, **kw)


def first_sight(pk):
    return next(c for c in pk.candidates if c["kind"] == "sight" and "slots" in c)


def stay(c):
    return c["visit_typical"]


def with_item(pk, pid, **changes):
    items = dict(pk.items)
    items[pid] = dataclasses.replace(items[pid], **changes)
    return dataclasses.replace(pk, items=items)


# ---- estimate -----------------------------------------------------------------------------------------------------
def test_estimate_a_plain_pair_is_feasible(pl, built):
    req, pk = built
    a = first_sight(pk)
    nxt = next(c for c in pk.candidates if c["kind"] == "sight" and c["id"] in pk.hints[a["id"]])
    r = est(pl, built, [(a["id"], stay(a)), (nxt["id"], stay(nxt))], partial=True)
    assert r.legs[1] == pk.hints[a["id"]][nxt["id"]] and r.starts[0] >= pk.items[a["id"]].arrive
    assert r.end > r.starts[1]


def test_estimate_a_closed_slot(pl, built):
    req, pk = built
    c = first_sight(pk)
    r = gen.estimate([(c["id"], stay(c))], with_item(pk, c["id"], slots=[]), req, pl.cfg, pl.lib.cfg.meals, partial=True)
    assert not r.ok and r.why == "closed"


def test_estimate_a_missed_enter_by(pl, built):
    req, pk = built
    c = first_sight(pk)
    it = pk.items[c["id"]]
    late = [Slot(it.arrive - 7200, it.arrive + 8 * 3600, it.arrive - 60)]       # the last entry is a minute before arrival
    r = gen.estimate([(c["id"], stay(c))], with_item(pk, c["id"], slots=late), req, pl.cfg, pl.lib.cfg.meals, partial=True)
    assert not r.ok and r.why == "closed"
    inside = [Slot(it.arrive - 7200, it.arrive + 8 * 3600, it.arrive + 3600)]
    assert gen.estimate([(c["id"], stay(c))], with_item(pk, c["id"], slots=inside), req, pl.cfg, pl.lib.cfg.meals, partial=True).ok


def test_estimate_a_wait_over_the_limit(pl, built):
    req, pk = built
    c = first_sight(pk)
    it = pk.items[c["id"]]
    limit = int(pl.cfg["schedule"]["max_wait_min"]) * 60
    for wait, ok in ((limit - 600, True), (limit + 600, False)):
        slots = [Slot(it.arrive + wait, it.arrive + wait + 4 * 3600, it.arrive + wait + 3600)]
        r = gen.estimate([(c["id"], stay(c))], with_item(pk, c["id"], slots=slots), req, pl.cfg, pl.lib.cfg.meals, partial=True)
        assert r.ok is ok and (ok or r.why == "wait")


def test_estimate_a_stop_that_ends_after_leave_by(pl, built):
    req, pk = built
    c = first_sight(pk)
    it = pk.items[c["id"]]
    r = gen.estimate([(c["id"], stay(c))], with_item(pk, c["id"], leave=it.arrive + 60), req, pl.cfg, pl.lib.cfg.meals, partial=True)
    assert not r.ok and r.why == "late"


def test_estimate_a_food_stop_outside_its_meal_window(pl, built):
    req, pk = built
    f = next(c for c in pk.candidates if c["kind"] == "food" and "lunch" in c["meals"])
    lunch_open = at(dt.date.fromisoformat(req.date), "12:00")
    assert pk.items[f["id"]].arrive < lunch_open       # first thing in the morning: far too early for lunch
    r = est(pl, built, [(f["id"], f["visit_min"])], partial=True)
    assert not r.ok and r.why == "meal_window"


def test_estimate_a_missing_hint_pair(pl, built):
    req, pk = built
    a = first_sight(pk)
    b = next(c for c in pk.candidates if c["id"] != a["id"] and c["kind"] == "sight")
    r = gen.estimate([(a["id"], stay(a)), (b["id"], stay(b))], dataclasses.replace(pk, hints={}), req, pl.cfg, pl.lib.cfg.meals, partial=True)
    assert not r.ok and r.why == "no_hint"


def test_estimate_pace_limits(pl, built):
    req, pk = built
    sights = [c for c in pk.candidates if c["kind"] == "sight"][: MAX_STOPS[req.pace] + 1]
    assert gen.estimate([(c["id"], 30) for c in sights], pk, req, pl.cfg, pl.lib.cfg.meals).why == "too_many_stops"
    assert gen.estimate([(sights[0]["id"], 30)], pk, req, pl.cfg, pl.lib.cfg.meals).why == "too_few_stops"


# ---- plans --------------------------------------------------------------------------------------------------------
def strip(plan):
    j = plan.to_json()
    j.pop("usage")
    return j


def test_same_seed_same_plans_other_seed_other_drafts(make, pl):
    p = make([])
    a, b = p.plans(request(), seed=3), p.plans(request(), seed=3)
    assert [strip(x) for x in a] == [strip(x) for x in b]
    req = request()
    pk = packmod.build(pl.lib, pl.engine, req, gen.pack_config(pl.cfg))
    keys = lambda seed: {d.key for d in gen.draw_drafts(pk, req, pl.cfg, None, 16, random.Random(f"{seed}:None"), (), pl.lib.cfg.meals)}
    assert keys(0) == keys(0) and keys(0) != keys(1)


def test_every_plan_is_valid_has_its_meals_and_respects_the_pace(make):
    for kw in ({}, {"pace": "packed"}, {"a": "09:30", "b": "22:30"}):
        p = make([])
        req = request(origin="aveiro-station", **kw)
        plans = p.plans(req)
        assert plans and all(x.status == "ok" and x.source == "generated" for x in plans), [x.errors for x in plans]
        assert len(p.last_generation.plans) == len(plans)
        for draft, _ in p.last_generation.plans:
            r = p.sched.schedule(req, draft.stops, pack_ids=None)
            assert not r.errors
            assert 2 <= len(draft.stops) <= MAX_STOPS[req.pace]
            meals = {v[4] for v in r.visits}
            assert {"lunch", "dinner"} & meals >= ({"lunch"} if kw.get("b") != "22:30" else {"lunch", "dinner"})
        for x in plans:
            assert x.model is None and x.attempts == 0 and x.narrative is None and x.title


def test_plans_differ_by_at_least_min_diff_sights(make):
    p = make([])
    plans = p.plans(request())
    sets = [d.sights for d, _ in p.last_generation.plans]
    assert len(sets) >= 2
    k = p.cfg["generator"]["min_diff_sights"]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            assert min(len(sets[i] - sets[j]), len(sets[j] - sets[i])) >= k
    assert len({tuple(d.key) for d, _ in p.last_generation.plans}) == len(plans)


def test_a_short_window_gives_fewer_plans_and_no_duplicates(make):
    p = make([])
    plans = p.plans(request(a="10:00", b="13:30"))
    assert plans and plans[0].status == "ok"
    assert len(plans) < 3
    keys = [tuple(d.key) for d, _ in p.last_generation.plans]
    assert len(keys) == len(set(keys))


def test_exclude_lowers_how_often_excluded_places_appear(make):
    p = make([])
    p.plans(request(), seed=0)
    shown = sorted({s for d, _ in p.last_generation.plans for s in d.sights})[:4]
    assert shown

    def appearances(exclude):
        n = 0
        for seed in range(4):
            p.plans(request(), seed=seed, exclude=exclude)
            n += sum(s in shown for d, _ in p.last_generation.plans for s in d.sights)
        return n

    assert appearances(shown) < appearances(())


def test_no_verified_draft_falls_back_to_the_single_fallback_plan(make):
    p = forced_fallback(make([]))
    plans = p.plans(request())
    assert len(plans) == 1 and plans[0].status == "ok" and plans[0].source == "fallback"
    assert p.plan(request()).source == "fallback"


def test_no_model_call(make):
    p = make([])
    p.plans(request())
    p.plan(request())
    assert p._client.calls == []


def test_plan_is_the_first_of_plans(make):
    p = make([])
    assert strip(p.plan(request())) == strip(p.plans(request(), n=1)[0])


def test_no_plan_comes_back_as_one_no_plan_result(make):
    plans = make([]).plans(request(a="08:00", b="08:20"))
    assert len(plans) == 1 and plans[0].status == "no_plan"


# ---- interfaces ---------------------------------------------------------------------------------------------------
BODY = {"origin": ORIGINS["porto-campanha"], "date": "2026-10-24", "leave_after": "08:00", "back_by": "21:00"}


def test_cli_plans(capsys):
    argv = ["plans", "--from", "porto-campanha", "--date", "2026-10-24", "--after", "08:00", "--back-by", "21:00"]
    assert main(argv + ["--json", "--n", "2"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert 1 <= len(out["plans"]) <= 2 and all(p["source"] == "generated" for p in out["plans"])
    shown = ",".join(e["place_id"] for e in out["plans"][0]["timeline"] if e["type"] == "visit")
    assert main(argv + ["--seed", "1", "--exclude", shown]) == 0
    assert "VISIT" in capsys.readouterr().out
    assert main(["plans", "--from", "porto-campanha", "--date", "2026-10-24", "--after", "08:00", "--back-by", "08:20"]) == 2


def test_http_plans(make):
    c = TestClient(create_app(make([])))
    r = c.post("/plans?n=3&seed=0", json=BODY)
    assert r.status_code == 200
    plans = r.json()["plans"]
    assert 1 <= len(plans) <= 3 and all(p["status"] == "ok" and p["source"] == "generated" for p in plans)
    j = c.post("/plans?n=2&map=true&debug=true&exclude=" + ",".join(e["place_id"] for e in plans[0]["timeline"] if e["type"] == "visit"), json=BODY).json()
    assert all(p["map"] is not None and p["debug"]["generator"]["verified"] >= 1 for p in j["plans"])
    assert c.post("/plans", json={**BODY, "back_by": "07:00"}).status_code == 422
    assert c.post("/plans", json={**BODY, "interests": ["nope"]}).status_code == 422
    assert c.post("/plans?n=0", json=BODY).status_code == 422


def test_estimate_accepts_a_late_lunch_the_scheduler_accepts(pl):
    """A meal starts inside its window and ends before the place closes, as the scheduler judges it; the shortlist slot,
    which ends with the meal window, is not the limit. Costa Nova beach 11:48-14:18, then a 14:25 lunch at Canastra
    (open to 02:00) running past 15:00."""
    req = request(date="2026-12-12", a="09:00", b="20:00", interests=["beach", "nature", "viewpoint"])
    pk = packmod.build(pl.lib, pl.engine, req, gen.pack_config(pl.cfg))
    draft = [("praia-costa-nova", 150), ("canastra-do-fidalgo-costa-nova", 90)]
    e = gen.estimate(draft, pk, req, pl.cfg, pl.lib.cfg.meals)
    assert e.ok and e.meals == ("lunch",)
    assert not pl.sched.schedule(req, draft, pack_ids=pk.ids, pool=pk).errors
    late = [("praia-costa-nova", 150), ("canastra-do-fidalgo-costa-nova", 90 + 12 * 60)]     # a "lunch" past closing
    assert gen.estimate(late, pk, req, pl.cfg, pl.lib.cfg.meals).why in ("closed", "late")
