"""The planner: pack -> code plan (fallback.py) -> DayPlan. Opt-in (use_llm=True): Claude draft -> scheduler/validator (retry) -> fallback -> narrative."""
from __future__ import annotations

import datetime as dt
import functools
import re
import time
import unicodedata
import tomllib
import zipfile
from pathlib import Path

from pydantic import BaseModel

from . import fallback as fb
from . import freetime
from . import generate as gen
from . import narrative as nar
from . import pack as packmod
from .llm import LLM, REFUSAL, first_message, retry_message
from .models import DISCLAIMERS, DayPlan, PlanRequest, Usage, Visit
from .schedule import Err, Router, Scheduler
from .timeutil import iso
from reach.calendar import DEFAULT_TZ, use_tz
from .validate import validate_draft

ROOT = Path(__file__).resolve().parents[2]


def _feed_dates(engine) -> str:
    parts = []
    for f in engine.feeds:
        date = None
        try:
            with zipfile.ZipFile(f.path) as z:
                if "feed_info.txt" in z.namelist():
                    m = re.search(r"\b(\d{8})-", z.read("feed_info.txt").decode("utf-8", "ignore"))
                    if m:
                        d = m.group(1)
                        date = f"built {d[:4]}-{d[4:6]}-{d[6:]}"
        except (OSError, zipfile.BadZipFile):
            pass
        valid = f"valid {f.first_date[:4]}-{f.first_date[4:6]}-{f.first_date[6:]} to {f.last_date[:4]}-{f.last_date[4:6]}-{f.last_date[6:]}"
        parts.append(f"{f.id} {date + ', ' if date else ''}{valid}")
    return "; ".join(parts)


def zoned(fn):
    """Run a planner call in its region's time zone (the engine's), so two regions can share a process."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with use_tz(getattr(self.engine, "tz", DEFAULT_TZ)):
            return fn(self, *a, **kw)
    return wrapper


class Planner:
    def __init__(self, engine, places, cfg: dict, client=None, accepted_legs=None, backend="api", runner=None):
        self.engine, self.lib, self.cfg = engine, places, cfg
        self.region = getattr(engine, "region", None)
        self.backend, self._runner = backend, runner
        self._client = client
        self._llm = None
        self.router = Router(engine)
        self.sched = Scheduler(engine, places, cfg, self.router)
        self.accepted_legs = accepted_legs
        self._attempt_errors = []
        self._attempt_drafts = []
        self._accepted_draft = None
        self.last_generation = None
        self.tags = set(places.cfg.vocab.get("tags", [])) | set(places.cfg.vocab.get("cuisine", []))
        self.tags |= set(places.cfg.vocab.get("sight_categories", [])) | set(places.cfg.vocab.get("food_categories", []))

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = LLM(self._client, self.cfg, self.backend, self._runner)
        return self._llm

    @property
    def model(self) -> str:
        if self.backend == "local":
            return self.cfg.get("local", {}).get("model_label", "local-planner")
        return self.cfg.get("model", {}).get("name", "claude-sonnet-5-5")

    @property
    def compact_pack(self) -> bool:
        """The compact pack is for the local backend only; the Claude backends always get the full pack."""
        return self.backend == "local" and self.cfg.get("pack", {}).get("profile", "full") == "compact"

    # ------------------------------------------------------------------------
    @property
    def origins(self) -> dict:
        """The region's start points; the default region's when the engine was loaded without one."""
        from .models import origins
        return self.region.origins_by_id if self.region is not None else origins()

    @zoned
    def plans(self, req: PlanRequest, n: int = 3, seed: int = 0, exclude=(), debug: bool = False) -> list[DayPlan]:
        """Up to n different checked plans from code alone (generate.py); no model call. Always at least one DayPlan:
        the single fallback plan when no generated draft verifies, or a no_plan result."""
        t0 = time.perf_counter()
        req.check_interests(self.tags)
        self._attempt_errors, self._attempt_drafts, self._accepted_draft = [], [], None
        self.last_generation = None
        pack = packmod.build(self.lib, self.engine, req, gen.pack_config(self.cfg), compact=False)
        warnings = [w for w in pack.warnings if not w.startswith(("hours last checked", "draft records"))]
        if len(pack.candidates) < 2:
            errs = [Err("no_journey", "fewer than two places can be reached and visited within the requested hours")]
            return [self._no_plan(req, errs, warnings, Usage(), t0, "fallback", 0, debug)]
        out = gen.generate(self.sched, pack, req, self.cfg, n=n, seed=seed, exclude=set(exclude))
        self.last_generation = out
        info = {"themes": out.themes, "drawn": out.drawn, "verified": out.verified, "passed": out.passed, "failed": out.failed}
        plans, titles = [], set()
        for draft, res in out.plans:
            assert not res.errors      # nothing is shown that has not passed the scheduler
            usage = Usage()
            whys = {c["id"]: _fallback_why(pack.items[c["id"]]) for c in pack.candidates}
            th = self.cfg.get("generator", {}).get("themes", {}).get(draft.theme) if draft.theme else None
            title = self._generated_title(req, pack, draft, th, avoid=titles)
            titles.add(title)
            plan = self._finish(req, pack, draft.stops, res, "generated", 0, usage, warnings, title, whys, t0, debug)
            plans.append(plan)
        if not plans:
            stops, fres = fb.build(self.sched, pack, req)
            if stops is None:
                errs = fres.errors if fres is not None else []
                return [self._no_plan(req, errs, warnings, Usage(), t0, "fallback", 0, debug)]
            assert not fres.errors
            whys = {c["id"]: _fallback_why(pack.items[c["id"]]) for c in pack.candidates}
            sights = [p for p, _ in stops if pack.items[p].place.get("kind") in ("sight", "activity")] if stops else []
            plans = [self._finish(req, pack, stops, fres, "fallback", 0, Usage(), warnings, self._sights_title(req, pack, sights), whys, t0,
                                  debug)]
        if debug:
            for p in plans:
                p.debug = {**(p.debug or {}), "generator": info}
        return plans

    def _generated_title(self, req, pack, draft, th, avoid=()) -> str:
        return self._sights_title(req, pack, [p for p, _ in draft.stops if p in draft.sights], th, avoid)

    def _sights_title(self, req, pack, sights, th=None, avoid=()) -> str:
        """'<theme>: <best sight> and <next>'. The theme label only when every sight in the plan matches it (a draw's
        theme is a bias, not a guarantee, and a broad label such as "Beaches and nature" misleads on a plan of walks);
        otherwise just the two names. A title in `avoid` (an earlier plan of the same answer) is replaced by the next
        pair of the plan's sights that gives a new one. No sights: 'A day from <origin>'."""
        if not sights:
            return _fallback_title(req)
        cand = {c["id"]: c for c in pack.candidates}
        fits = {p for p in sights if th and p in cand and gen._matches(cand[p], th)}
        label = th["label"] + ": " if th and len(fits) == len(sights) else ""
        order = sorted(sights, key=lambda p: (p not in fits, -pack.items[p].score)) if label else \
            sorted(sights, key=lambda p: -pack.items[p].score)
        pairs = [order[:2]] + [[a, b] for i, a in enumerate(order) for b in order[i + 1:]]
        titles = [label + " · ".join(self.lib.get(p).name for p in pair) for pair in pairs]     # names may contain "and"
        return next((t for t in titles if t not in avoid), titles[0])

    @zoned
    def plan(self, req: PlanRequest, use_llm: bool = False, debug: bool = False) -> DayPlan:
        if not use_llm:
            return self.plans(req, n=1, debug=debug)[0]
        t0 = time.perf_counter()
        req.check_interests(self.tags)
        usage = Usage()
        self._attempt_errors, self._attempt_drafts, self._accepted_draft = [], [], None
        pack = packmod.build(self.lib, self.engine, req, self.cfg, compact=self.compact_pack)
        warnings = [w for w in pack.warnings if not w.startswith(("hours last checked", "draft records"))]
        if len(pack.candidates) < 2:
            errs = [Err("no_journey", "fewer than two places can be reached and visited within the requested hours")]
            return self._no_plan(req, errs, warnings, usage, t0, "fallback", 0, debug)

        stops, res, attempts, source = None, None, 0, "fallback"
        last_errs: list[Err] = []
        draft_title = ""
        whys: dict = {}
        if use_llm:
            stops, res, attempts, last_errs, draft_title, whys, why_failed = self._llm_loop(req, pack, usage)
            if stops is not None:
                source = "llm"
            else:
                warnings.append("Built without the language model: " + why_failed)
        if stops is None:
            stops, fres = fb.build(self.sched, pack, req)
            if stops is None:
                errs = fres.errors if fres is not None else last_errs
                return self._no_plan(req, errs, warnings, usage, t0, "fallback", attempts, debug)
            res = fres
            whys = {c["id"]: _fallback_why(pack.items[c["id"]]) for c in pack.candidates}
            draft_title = _fallback_title(req)
        assert not res.errors      # nothing is shown that has not passed the validator
        return self._finish(req, pack, stops, res, source, attempts, usage, warnings, draft_title, whys, t0, debug)

    # ------------------------------------------------------------------------
    def _llm_loop(self, req, pack, usage):
        retries = int(self.cfg.get("retries", {}).get("max_retries", 2))
        messages = [first_message(pack.dumps())]
        errs: list[Err] = []
        attempts = 0
        why_failed = ""
        for _ in range(1 + retries):
            cr = self.llm.draft(messages)
            attempts += 1
            _add_usage(usage, cr.usage)
            if cr.error:
                why_failed = f"the model call failed ({cr.error})."
                return None, None, attempts, errs, "", {}, why_failed
            if cr.stop_reason == REFUSAL:
                return None, None, attempts, errs, "", {}, "the model declined the request."
            if cr.parsed is None:
                errs = [Err("schema", "the reply was cut off or was not valid JSON for the draft format")]
                self._attempt_errors.append(["schema"])
                entry = {"draft": None, "errors": [e.to_json() for e in errs]}
                if cr.raw:
                    entry = {"draft": None, "raw": cr.raw, "errors": entry["errors"]}
                self._attempt_drafts.append(entry)
                res = None
            else:
                errs, res = validate_draft(self.sched, req, cr.parsed, pack.ids, pack)
                if errs:
                    self._attempt_errors.append([e.code for e in errs])
                    self._attempt_drafts.append({"draft": self._draft_json(cr.parsed), "errors": [e.to_json() for e in errs]})
                if not errs:
                    draft = cr.parsed
                    self._accepted_draft = self._draft_json(draft)
                    return ([(s.place_id, s.visit_minutes) for s in draft.stops], res, attempts, [],
                            draft.title, {s.place_id: s.why for s in draft.stops}, "")
            if cr.assistant is None:
                messages.append({"role": "assistant", "content": "{}"})
            else:
                messages.append(cr.assistant)
            messages.append(retry_message(errs))
        codes = sorted({e.code for e in errs})
        return None, None, attempts, errs, "", {}, f"all {attempts} drafts failed the schedule check ({', '.join(codes)})."

    # ------------------------------------------------------------------------
    def _debug(self, on: bool):
        """Testing output: the accepted draft (null for a fallback or no plan) and every failed draft."""
        if not on:
            return None
        return {"draft": getattr(self, "_accepted_draft", None), "attempt_drafts": list(getattr(self, "_attempt_drafts", []))}

    def _no_plan(self, req, errs, warnings, usage, t0, source, attempts, debug=False):
        usage.latency_s = round(time.perf_counter() - t0, 3)
        d = dt.date.fromisoformat(req.date)
        cov = self.engine.coverage(d)
        warnings = list(dict.fromkeys(list(cov.warnings) + warnings))
        return DayPlan(request=req, status="no_plan", source=source, model=None, backend=self.backend, attempts=attempts,
                       warnings=warnings, errors=[e.to_json() for e in errs], usage=usage,
                       attempt_errors=list(getattr(self, "_attempt_errors", [])),
                       debug=self._debug(debug), disclaimers=self._disclaimers())

    def _disclaimers(self):
        credits = list(self.region.credits) if self.region is not None else []
        return [DISCLAIMERS[0], DISCLAIMERS[1].format(feeds=_feed_dates(self.engine)), DISCLAIMERS[2], *credits]

    def _draft_json(self, draft) -> dict:
        """A draft as kept in DayPlan.debug, with place names for reading (unknown ids keep no name)."""
        d = draft.model_dump(mode="json")
        for s in d["stops"]:
            p = self.lib.places.get(s["place_id"])
            s["name"] = p.name if p else None
        return d

    def _finish(self, req, pack, stops, res, source, attempts, usage, warnings, title, whys, t0, debug=False):
        d = dt.date.fromisoformat(req.date)
        safe = self.sched.safe_return(req, res)
        plan_b = self.sched.plan_b(req, res)
        w = list(warnings)
        w += list(pack.shortlist.coverage.warnings)
        w += res.warnings
        w += self.sched.accepted_leg_warnings(res, self.accepted_legs)
        stale = [p.name for p, *_ in res.visits
                 if p.provenance.checked is not None and (d - p.provenance.checked).days > self.lib.cfg.stale_days]
        if stale:
            w.append(f"Opening hours were last checked over {self.lib.cfg.stale_days} days ago for: " + ", ".join(stale) + ".")
        drafts = [p.name for p, *_ in res.visits if p.status != "confirmed"]
        if drafts:
            w.append("Draft place records (hours not confirmed): " + ", ".join(drafts) + ".")
        w += list(self.engine.warnings)
        res.timeline = freetime.apply(self.sched, req, res)      # after validation: long waits become free time
        res.timeline = _tidy_ends(res.timeline, req.origin.name)
        for e in res.timeline:
            if isinstance(e, Visit) and not e.reason:
                e.reason = whys.get(e.place_id, "")     # the model's why, or the fallback's shortlist reasons
        plan = DayPlan(request=req, source=source, model=self.model if source == "llm" else None, backend=self.backend, attempts=attempts,
                       title=title, timeline=res.timeline, home_by=iso(res.home_arrive) if res.home_arrive else None,
                       last_safe_return=safe, plan_b=plan_b, disclaimers=self._disclaimers(),
                       warnings=list(dict.fromkeys(w)), usage=usage, attempt_errors=list(self._attempt_errors),
                       debug=self._debug(debug))
        _respell(plan, {_fold(n): n for n in (o["name"] if isinstance(o, dict) else o.name for o in self.origins.values())})
        self._narrate(plan, whys)
        usage.latency_s = round(time.perf_counter() - t0, 3)
        return plan

    def _narrate(self, plan: DayPlan, whys: dict):
        if plan.source != "llm":
            return
        payload = nar.payload(plan.timeline, whys, plan.home_by)
        try:
            cr = self.llm.narrate(payload)
        except Exception:
            plan.warnings.append("The narrative was skipped.")
            return
        _add_usage(plan.usage, cr.usage)
        if cr.error or cr.parsed is None:
            plan.warnings.append("The narrative could not be produced; the timeline stands on its own.")
            return
        probs = nar.check(cr.parsed, plan.timeline, self.lib, plan.request.origin.name, plan.home_by)
        # one retry on the local backend only (Changes.md C); the Claude backends keep their single call
        retries = int(self.cfg.get("local", {}).get("narrative_retries", 0)) if self.backend == "local" else 0
        if probs and retries > 0 and cr.assistant is not None:
            try:
                cr = self.llm.narrate_retry(payload, cr, nar.retry_message(cr.parsed, probs, plan.timeline))
            except Exception:
                plan.warnings.append("The narrative was skipped.")
                return
            _add_usage(plan.usage, cr.usage)
            if cr.error or cr.parsed is None:
                plan.warnings.append("The narrative could not be produced; the timeline stands on its own.")
                return
            probs = nar.check(cr.parsed, plan.timeline, self.lib, plan.request.origin.name, plan.home_by)
        if probs:
            plan.warnings.append("The narrative was dropped because it failed the check: " + "; ".join(probs[:3]) + ".")
            return
        plan.narrative = cr.parsed.model_dump(mode="json")


def _add_usage(usage: Usage, u: dict):
    usage.calls.append(u)
    usage.input_tokens += u.get("input_tokens", 0)
    usage.output_tokens += u.get("output_tokens", 0)
    usage.cache_read_tokens += u.get("cache_read_tokens", 0)
    usage.cache_write_tokens += u.get("cache_write_tokens", 0)


SHORT_WALK_M = 50          # a walk this short between the start point and its own station is not shown


def _fallback_why(item) -> str:
    """A visit's reason in a code-made plan, written for the traveller, as sentences: the interests it matches (for a
    meal place, what the place is), then a weather caveat. The shortlist's other reasons (the usable window "open
    09:29-17:07", ride counts, fixed entry times, "daylight only", which the scheduler already respects) are planner
    inputs: shown to people, the window reads as wrong opening hours."""
    place = item.place
    tags = [w[len("matches "):] for w in item.why if w.startswith("matches ") and not w.startswith('matches "')]
    text = [w[len("matches "):] for w in item.why if w.startswith('matches "')]
    out = []
    if place.get("kind") == "food":
        out.append(_about(place))
    else:
        if tags:
            out.append("Matches your interests: " + ", ".join(t.replace("-", " ") for t in tags))
        if text:
            out.append("Matches " + text[0])
        if not out:                               # no interest matched: say what the place is (every visit carries a reason)
            out.append(_about(place))
    if "partly outdoors: check the weather" in item.why:
        out.append("Partly outdoors: check the weather")
    return " ".join(x if x.endswith((".", "…", "!", "?")) else x + "." for x in out if x)


def _about(place: dict, limit: int = 160) -> str:
    """The first sentence of the curated description, cut at a word boundary; else the cuisine or the category."""
    d = (place.get("description") or "").strip()
    if d:
        first = re.split(r"(?<=[.!?])\s", d, maxsplit=1)[0]
        return first if len(first) <= limit else first[:limit].rsplit(" ", 1)[0] + "…"
    if place.get("cuisine"):
        return "Cuisine: " + ", ".join(place["cuisine"])
    return str(place.get("category") or "").replace("-", " ").capitalize()


def _fold(name: str) -> str:
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold().strip()


NAME_FIELDS = {"board_stop", "alight_stop", "at", "from_", "to", "headsign", "change_at", "from_place", "target"}


def _respell(obj, by: dict) -> None:
    """In place, through the whole plan (timeline, plan B, last safe return): a stop name that is a start point's name
    without accents takes the start point's spelling (CP's feed writes "Porto Campanha" and "Porto Sao Bento").
    `by` maps folded names to start point names. Names only; ids and times are unchanged."""
    if isinstance(obj, list):
        for x in obj:
            _respell(x, by)
    elif isinstance(obj, dict):                   # plan B's next journey and the safe return's vehicles are plain dicts
        for k, v in obj.items():
            if k in NAME_FIELDS | {"from"} and isinstance(v, str):
                if v not in by.values() and _fold(v) in by:
                    obj[k] = by[_fold(v)]
            elif isinstance(v, (list, dict, BaseModel)):
                _respell(v, by)
    elif isinstance(obj, BaseModel):
        for f in type(obj).model_fields:
            v = getattr(obj, f)
            if f in NAME_FIELDS and isinstance(v, str):
                if v not in by.values() and _fold(v) in by:
                    setattr(obj, f, by[_fold(v)])
            elif isinstance(v, (list, dict, BaseModel)):
                _respell(v, by)


def _tidy_ends(timeline, origin: str) -> list:
    """Drop what a traveller does not need at the start and end of the day: a wait at the start point (they simply
    leave later), and a walk of at most SHORT_WALK_M between the start point and its own station. A first or last
    stop whose name is the start point's without accents takes the start point's spelling (CP's feed writes
    "Porto Campanha" and "Porto Sao Bento"). Times are unchanged."""
    tl = list(timeline)
    home = _fold(origin)
    while tl and tl[0].type == "wait" and tl[0].at == origin:
        tl.pop(0)
    if len(tl) > 1 and tl[0].type == "walk" and tl[0].from_ == origin and tl[0].metres <= SHORT_WALK_M and tl[1].type == "ride":
        if tl[1].board_stop == tl[0].to:
            tl[1].board_stop = origin
        tl.pop(0)
    if len(tl) > 1 and tl[-1].type == "walk" and tl[-1].to == origin and tl[-1].metres <= SHORT_WALK_M and tl[-2].type == "ride":
        if tl[-2].alight_stop == tl[-1].from_:
            tl[-2].alight_stop = origin
        tl.pop()
    if tl and tl[0].type == "ride" and _fold(tl[0].board_stop) == home:
        tl[0].board_stop = origin
    if tl and tl[-1].type == "ride" and _fold(tl[-1].alight_stop) == home:
        tl[-1].alight_stop = origin
    return tl


def _fallback_title(req) -> str:
    return f"A day from {req.origin.name}"


def load(engine=None, places=None, config="planner/config.toml", client=None, backend="api", runner=None, region=None,
         places_data=None, places_config=None) -> Planner:
    """A planner for a region (config/regions/<region>.toml; `region`, else YDT_REGION, else aveiro). A given engine or places
    library, and explicit `places_data` / `places_config` folders, win over the region file."""
    import places as places_pkg
    import reach
    cfg_path = Path(config)
    if not cfg_path.is_absolute() and not cfg_path.exists():
        cfg_path = ROOT / config
    with open(cfg_path, "rb") as f:
        cfg = tomllib.load(f)
    reg = engine.region if engine is not None and region is None and getattr(engine, "region", None) else reach.load_region(region)
    engine = engine or reach.load(region=reg.id)
    if getattr(engine, "region", None) is None:
        engine.region = reg
    places = places or places_pkg.load(places_data, engine=engine, config_dir=places_config, region=reg)
    acc = cfg.get("paths", {}).get("accepted_legs")
    acc = str(ROOT / acc) if acc else None
    return Planner(engine, places, cfg, client=client, accepted_legs=acc, backend=backend, runner=runner)
