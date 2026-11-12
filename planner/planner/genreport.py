"""Code-only evaluation of the plan generator (PlanGenerator.md 6). Free: it never builds an LLM client."""
from __future__ import annotations

import copy
import datetime as dt
import json
import random
import statistics
import time
from pathlib import Path

from .eval import ROOT, load_requests, p95
from .models import DayPlan
from .render import render
from .schedule import required_meals

SONNET_LOG = "planner/eval/runs/claude-sonnet-5-5-medium-2026-10-28-promptfix-current.jsonl"
SETS = ["planner/eval/requests.jsonl", "planner/eval/holdout.jsonl"]


def _min(a: str, b: str) -> int:
    return round((dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)).total_seconds() / 60)


def metrics(plan: DayPlan, lib) -> dict:
    """Figures read from the finished plan alone, so that the generator, the fallback and Sonnet are measured the same way."""
    visits = [e for e in plan.timeline if e.type == "visit" and not e.inserted]
    wait = sum(_min(e.from_, e.until) for e in plan.timeline if e.type == "wait")
    travel = sum(_min(e.depart, e.arrive) for e in plan.timeline if e.type == "walk") + \
        sum(_min(e.board_time, e.alight_time) for e in plan.timeline if e.type == "ride")
    need = required_meals(plan.request, lib.cfg.meals)
    got = {v.meal for v in visits if v.meal}
    sights = frozenset(v.place_id for v in visits if lib.get(v.place_id).kind in ("sight", "activity"))
    return {"visits": len(visits), "wait": wait, "travel": travel, "meals_ok": set(need) <= got, "needs_meal": bool(need), "sights": sights}


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def _jaccard(plans) -> list:
    out = []
    for i in range(len(plans)):
        for j in range(i + 1, len(plans)):
            a, b = plans[i]["sights"], plans[j]["sights"]
            out.append(len(a & b) / len(a | b) if a | b else 1.0)
    return out


def _summary(per_request: dict) -> dict:
    """per_request: id -> list of metric dicts (one per plan)."""
    allp = [m for ms in per_request.values() for m in ms]
    need = [m for m in allp if m["needs_meal"]]
    jac = [x for ms in per_request.values() for x in _jaccard(ms)]
    return {"requests": len(per_request), "with_plan": sum(bool(ms) for ms in per_request.values()), "plans": len(allp),
            "visits": _mean(m["visits"] for m in allp), "wait": _mean(m["wait"] for m in allp),
            "travel": _mean(m["travel"] for m in allp), "jaccard": _mean(jac) if jac else None,
            "meals": (sum(m["meals_ok"] for m in need) / len(need)) if need else None, "meal_plans": len(need)}


def run_generator(pl, reqs, n=3) -> tuple[dict, list]:
    """-> ({id: [metrics]}, rows). Asserts that every returned plan re-checks with no scheduler error."""
    import planner as pkg
    per, rows = {}, []
    for rid, req in reqs:
        t0 = time.perf_counter()
        plans = pl.plans(req, n=n)
        lat = time.perf_counter() - t0
        g = pl.last_generation
        ok = [p for p in plans if p.status == "ok"]
        if g is not None:
            for draft, res in g.plans:
                again = pl.sched.schedule(req, draft.stops, pack_ids=None)
                assert not again.errors, (rid, [e.code for e in again.errors])
        per[rid] = [metrics(p, pl.lib) for p in ok]
        rows.append({"id": rid, "plans": len(per[rid]), "fallback": any(p.source == "fallback" for p in ok),
                     "drawn": g.drawn if g else 0, "verified": g.verified if g else 0, "passed": g.passed if g else 0,
                     "latency": lat, "plan_objs": ok})
    return per, rows


def run_fallback(pl, reqs) -> dict:
    import planner as pkg
    cfg = copy.deepcopy(pl.cfg)
    cfg["generator"] = {"verify_max": 0}            # no generator pack size, no verification: fallback.build on the [pack] sizes
    fb = pkg.Planner(pl.engine, pl.lib, cfg, accepted_legs=pl.accepted_legs)
    fb.router, fb.sched.router = pl.router, pl.router
    per = {}
    for rid, req in reqs:
        p = fb.plans(req, n=1)[0]
        assert p.status != "ok" or p.source == "fallback"
        per[rid] = [metrics(p, pl.lib)] if p.status == "ok" else []
    return per


def load_sonnet(pl, ids) -> tuple[dict, dict]:
    per, plans = {}, {}
    for line in open(ROOT / SONNET_LOG, encoding="utf-8"):
        r = json.loads(line)
        if r["id"] not in ids:
            continue
        ok = r["status"] == "ok" and r["source"] == "llm"
        if ok:
            plans[r["id"]] = DayPlan.model_validate(r["plan"])
        per[r["id"]] = [metrics(plans[r["id"]], pl.lib)] if ok else []
    return per, plans


def _row(name, s):
    f = lambda x, p=1: "n/a" if x is None or x != x else f"{x:.{p}f}"
    meals = "n/a" if s["meals"] is None else f"{s['meals']:.0%} of {s['meal_plans']}"
    return (f"| {name} | {s['with_plan']} / {s['requests']} | {s['plans']} | {f(s['visits'])} | {f(s['wait'], 0)} | {f(s['travel'], 0)} | "
            f"{meals} | {f(s['jaccard'], 2)} |")


def blind_sample(pl, rows, sonnet_plans, k=10, seed=7):
    """Ten requests where both have a plan; A/B in a random order per request, with the source stripped."""
    best = {r["id"]: next((p for p in r["plan_objs"] if p.source == "generated"), None) for r in rows}
    both = sorted(i for i, p in best.items() if p is not None and i in sonnet_plans and not i.startswith("h"))
    rng = random.Random(seed)
    pick = rng.sample(both, min(k, len(both)))
    parts = ["# Generator or Sonnet: blind sample", "",
             "Two plans per request, in a random order; which is which is in `generator-vs-sonnet-key.json`. Look at the plans, not the order.",
             "Rubric per plan, as in `sample-for-review.md`: sensible order / not rushed / interesting / meal well placed.", ""]
    key = {}
    for rid in pick:
        pair = [("generator", best[rid]), ("sonnet", sonnet_plans[rid])]
        rng.shuffle(pair)
        key[rid] = {"A": pair[0][0], "B": pair[1][0]}
        parts += [f"## {rid}", ""]
        for label, (_, plan) in zip("AB", pair):
            q = plan.model_copy(deep=True)
            q.narrative, q.title, q.usage.calls, q.debug = None, "", [], None
            text = render(q).split("\n", 1)[1]            # drops the title line, which holds the source, model and attempts
            parts += [f"### Plan {label}", "", "```", text.strip("\n"), "```", "",
                      "Sensible order [ ]  Not rushed [ ]  Interesting [ ]  Meal well placed [ ]  Acceptable: [ ] yes [ ] no", ""]
    return "\n".join(parts), key


def main(a) -> int:
    import planner as pkg
    pl = pkg.load(config=a.config)
    assert pl._client is None          # never an LLM client
    out_dir = ROOT / "planner/eval"
    report = ["# Generator report", "", f"Written {dt.date.today().isoformat()} by `python -m planner eval --generator`. Code only: no model call, no cost.", ""]
    every, rows_all, fb_all, sn_all, sonnet_plans = {}, [], {}, {}, {}
    sets = [a.set] if a.set != "planner/eval/requests.jsonl" else SETS
    for sp in sets:
        reqs = load_requests(ROOT / sp)
        if a.limit:
            reqs = reqs[: a.limit]
        per, rows = run_generator(pl, reqs)
        fb = run_fallback(pl, reqs)
        sn, sp_plans = load_sonnet(pl, {i for i, _ in reqs})
        every.update(per)
        rows_all += rows
        fb_all.update(fb)
        sn_all.update(sn)
        sonnet_plans.update(sp_plans)
        name = Path(sp).stem
        lat = [r["latency"] for r in rows]
        sizes = [sum(len(v) == k for v in per.values()) for k in (3, 2, 1, 0)]
        nfb = sum(r["fallback"] for r in rows)
        solo = [i for i, ms in fb.items() if ms]
        missed = [i for i in solo if not per[i]]
        report += [f"## {name} ({len(reqs)} requests)", "",
                   f"- Requests with 3 / 2 / 1 / 0 plans: **{sizes[0]} / {sizes[1]} / {sizes[2]} / {sizes[3]}** "
                   f"(a request with 1 plan is either a single generated plan or the fallback plan; {nfb} of the {len(reqs)} got the fallback plan because no draft verified)",
                   f"- Requests where `fallback.build` finds a plan: {len(solo)}; of those, with no plan from the generator: {len(missed)} {missed or ''}",
                   f"- Validity: 100 % (every returned plan re-checked with `Scheduler.schedule`, no errors; asserted)",
                   f"- Latency of `plans()`: p50 {statistics.median(lat):.2f} s, p95 {p95(lat):.2f} s, max {max(lat):.2f} s",
                   f"- Drafts verified: {sum(r['verified'] for r in rows)}, passed: {sum(r['passed'] for r in rows)} "
                   f"({sum(r['passed'] for r in rows) / max(1, sum(r['verified'] for r in rows)):.0%})", ""]
        report += ["| request | plans | drafts drawn | verified | pass rate | latency s |", "|---|---|---|---|---|---|"]
        for r in rows:
            pr = f"{r['passed'] / r['verified']:.0%}" if r["verified"] else "n/a"
            report.append(f"| {r['id']} | {r['plans']}{' (fallback)' if r['fallback'] else ''} | {r['drawn']} | {r['verified']} | {pr} | {r['latency']:.2f} |")
        report.append("")
    ids50 = {i for i in sn_all}
    report += ["## Comparison on the 50 requests of `requests.jsonl`", "",
               "Same figures read from each finished plan. Sonnet: the logged plans of "
               f"`{SONNET_LOG.split('/')[-1]}` (`source = llm` only; not re-run). Generator: all plans returned, including the single fallback plan when no draft verified. Fallback: `fallback.build` alone "
               "with the [pack] sizes it had before.", "",
               "| source | requests with a plan | plans | visits / plan | wait min | travel min | required meals placed | mean Jaccard |",
               "|---|---|---|---|---|---|---|---|",
               _row("generator (3 plans)", _summary({i: every[i] for i in ids50})),
               _row("generator, plan 1 only", _summary({i: every[i][:1] for i in ids50})),
               _row("fallback.build", _summary({i: fb_all[i] for i in ids50})),
               _row("Sonnet 5.5 medium", _summary(sn_all)), ""]
    both = {i for i in ids50 if every.get(i) and sn_all.get(i)}
    report += [f"Requests where both the generator and Sonnet have a plan: {len(both)}.", "",
               "The decision between the generator, OR-Tools and an optional LLM is Pedro's (`NLDayTrip.md` 8.3, 9). "
               "Read `generator-vs-sonnet-sample.md` before deciding.", ""]
    (out_dir / "generator-report.md").write_text("\n".join(report), encoding="utf-8")
    text, key = blind_sample(pl, rows_all, sonnet_plans)
    (out_dir / "generator-vs-sonnet-sample.md").write_text(text, encoding="utf-8")
    (out_dir / "generator-vs-sonnet-key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print("\n".join(report[:12]))
    return 0
