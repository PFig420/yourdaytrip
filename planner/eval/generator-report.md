# Generator report

Written 2026-10-29 by `python -m planner eval --generator`. Code only: no model call, no cost.

## requests (50 requests)

- Requests with 3 / 2 / 1 / 0 plans: **43 / 2 / 4 / 1** (a request with 1 plan is either a single generated plan or the fallback plan; 3 of the 50 got the fallback plan because no draft verified)
- Requests where `fallback.build` finds a plan: 49; of those, with no plan from the generator: 0 
- Validity: 100 % (every returned plan re-checked with `Scheduler.schedule`, no errors; asserted)
- Latency of `plans()`: p50 0.39 s, p95 0.52 s, max 0.63 s
- Drafts verified: 465, passed: 345 (74%)

| request | plans | drafts drawn | verified | pass rate | latency s |
|---|---|---|---|---|---|
| r01 | 3 | 47 | 10 | 100% | 0.32 |
| r02 | 3 | 48 | 10 | 70% | 0.38 |
| r03 | 1 (fallback) | 0 | 0 | n/a | 0.56 |
| r04 | 3 | 48 | 10 | 60% | 0.33 |
| r05 | 3 | 40 | 10 | 100% | 0.38 |
| r06 | 3 | 44 | 10 | 70% | 0.49 |
| r07 | 3 | 36 | 10 | 80% | 0.33 |
| r08 | 3 | 40 | 10 | 50% | 0.42 |
| r09 | 3 | 37 | 10 | 100% | 0.36 |
| r10 | 3 | 42 | 10 | 50% | 0.46 |
| r11 | 3 | 40 | 10 | 100% | 0.40 |
| r12 | 3 | 45 | 10 | 90% | 0.41 |
| r13 | 1 | 32 | 10 | 20% | 0.48 |
| r14 | 3 | 48 | 10 | 60% | 0.39 |
| r15 | 3 | 43 | 10 | 100% | 0.48 |
| r16 | 3 | 42 | 10 | 60% | 0.39 |
| r17 | 3 | 47 | 10 | 90% | 0.40 |
| r18 | 3 | 47 | 10 | 50% | 0.36 |
| r19 | 3 | 46 | 10 | 90% | 0.43 |
| r20 | 3 | 44 | 10 | 60% | 0.50 |
| r21 | 3 | 38 | 10 | 80% | 0.37 |
| r22 | 3 | 36 | 10 | 80% | 0.40 |
| r23 | 3 | 48 | 10 | 60% | 0.29 |
| r24 | 3 | 48 | 10 | 40% | 0.43 |
| r25 | 2 | 44 | 10 | 90% | 0.17 |
| r26 | 3 | 5 | 5 | 60% | 0.36 |
| r27 | 3 | 45 | 10 | 90% | 0.37 |
| r28 | 3 | 37 | 10 | 70% | 0.36 |
| r29 | 3 | 42 | 10 | 100% | 0.32 |
| r30 | 3 | 44 | 10 | 100% | 0.38 |
| r31 | 3 | 47 | 10 | 100% | 0.39 |
| r32 | 3 | 46 | 10 | 80% | 0.36 |
| r33 | 2 | 27 | 10 | 100% | 0.21 |
| r34 | 1 (fallback) | 0 | 0 | n/a | 0.49 |
| r35 | 0 | 0 | 0 | n/a | 0.52 |
| r36 | 3 | 39 | 10 | 70% | 0.40 |
| r37 | 3 | 32 | 10 | 100% | 0.38 |
| r38 | 1 (fallback) | 37 | 10 | 0% | 0.63 |
| r39 | 3 | 37 | 10 | 100% | 0.41 |
| r40 | 3 | 48 | 10 | 60% | 0.47 |
| r41 | 3 | 45 | 10 | 80% | 0.41 |
| r42 | 3 | 46 | 10 | 70% | 0.47 |
| r43 | 3 | 43 | 10 | 70% | 0.37 |
| r44 | 3 | 48 | 10 | 50% | 0.37 |
| r45 | 3 | 40 | 10 | 80% | 0.43 |
| r46 | 3 | 47 | 10 | 100% | 0.35 |
| r47 | 3 | 46 | 10 | 80% | 0.42 |
| r48 | 3 | 47 | 10 | 30% | 0.45 |
| r49 | 3 | 41 | 10 | 80% | 0.35 |
| r50 | 3 | 48 | 10 | 60% | 0.51 |

## holdout (20 requests)

- Requests with 3 / 2 / 1 / 0 plans: **17 / 0 / 1 / 2** (a request with 1 plan is either a single generated plan or the fallback plan; 1 of the 20 got the fallback plan because no draft verified)
- Requests where `fallback.build` finds a plan: 17; of those, with no plan from the generator: 0 
- Validity: 100 % (every returned plan re-checked with `Scheduler.schedule`, no errors; asserted)
- Latency of `plans()`: p50 0.47 s, p95 0.75 s, max 0.75 s
- Drafts verified: 182, passed: 139 (76%)

| request | plans | drafts drawn | verified | pass rate | latency s |
|---|---|---|---|---|---|
| h01 | 3 | 47 | 10 | 90% | 0.43 |
| h02 | 3 | 26 | 10 | 80% | 0.45 |
| h03 | 3 | 43 | 10 | 40% | 0.46 |
| h04 | 0 | 6 | 5 | 0% | 0.75 |
| h05 | 3 | 40 | 10 | 100% | 0.54 |
| h06 | 3 | 33 | 10 | 50% | 0.54 |
| h07 | 3 | 35 | 10 | 100% | 0.43 |
| h08 | 1 (fallback) | 1 | 1 | 0% | 0.74 |
| h09 | 3 | 48 | 10 | 100% | 0.49 |
| h10 | 3 | 44 | 10 | 100% | 0.56 |
| h11 | 3 | 48 | 10 | 70% | 0.40 |
| h12 | 3 | 42 | 10 | 60% | 0.48 |
| h13 | 3 | 41 | 10 | 100% | 0.50 |
| h14 | 0 | 9 | 6 | 0% | 0.75 |
| h15 | 3 | 48 | 10 | 100% | 0.36 |
| h16 | 3 | 14 | 10 | 50% | 0.54 |
| h17 | 3 | 47 | 10 | 100% | 0.39 |
| h18 | 3 | 35 | 10 | 90% | 0.47 |
| h19 | 3 | 43 | 10 | 100% | 0.42 |
| h20 | 3 | 45 | 10 | 60% | 0.45 |

## Comparison on the 50 requests of `requests.jsonl`

Same figures read from each finished plan. Sonnet: the logged plans of `claude-sonnet-5-5-medium-2026-10-28-promptfix-current.jsonl` (`source = llm` only; not re-run). Generator: all plans returned, including the single fallback plan when no draft verified. Fallback: `fallback.build` alone with the [pack] sizes it had before.

| source | requests with a plan | plans | visits / plan | wait min | travel min | required meals placed | mean Jaccard |
|---|---|---|---|---|---|---|---|
| generator (3 plans) | 49 / 50 | 137 | 5.0 | 43 | 189 | 100% of 137 | 0.17 |
| generator, plan 1 only | 49 / 50 | 49 | 4.9 | 43 | 191 | 100% of 49 | n/a |
| fallback.build | 49 / 50 | 49 | 4.2 | 61 | 218 | 100% of 49 | n/a |
| Sonnet 5.5 medium | 47 / 50 | 47 | 4.6 | 37 | 151 | 100% of 47 | n/a |

Requests where both the generator and Sonnet have a plan: 47.

The decision between the generator, OR-Tools and an optional LLM is Pedro's (`NLDayTrip.md` 8.3, 9). Read `generator-vs-sonnet-sample.md` before deciding.
