# NLPort.md: moving the planner to the Netherlands

The roadmap for running the whole YourDayTrip structure in the Netherlands. `NLDayTrip.md` is the product spec; this file splits the work into build briefs, each handed to a coding agent in turn.

Written 2026-10-29.

## 0. Decisions (Pedro, 2026-10-29)

- **Both regions stay.** The region becomes a config choice, `aveiro` or `nl`.
  - Aveiro keeps the Python engine, its feeds, its 117 places, its tests, golden plans and evals. **Nothing that works today may break.**
  - The Netherlands gets MOTIS as its engine, Dutch places and Dutch settings.
- **No LLM by default** in either region (`PlanGenerator.md`). The LLM path stays available and optional.
- **The blind Aveiro sample** (`planner/eval/generator-vs-sonnet-sample.md`) **is not being rated.** The generator-against-model question is asked again on Dutch plans (NL3).
- **The work is done as briefs for an agent,** one at a time. Pedro reviews and commits between briefs.
- **The goal is a public consumer app for the Netherlands,**. Aveiro stays as the reference region, not a product.

## 1. What is tied to Portugal today (checked 2026-10-29)

| Item | Where | Needed for the Netherlands |
|---|---|---|
| Time zone `Europe/Lisbon` | `engine/reach/calendar.py:7`, `places/places/sun.py:8`, `planner/planner/timeutil.py` | `Europe/Amsterdam`, set per region |
| National holidays | `places/places/holidays.py` (copied from the converter); municipal ones in `places/config/holidays.toml` | Dutch national holidays |
| Origins | `planner/planner/models.py` `ORIGINS` (three Portuguese stations) | Amsterdam stations, set per region |
| Area, meal windows, vocabulary, cluster radius | `places/config/places.toml`, `vocabulary.toml` | A Dutch config set |
| Places records | `places/data/places/` | New records (NL2) |
| Engine | `reach.load("engine/config")`: pure Python, reads every feed fully into memory | A MOTIS adapter (NL1). **The Dutch feed cannot be read the same way:** `stop_times` alone is 932 MB unpacked |
| Walk overrides and barriers | `engine/config/walk_barriers.geojson`, `data/paths/walk_overrides.csv` | Not needed: MOTIS walks real streets |
| Map paths | `mapdata/`, `data/paths/paths.json.gz`, built from Aveiro OSM | MOTIS leg geometry instead (NL1) |
| Disclaimers and data credit | `planner/planner/models.py` `DISCLAIMERS` | Plus the OVapi credit (`NetherlandsCheck.md` §3) |
| Eval request sets | `planner/eval/requests.jsonl`, `holdout.jsonl` | A Dutch set (NL3) |
| Generator themes | `[generator.themes]` in `planner/config.toml` | Dutch themes (NL3) |

## 2. The briefs, in order

| Brief | What | Depends on | State |
|---|---|---|---|
| **NL1** `NL1-RegionsAndMotis.md` | Region config; MOTIS adapter with the engine's interface; Dutch time zone, holidays and origins; the map from MOTIS geometry; feed refresh; Dutch golden journeys | — | **Done 2026-10-29.** Gate 1 NL passed (8 rides checked against ns.nl); committed on branch `nl-port` |
| **NL2** `NL2-DutchPlaces.md` | Places for Leiden, Utrecht and Amersfoort; Dutch vocabulary, meal windows and area; `museumkaart` and diet fields | Only the record format, so it **can run alongside NL1**. It is wired in and validated against MOTIS when NL1 is done | **Data in 2026-10-29:** 106 records, 103 confirmed (28 auto, 34 venue hours, 41 provisional), 3 drafts without hours; committed. Step 5 (MOTIS reachability, `cluster_minutes`) waits on NL1 |
| **NL3** | The generator on Dutch data: Dutch themes; the **long-day meal fix**; a Dutch eval set; report; a blind sample | NL1 and NL2 | To write after NL1 and NL2 report |
| **NL4** | The destination step: city catalogue, ranking by hours on the ground, times first, the profile, the test page flow (`NLDayTrip.md` §1, §4, §5, §10) | NL3 | To write after NL3 |
| **NL5** | Production: a consumer front end (mobile web first), hosting MOTIS and the planner on a server, nightly feed refresh, map tiles, credits and licences (`NLDayTrip.md` §11, `Issues.md` #1), privacy page, error and uptime monitoring | NL4 | To write after NL4 |

**NL3 details known now:**
- **The long-day meal fix:** in the Aveiro eval, 3 of the 5 plannable lunch-and-dinner requests (r03, r34, r38) still end on the fallback plan, and r13 gets only one plan. In the Netherlands a full day with dinner is the normal case, so this must be fixed there.
- **The eval set:** about 30 requests from Amsterdam to the three cities. It should include weekdays, weekends, a holiday, short and full days, and rain.

**NL5 details known now:**
- **The server needs the RAM the laptop lacks:** the MOTIS import peaks at about 5.3 GB, so a box with 8 GB or more, or import elsewhere and ship the data directory.
- **The edge must show on every plan card:** checked connections, the last safe train home, plan B (`NLDayTrip.md` §14).
- **Dutch first, English second,** or the reverse: decide in NL5.
- **Place hours before launch: a trust mechanic.** Manual review doesn't scale (Pedro, 2026-10-29), so 41 Dutch records are confirmed as `provisional` (hours not checked on the venue's site); 28 are `auto` and 34 `venue hours`. Before going public, a trust mechanic must handle them: for example, the planner preferring high-trust places, plans showing "check hours" on provisional ones, users reporting wrong hours, and automatic rechecks when the venue's site or OSM changes. To design.

## 3. Rules for every brief

- **Aveiro is the reference.** The default region stays `aveiro`, and every existing suite must pass unchanged: planner 209, engine 54, places 56, converter 86, mapdata 35. Run them separately, as in `RESTART.md` §5.
- **Tests stay offline.** MOTIS answers are recorded as JSON fixtures; live MOTIS tests are marked and skipped when no server is running.
- **No LLM calls** unless a brief explicitly says so.
- **The laptop:** 7.5 GiB, no swap, one heavy job at a time. The MOTIS import peaks at about 5.3 GB.
- **Venue-site check for every Dutch place (obligatory, Pedro 2026-10-29).** A record is confirmed only with hours from the venue's own site, a municipality site, or typed by Pedro. `places validate` refuses anything else (`[sources]` in `places/config-nl/places.toml`). Applies to every city added later too. When the venue's own hours and OSM's `opening_hours` give the same times for the next year, `places review` confirms the record without a review row (`places --region nl osm-hours` first). Exception, Pedro 2026-10-29: records confirmed as `provisional` until the trust mechanic exists (NL5).
- **Record every open choice,** dated, under "Decisions" in the README of the package changed.
- **Don't commit.**
