# NLDayTrip.md: a personal day-trip planner for the Netherlands

The brief for taking YourDayTrip to the Netherlands as a consumer app: the user picks a destination city from suggestions fitted to their profile, and gets complete, checked day plans for it. Read it fully first. Then read `Planner.md` (the planner this builds on), `spike/motis/REPORT.md` (the engine it runs on) and `NetherlandsCheck.md` (data, competition, buyers). `RESTART.md` has the parked state of YourDayTrip.

Written 2026-10-29.

## 0. Summary

- **The flow:** the user opens the app, gives the date and the leave and return times, gets 3 suggested cities, picks one, and gets 3 different checked plans for the day.
- **About two thirds is built:** the scheduler and validator, last safe return, plan B, free time and the map (`planner/`), the places layer format (`places/`), and an engine that handles the whole country (MOTIS, proven in the spike).
- **New:** the user profile, a city catalogue with destination ranking, places data for each city, and a plan generator that makes **varied plans without an LLM** (§8).
- **Before any code:** the demand test in §3. The technology was never the open question; whether people use the plans is.

## 1. The flow

**Times come before cities.** A city can only be suggested if it fits the user's day: Maastricht is a poor suggestion for someone who must be back in Amsterdam by 16:00. With the times known, cities are ranked by real hours on the ground.

| Step | The user | The app |
|---|---|---|
| 1 | Opens the app in Amsterdam | Takes the location (or a chosen station) and the profile (§4) |
| 2 | Confirms or changes the date, the leave time and the return time | Defaults: today, the first departure 30 min from now, back by 20:00 |
| 3 | Sees 3 suggested cities, each with a line on why it fits and how long they would have there | Ranks the catalogue by fit with the profile and hours on the ground (§5) |
| 4 | Picks one, for example Leiden | |
| 5 | Sees 3 plans for the day, for example "museums and the old town", "canals and food", "Leiden plus the beach at Katwijk" | Generates, checks and picks 3 varied plans (§8) |
| 6 | Picks a plan, or asks for different ones | Shows the timeline and map; "different ones" draws a new set without the places already shown |

Changing the times in step 3 or 5 reruns the ranking or the plans.

## 2. What is reused and what is new

| Part | State | Where |
|---|---|---|
| Scheduler and validator: every walk and ride from the engine, the plan rules, error codes | **Reused unchanged** | `planner/planner/schedule.py`, `validate.py` (`Planner.md` §6) |
| Last safe return (`safe_return`), plan B, free time with nearby ideas | **Reused** | `schedule.py:470`, `:523`; `freetime.py` |
| Deterministic plan builder | **Reused as the starting point** for the generator (§8); already the planner's default since 2026-10-29 | `planner/planner/fallback.py` (`Planner.md` §7) |
| Candidate pack and travel-hint matrix | **Reused**, with a bigger pack | `planner/planner/pack.py` (`Planner.md` §4) |
| Places record format, shortlist, opening hours, `stale_days` | **Reused**; new records | `places/` (`PlacesLayer.md`) |
| Map along streets and rails | Reused; the path cache needs a Dutch build | `planner/planner/mapview.py`, `mapdata/` |
| Engine | **Replaced by MOTIS** through an adapter with the same methods (§6) | `spike/motis/` |
| Profile | **New** (§4) | |
| City catalogue and destination ranking | **New** (§5) | |
| Varied-plan generator | **New** (§8) | |
| Test page | Extended with the new steps | `planner/planner/web.py` |

## 3. Step 0: demand test, before any code

As in `RESTART.md` §6, step 3, but in Amsterdam:

1. **Find 20–30 real car-free visitors:** hostel guests, exchange students, expats new to the city. A hostel could help with finding them.
2. **Run the flow by hand:** ask their interests and times, offer 3 cities, and send 2–3 plans for the city they pick. Build the plans with the MOTIS server from the spike and the places for the 3 cities (§7, at least drafts).
3. **Ask the next day** whether they went and which plan they used.

**Stop rule:** if fewer than 30 % act on a plan, stop. This test has no date set.

What it also tells you, for free:
- which cities people pick from the suggestions (and so which to build places for first);
- whether 3 plans are useful, or whether people want one good plan.

## 4. The profile

Kept on the device in the first version: no accounts, no server-side personal data.

| Field | Values | Used for |
|---|---|---|
| Interests | Weights over the places tags: history, art, museums, architecture, maritime, nature, beach, food, markets, shopping, family | City fit (§5), place utility (§8) |
| Pace | relaxed / normal / packed | Visit lengths (`visit_typical` / `visit_min`), number of stops, as today |
| Budget | free-only / some paid / any | Filters on the places `price` field |
| Diet | none / vegetarian / vegan / halal and so on | Filters food places (needs a tag on food records) |
| **Museumkaart** | yes / no | Museums covered by the card count as free. This matters in the Netherlands |
| Walking | short / normal / long | `max_walk_m` |
| Seen | Places and cities already visited or shown | Excluded or down-weighted |

**Onboarding:** 4–5 taps (interest chips, pace, budget, Museumkaart). **Learning:** when the user picks a city or a plan, the weights of its tags go up a little; when they ask for different plans, the shown plans' tags go down a little. No model training.

## 5. City catalogue and destination ranking

**The catalogue** (`planner/data/cities.toml`): one record per city.
- `id`, `name`, `anchors` (the main station plus a centre point), `tags` with strengths (Leiden: museums 3, history 3, canals 2, university 2).
- `plannable`: true only when the city has enough confirmed places (§7).
- A one-line description for the suggestion card.
- About 30 lines per city. Start with every city within about 90 minutes of Amsterdam Centraal, but **only `plannable` cities are suggested.**

**Hours on the ground:** two MOTIS calls for the whole catalogue, the same `one-to-many-intermodal` pair that the spike used for `windows`:
- outward from the origin after the leave time gives `arrive` at each city's anchor;
- return to the origin by the return time gives the latest `leave` from each anchor;
- `hours = leave − arrive`. Cities under a minimum (default 3 h) are dropped.

**Ranking:**
- `fit` = the sum, over the city's tags, of profile weight × tag strength, normalised.
- `score = fit × g(hours) − travel_penalty`. `g` rises to 1 at about 6 hours on the ground; the penalty grows with the share of the day spent on trains and with transfers.
- **Pick 3 that differ:** take the top city, then each next one by score minus its tag overlap with those already picked (maximal marginal relevance). So the user doesn't get three museum towns.
- **The card text is a template:** "4 h 40 min in Leiden · 35 min by train · museums, canals, old town".

**Target:** under 1 s for step 3.

## 6. Engine: the MOTIS adapter

The spike's verdict: build an adapter (about 4–6 days) instead of scaling the Python engine.
- `engine/reach/motis.py` exposes the methods the planner and places layer use: `windows`, `earliest`, `latest`, `walk_seconds`, plus `coverage` and `health` from our own GTFS reader (`EngineSpike.md` §1).
- `windows` = 2 calls of `one-to-many-intermodal` (spike §2). Plans and plan B use `/api/v6/plan`.
- **Known differences to handle,** from the spike:
  - MOTIS adds a one-minute street leg at each end, so ask 1–2 minutes earlier when the point is at a stop.
  - It allows tighter changes than our 120 s `transfer_buffer_s`. Keep our buffer as a check in the scheduler, so a plan never relies on a change our rules call too tight.
- **The feed:** OVapi's `gtfs-nl.zip` is updated daily and covers about six weeks ahead (the spike's copy ran 2026-10-28 to 2026-12-12). Refresh it nightly and re-import. The import took 40–74 s with a 5.3 GB peak, so on this laptop it must run with nothing else heavy running.
- Walks and local buses, trams and metros come from MOTIS. OV-fiets bikes are out of scope (§12).

## 7. Places for the first three cities

Leiden, Utrecht and Amersfoort, in the same TOML format as `places/data/places/` (`kind`, `category`, `tags`, `hours`, `visit_min`, `visit_typical`, `price`, `description`, `priority`, provenance).

| Per city | Target |
|---|---|
| Sights and activities | 20–40, with hours |
| Food and drink | 15–25, with hours, a meals field and diet tags |
| New fields | `museumkaart = true/false`; diet tags on food |

**Sources, in order:**
- OpenStreetMap for positions and `opening_hours`;
- the city's tourism site and each museum's own site for hours, closing days and prices, as the Aveiro layer did;
- Foursquare Open Source Places as a cross-check, after checking its licence and freshness.

The Google Places API has the best coverage, but its terms restrict storing results, so it doesn't fit a stored catalogue.

**`plannable`** = at least 15 confirmed sights and 8 confirmed food places. The Aveiro layer took several days for 117 records, so expect 2–3 days per city.

## 8. Plan generation without an LLM

*Built for Aveiro on 2026-10-29 (`PlanGenerator.md`, `planner/planner/generate.py`); results in `planner/eval/generator-report.md`. The Netherlands version is not built.*

**Yes, varied plans can be made in code alone.** Choosing a day's places within opening hours and travel times is a known problem: the *orienteering problem with time windows*. Pick the stops that give the most value within the time available, with each place only open at certain times. The LLM in YourDayTrip only chooses and orders places and suggests stay lengths (`Planner.md` §1). All three can be done in code. `fallback.py` already builds a single valid plan this way; the generator turns it into many different plans and keeps the best three.

### 8.1 Utility of a place
`utility = score × profile_weight(tags) × theme_weight × novelty`
- `score` comes from the shortlist, as today.
- `profile_weight` comes from the interests (§4).
- `theme_weight` is a boost for the plan's theme (8.3).
- `novelty` is below 1 for places the user has seen or been shown in this session.

### 8.2 Search
1. **Pack:** as `Planner.md` §4, but larger: the top 20 sights and 8 food places, with the hint matrix (one `windows` call per candidate).
2. **Draw about 50 candidate plans** by randomised greedy building. At each step:
   - take the feasible next places (open, and reachable before closing according to the hint matrix);
   - pick one with probability in proportion to `exp(utility − travel_cost) / T`, with a temperature `T` that controls how much plans vary;
   - insert meals as `fallback.py` does;
   - stop at the pace limit or when the return would no longer fit.
3. **The search uses the hint matrix only, not the engine,** so 50 drafts take milliseconds. Each schedule call against MOTIS costs 30–60 ms per leg, too slow to use inside the search.
4. **Check the best 10 with the real scheduler and validator,** as every LLM draft is today. Only plans that pass are kept. **Every plan shown is valid by construction.**

### 8.3 Variety
- **Themes:** one set of draws per theme taken from the profile's top interests and the city's top tags ("museums and old town", "canals and food", "outdoors"), plus one with no theme.
- **Pick 3** by maximal marginal relevance: the best plan, then each next plan by utility minus its overlap with those already picked (Jaccard over place ids). Two shown plans must differ in at least 2 sights.
- **"Different ones":** a new random seed, with the places already shown down-weighted through `novelty`. Plans don't run out.
- **If the greedy plans are poor,** solve each theme as an orienteering problem with time windows in OR-Tools: places are optional stops, each dropped place costs its utility, and the time windows are the slots. Try this only if the evaluation (8.5) says so.

### 8.4 Words without a model
- **Plan title:** from the theme ("Museums and the old town").
- **Each stop:** the place's `description` from its record, plus a "why" line from the matched tags ("you like maritime history").
- **Day summary:** a template ("4 h 40 min in Leiden, 3 museums, lunch at X, last safe train 19:12").

The descriptions are written once per place, as in the Aveiro layer (`drafted_by = "agent"`, then reviewed). An LLM may help there, offline, but never at plan time.

### 8.5 What is lost without the LLM, and the check
| Lost | Replacement |
|---|---|
| Free-text requests ("something with windmills and a good lunch") | Interest chips and a theme picker. A keyword-to-tag map covers common words |
| Flowing narrative | Templates plus per-place descriptions |
| Judgement the score doesn't capture ("the windmill is quieter in the morning") | Place notes and fields such as `best_time`, if they turn out to matter |

**Gained:** no per-plan cost, every plan valid, under 3 s, the same answer for the same seed (testable), and no LLM dependency.

**Evaluation:** run the existing 50-request harness (`planner eval`) with the generator, against Sonnet 5.5's plans on the same requests:
- validity must be 100 %;
- measure the overlap between the 3 plans;
- Pedro rates 10 pairs side by side, without knowing which is which.

If the generator's plans clearly lose, add the LLM back as an optional source (§9).

## 9. The LLM, optional

The architecture already treats a plan's source as a detail: the LLM drafts, code checks. Keep that:
- **Not in version 1.**
- **Later candidates:** turning free text into profile weights and a theme (cheap: one short call), or polishing the day summary.
- Either way, the plan itself comes from the generator and the scheduler.

## 10. Interfaces

| Interface | Request | Returns |
|---|---|---|
| `GET /destinations` | `from`, `date`, `leave_after`, `back_by`, profile | 3 cities with hours on the ground, travel time, why |
| `POST /plans` | `city`, the same times, profile, `seed`, `exclude` | 3 `DayPlan`s (`Planner.md` §3.2), each with a theme and a title |
| CLI | `python -m planner destinations ...`, `python -m planner plans --city leiden ...` | The same, as text or JSON |

The test page (`planner.web`) gets the steps of §1 on top of its timeline and map. It stays local-only until the launch conditions in `Issues.md` #1 are met.

## 11. Data, licences and what goes stale

| Item | Terms or limit | Action |
|---|---|---|
| `gtfs-nl.zip` (OVapi, from NDOV open data) | Use permitted, no service level, may not claim to represent the agencies; cite "Dutch integrated real-time transit data", Stichting OpenGeo (`NetherlandsCheck.md` §3) | Nightly refresh and re-import; show "timetables as of" |
| OpenStreetMap (routing, places, map) | ODbL; credit | The items in `Issues.md` #1 |
| Place hours | `stale_days = 180` | A recheck per city twice a year |
| Map tiles | Need a provider whose terms allow the traffic | Before any public launch |
| Fares | Not in scope | Link to NS for prices |

## 12. Out of scope for version 1

- OV-fiets and bikes in general.
- Events (concerts, markets, festivals): permanent places only.
- Booking and tickets.
- Accounts and server-side profiles.
- Live delays: GTFS-realtime exists for the Netherlands and could feed plan B later.
- Origins other than Amsterdam. The design doesn't depend on Amsterdam, but the catalogue and tests start there.

## 13. Milestones

| | Milestone | Acceptance |
|---|---|---|
| M0 | Demand test (§3) | At least 30 % act on a plan, or stop |
| M1 | MOTIS adapter | The engine golden tests' Dutch counterparts pass (write 5: Amsterdam Centraal to Leiden, Utrecht and Amersfoort out and back, plus a late return); `windows` for 20 places under 1 s |
| M2 | Places for 3 cities | Each `plannable`; `places validate` clean |
| M3 | Catalogue and ranking | 3 differing cities for 10 test profiles; under 1 s; a city that fails the minimum hours is never shown |
| M4 | Generator | 3 valid, differing plans in under 3 s for each of the 50 eval requests; the side-by-side rating against Sonnet (§8.5) |
| M5 | Profile and test page | The whole flow of §1 on `planner.web` |

## 14. Open questions

- Does the user want 3 plans, or one good plan with "show me another"? M0 tells you.
- Amsterdam has its own catalogue problem: which 30 cities, and in what order to add places? Let M0's picks decide.
- Is the edge (checked connections, last safe train, plan B) visible enough in the flow? It should be on every plan card, not hidden in the details.
