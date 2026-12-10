# PlanGenerator.md: three varied plans without an LLM

This is a build brief for a coding agent working in this repository. Read it fully before starting. Then read `NLDayTrip.md` §8 (the design this implements), `Planner.md` §4, §6 and §7, `planner/planner/fallback.py`, `planner/planner/pack.py`, and the "Decisions" in `planner/README.md`, including the entry "No LLM by default (2026-10-29)". Do the work in the order of §8. Record every choice this brief leaves open, dated, under "Decisions" in `planner/README.md`.

Written 2026-10-29.

## 0. Why

- Since 2026-10-29 the planner builds plans **without an LLM by default** (`Planner.plan(use_llm=False)`). The code-only plan is `fallback.py`: one greedy plan, the same every time, written as a fallback.
- **Pedro's decision:** the default design is code-only, and it should offer **three different, checked plans** per request, with "show me different ones" giving new plans. `NLDayTrip.md` §8 has the design.
- This brief builds it **on today's Aveiro data and engine**. The Netherlands version (MOTIS, Dutch places, user profile) comes later. So the search must not depend on the engine being fast: it works from the pack's travel-hint matrix and calls the real scheduler only to check finished drafts (§3.4).

**Measured today** (2026-10-29, eval requests r01–r08, Python engine): one fallback plan takes 0.15–0.4 s and 9–99 `Scheduler.schedule` calls. With MOTIS, each leg costs 30–60 ms (`spike/motis/REPORT.md`), so 50 drafts checked the fallback's way would take far too long.

## 1. Scope

**In:**
- `planner/planner/generate.py`: the generator (§3).
- `Planner.plans(...)` and the new default code path (§4).
- A CLI command, an HTTP endpoint, and 3 plans on the test page (§5).
- A code-only evaluation, a report and a blind comparison sample (§6).
- Tests (§7) and docs.

**Out:**
- User profiles, the city catalogue, MOTIS and Dutch data (`NLDayTrip.md` §4–§7).
- Any change to the LLM path, the prompts, the scheduler or validator rules, `fallback.py`'s behaviour, the engine, or the places data.
- OR-Tools. It is `NLDayTrip.md` §8.3's plan B, to try only if §6 shows the greedy plans are poor, and only with Pedro's go-ahead.

## 2. What you build on

| Piece | Where | What it gives you |
|---|---|---|
| Pack | `pack.build(lib, engine, req, cfg)` | `candidates` (dicts sorted by score: `id`, `kind`, `category`, `tags`, `cluster`, `slots` with `from`/`to`/`enter_by` or `fixed_entry_times`, `visit_min`, `visit_typical`, `meals`, `earliest_arrival`, `leave_by`), `items` (`places.shortlist.Item`, with `score` and `why`) and `hints` (`id → {id: minutes}`, travel time between candidates at `leave_after + 3 h`, pairs over `hint_max_min` dropped) |
| Pack size | `[pack] sights`, `food` in `planner/config.toml` | Override them for the generator the way `compact=True` overrides them for the local backend (`pack.build`). The generator gets 20 sights and 8 food places |
| Scheduler | `Scheduler.schedule(req, stops, pack_ids=, check_plan=, pool=)` | The real timeline for `[(place_id, minutes), ...]`, with `errors` and `visits`. **The only judge of validity** |
| Plan rules | `validate.MAX_STOPS`, `schedule.required_meals(req, meals_cfg)`, `places.shortlist.wall_window(d, window)` | Stop limits per pace, required meals, meal windows as times of day |
| Meal and stay rules | `fallback.py`: `MARGIN_S`, `LEAD_S`, `_minutes` | Import them; do not copy them |
| Finishing a plan | `Planner._finish(...)` in `core.py` | Safe return, plan B, free time, warnings, `DayPlan` |
| Reasons per stop | `core._fallback_why(item)` | The shortlist's first two reasons |

## 3. The generator (`generate.py`)

### 3.1 Estimating a draft without the engine
A draft is an ordered list of `(place_id, minutes)`. `estimate(draft, pack, req, cfg)` simulates it with the pack only:
- **The first leg** arrives at the candidate's `earliest_arrival`. **Each later leg** takes `hints[a][b]` minutes. A missing pair makes the draft infeasible.
- **Entry:** the visit starts at the arrival or at the next slot's `from`, whichever is later. That must be no later than the slot's `enter_by`, or must be a listed fixed entry time. The wait must be at most `[schedule] max_wait_min`.
- **The end** is start plus minutes, and must be no later than the candidate's `leave_by` (the latest departure that still gets home). A food stop must start inside the window of the meal it serves.
  - **Food stops are judged as the scheduler judges them (2026-12-10):** the visit starts at the arrival, inside a meal window, and must end before the place *closes* (its own opening hours). The shortlist slot, which ends with the meal window, is not the limit: it rejected a 14:25 lunch after a long beach visit that the scheduler accepts.
- **Pace:** at most `MAX_STOPS[req.pace]` stops, and at least 2.
- **Slack:** require `slack_min` (default 5) before `enter_by` and `leave_by`.
  - Hints are measured at one reference time, and Aveiro's buses are infrequent, so the estimate can be wrong in either direction.
  - Tune `slack_min` against the verification pass rate (§6) and record the value you choose.
- **Returns:** feasible or not, the estimated end time, the total waiting and travel minutes, and which required meals are served.

### 3.2 Randomised greedy drafts
Build each draft like `fallback._build`, but with sampling instead of "first feasible":
- **Each step:**
  - list the feasible next candidates, using `estimate` on the draft with the candidate added;
  - when a meal is due (fallback's `LEAD_S` rule), only food places serving it count;
  - keep room for owed meals, as the fallback does (`MARGIN_S`, and `cap − missing`).
- **Pick** a candidate with probability proportional to `exp((u − travel_weight × travel_min) / T)`. Here `u = utility / max utility in the pack`, and `utility = score × theme_weight × novelty` (§3.3, §3.6).
- **Stays** use `_minutes(c, pace, stretch=False)`.
- **Stop** at the pace cap or when nothing is feasible. Drop a draft that misses a required meal.
- **Draft value** = the sum of the visits' `utility`, minus `wait_weight × wait_min`, minus `travel_weight × travel_min`.
- **Deduplicate** by the ordered tuple of ids.
- **Use `random.Random(seed)` only,** so the same seed gives the same drafts.

### 3.3 Themes
- **Define themes in config,** each a label plus tag and category sets. Starting point, from `places/config/vocabulary.toml`; adjust and record:

  | Key | Label | Tags | Categories |
  |---|---|---|---|
  | `heritage` | History and heritage | history, religious, azulejos, art-nouveau, architecture | museum, church, monument, architecture |
  | `ria` | The ria and the salt pans | maritime, salt, ria, boat, birdwatching | |
  | `outdoors` | Beaches and nature | beach, nature, garden, walk, viewpoint | beach, nature, park, viewpoint |
  | `art` | Art and local life | art, street-art, porcelain, local-life, science | neighbourhood, market |

- **`theme_weight`** = `theme_boost` (default 2.0) for a sight matching the theme, otherwise 1. Food is never boosted.
- **Per request:** keep the themes with at least 2 matching sights in the pack, ranked by the sum of their matching sights' scores. Take the top 2, plus **no theme** (pure best).
- **Draws:** `draws` (default 48), split evenly across the chosen themes.

### 3.4 Verify with the real scheduler
- **Order:** sort each theme's drafts by value. Take the best unverified draft of each theme in turn (round robin), so every theme gets a chance.
- **Check:** run each through `Scheduler.schedule(req, stops, pack_ids=..., pool=pack)`. A draft with no errors becomes a plan.
- **Budget:** at most `verify_max` (default 10) schedule calls in total.
- **Debug:** keep failed drafts and their error codes (`debug=True`), for tuning `slack_min`.
- **Don't repair** failed drafts, and never change a scheduler rule to make a draft pass.

### 3.5 Pick up to three
- **Maximal marginal relevance:** first the verified plan of highest value, then each next by `value − mmr_lambda × max Jaccard similarity` with those already picked. Jaccard is over **sight** ids only.
- **Two picked plans must differ in at least `min_diff_sights` (default 2) sights.**
- **Return fewer than 3** rather than near-duplicates.
- **If nothing verifies,** fall back to `fallback.build`, as a single plan with `source = "fallback"`.

### 3.6 Different ones
- `exclude`: place ids already shown. Their `novelty` is `novelty_shown` (default 0.3).
- This is not a hard exclusion: the Aveiro region has few places, and hard exclusion would run out quickly.
- A new `seed` changes the draws.

### 3.7 Words
- **Title (changed 2026-12-10):** the two highest-utility sights joined by " · ". The theme label goes in front ("The ria and the salt pans: Ecomuseu Marinha da Troncalhada · Moliceiro boat tour") only when *every* sight in the plan matches the theme; a draw's theme is a bias, not a guarantee. Plans of one answer get different titles (the next pair of sights). No sights: `_fallback_title(req)`'s form.
- **Each visit's `reason` (changed 2026-12-10):** `_fallback_why` writes for the traveller: "Matches your interests: …", else the first sentence of the description (meal places always get it), plus "Partly outdoors: check the weather". The shortlist's other reasons (the usable window "open 09:29-17:07", ride counts, "daylight only") are planner inputs and are not shown. No "fits: <theme label>".
- **Start and end of the day (2026-12-10):** no wait at the start point, no walk of 50 m or less between the start point and its own station, and stop names that are a start point without accents take its spelling.
- **No narrative.** It runs only for `source = "llm"` and stays that way.

### 3.8 Config
Add `[generator]` to `planner/config.toml`:
- `sights = 20`, `food = 8`, `draws = 48`, `temperature = 1.0`, `travel_weight`, `wait_weight`;
- `theme_boost = 2.0`, `novelty_shown = 0.3`, `verify_max = 10`, `slack_min = 5`, `mmr_lambda = 0.5`, `min_diff_sights = 2`;
- one `[generator.themes.<key>]` per theme.

Choose `travel_weight` and `wait_weight` and record them.

## 4. Planner API

- **`Planner.plans(req, n=3, seed=0, exclude=(), debug=False) -> list[DayPlan]`:**
  - one pack, the generator, then `_finish` per picked plan;
  - `source = "generated"`, a new value in `DayPlan.source`;
  - `model = None`, `attempts = 0`;
  - no model call, ever.
- **`Planner.plan(req, use_llm=False)`** returns `plans(req, n=1)[0]`: the best plan, which is the no-theme draw. Falls back to `fallback.build` as in §3.5.
- **`use_llm=True` is unchanged:** Claude, retries, then `fallback.build`.
- `eval.outcome` and the test page's badge must handle `"generated"` ("code plan").

## 5. Interfaces

| Interface | Shape |
|---|---|
| CLI | `python -m planner plans --from ... --date ... --after ... --back-by ... [--n 3] [--seed 0] [--exclude id,id] [--json] [--debug]`. Text output: each plan rendered with `render()`, separated by a rule. Exit 0 if at least one plan, 2 otherwise |
| HTTP | `POST /plans?n=3&seed=0&exclude=id,id[&map=true][&debug=true]`, with a `PlanRequest` body; returns `{"plans": [DayPlan, ...]}`. 422 on bad input, as `/plan` |
| Test page | Up to 3 plan tabs above the timeline and map, each with its title. A "Different ones" button resends with `seed + 1` and `exclude` = every sight shown so far. The model switch stays; when it is on, the page calls `/plan` as today |

`planner plan` and `POST /plan` keep their flags and responses.

## 6. Evaluation (code-only, free)

Add `python -m planner eval --generator [--set ...]`. It must **never** construct an LLM client. Run it on `eval/requests.jsonl` (50) and `eval/holdout.jsonl` (20).

**Write `eval/generator-report.md`:**
- **Per request:** plans returned (0–3), drafts drawn, drafts verified, verification pass rate, latency.
- **Totals:**
  - requests with 3, 2, 1 or 0 plans;
  - validity, which must be 100 % (assert it);
  - latency p50 and p95;
  - mean pairwise Jaccard between returned plans;
  - visits per plan, wait minutes, travel minutes;
  - required meals placed.
- **Comparison:** the same figures for `fallback.build` alone, and for Sonnet's plans in `eval/runs/claude-sonnet-5-5-medium-2026-10-28-promptfix-current.jsonl`. Each log row has the full `plan` JSON; don't rerun Sonnet.

**Blind sample for Pedro:**
- Pick 10 requests with a fixed seed, where both the generator and Sonnet have a plan.
- **`eval/generator-vs-sonnet-sample.md`:** for each request, "Plan A" and "Plan B" rendered with `render()`, in a random order per request. Strip the source line, model name and anything else that gives the source away. Use the rubric of `eval/sample-for-review.md`.
- **`eval/generator-vs-sonnet-key.json`:** which was which.

**The decision is Pedro's.** If the generator clearly loses, the next step is a brief for OR-Tools or the optional LLM (`NLDayTrip.md` §8.3, §9), not more tuning in this work.

## 7. Tests (`planner/tests/test_pl_generate.py`, offline)

Use the existing fixtures (`make`, `request`, `GOLDEN` in `conftest.py`). Cover:
- **`estimate`:** a closed slot, a missed `enter_by`, a wait over the limit, a stop that ends after `leave_by`, a food stop outside its meal window, and a missing hint pair.
- **Determinism:** the same seed gives identical plans (compare `to_json()` without `usage`); another seed gives at least one different draft.
- **Validity:** every returned plan passes `Scheduler.schedule` with no errors, has the required meals, and respects `MAX_STOPS`.
- **Variety:** returned plans differ pairwise by at least `min_diff_sights` sights.
- **Fewer, not duplicates:** with a short window (for example 10:00–13:30), fewer than 3 plans come back, and none are duplicates.
- **`exclude`:** lowers how often excluded places appear across seeds.
- **Fallback:** when no draft verifies (force it, for example `verify_max = 0`), the single plan is `source = "fallback"`.
- **No model call:** `p._client.calls == []` after `plans()` and after `plan()`.
- **Interfaces:** CLI `plans` and `POST /plans` happy paths, and a 422.

**Existing tests:**
- All 190 planner tests must still pass.
- Tests that relied on `plan(use_llm=False)` giving the fallback (`test_fallback_golden` and others) change source. Keep everything they checked about the fallback by testing `fallback.build` directly, or with the forced fallback above.
- Don't weaken an assertion to make it pass. If one no longer makes sense, say so in the Decisions entry.

Run the suites separately: `/usr/bin/python3 -m pytest planner/tests`, and the engine, places, converter and mapdata suites as in `RESTART.md` §5.

## 8. Order of work and acceptance

1. **`estimate`** and its tests.
2. **Randomised drafts and themes;** check determinism.
3. **Verification, picking, `Planner.plans`,** the new `plan()` default, and `source = "generated"`.
4. **CLI, HTTP and test page.**
5. **Evaluation:** report and blind sample.
6. **Docs:**
   - `planner/README.md`: Run, Layout and Decisions;
   - `Planner.md`: a new §7.1 "Generator" pointing here, and §9;
   - `NLDayTrip.md` §8: one line saying it is built for Aveiro, with a link to the report.

**Done when:**
- All tests pass.
- Every eval request where `fallback.build` finds a plan (49 of 50 today) gets at least one plan.
- Validity is 100 %.
- p95 latency for `plans()` is under 3 s on this laptop.
- The report and the blind sample are written.

Report the 3-plan count as it comes out: it has no target.

## 9. Things not to do

- **No LLM calls of any kind:** no API, no `claude-code`, no local model server. Nothing in this work needs one.
- **Don't change rules to make plans pass:** not the scheduler or validator rules, not `fallback.py`'s behaviour, not the engine, not the places data.
- **Don't add dependencies:** standard library only (OR-Tools is out, §1).
- **Run one heavy job at a time.** The laptop has 7.5 GiB and no swap.
- **Don't commit.** Pedro reviews the diff.
