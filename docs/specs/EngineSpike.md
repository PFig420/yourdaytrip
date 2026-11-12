# EngineSpike.md: can MOTIS replace the reachability engine?

This is a spike brief: **one to two days, to answer three questions, not to ship anything.** It can be done by hand or given to a coding agent. Read it fully first. Then read `ReachabilityEngine.md` §6–§10 and `engine/reach/engine.py`.

Written 2026-10-28.

## 0. The three questions

1. **Correctness:** given the same two feeds (`data/gtfs/cp.zip`, `data/gtfs/aveiro.zip`), does MOTIS find the same journeys as our engine's golden tests?
2. **Fit:** can MOTIS's API supply what the planner needs from the engine, above all `windows`, and fast enough for one plan, about 20 places per shortlist?
3. **Scale:** can MOTIS import and serve the **Dutch national feed** (`gtfs-nl.zip`, 214 MB zipped) plus Dutch OpenStreetMap on this laptop (7.5 GiB RAM, no swap)? If not, what would it need?

**Stop rule:**
- If question 1 or 2 fails badly (journeys clearly wrong, or no way to build `windows` short of hundreds of calls per plan), stop and write it down. That is a valid result.
- Do not start an adapter for the planner in this spike.

## 1. What the rest of the system needs from the engine (checked 2026-10-28)

The planner, the places layer and `mapdata` use only these (`engine/reach/engine.py`):

| Method | Line | What it returns |
|---|---|---|
| `windows(origin, date, leave_after, back_by, points, **opts)` | 215 | For each point: the earliest arrival from the origin after `leave_after`, and the latest departure from the point that still gets home by `back_by`. **This is the core of the shortlist.** |
| `earliest(origin, date, leave_after, target, **opts)` | 145 | One journey (legs: walks and rides with stop IDs and times), departing after a time |
| `latest(origin, date, target, back_by, **opts)` | 179 | One journey arriving by a time |
| `walk_seconds(a, b)` | 137 | Walking time between two points |
| `coverage(date)`, `health()` | 94, 88 | Feed validity for a date, and the feed hashes |
| `engine.feeds`, `engine.net`, `engine.warnings` | | Trip stop sequences and stop positions (the map, the "data as of" note), plus warnings |

**For the spike, only routing matters:** `windows`, `earliest`, `latest` and `walk_seconds`. A future adapter could keep our own GTFS reader for `feeds`, `coverage` and `health`.

The engine golden tests are the yardstick (`engine/tests/test_golden.py`):

| Test | What it checks |
|---|---|
| G1 | Bus terminal → Costa Nova |
| G2 | Bus terminal → São Jacinto, with the ferry |
| G3 | Campanhã → Costa Nova |
| G4 | Campanhã → Águeda |
| G5 | Latest departures |
| G6 | `windows` |
| G7 | No window |
| G9 | Night connections across the clock change |
| G10 | Sunday Costa Nova |

G8 is coverage only, so it isn't relevant to MOTIS.

## 2. MOTIS facts (checked 2026-10-28; the API is not stable yet, so pin a release)

- **What it is:** open source, MIT licence (`github.com/motis-project/motis`). It takes **one OSM `.pbf`** for streets plus **several GTFS** feeds, and serves a JSON REST API on port 8080.
- **Commands:**
  ```
  ./motis config my.osm.pbf gtfs1.zip gtfs2.zip   # writes config.yml
  ./motis import                                  # preprocesses into data/
  ./motis server                                  # http://localhost:8080
  ```
  Binaries are on the releases page (`motis-linux-amd64.tar.bz2`). A Dockerfile is in the repo, but no published image was found. Record the exact release used.
- **Endpoints that matter** (`openapi.yaml`):

| Endpoint | Use here | Key parameters |
|---|---|---|
| `/api/v6/plan` | `earliest` (`arriveBy=false`) and `latest` (`arriveBy=true`) | `fromPlace`, `toPlace` (coordinates or stop IDs), `time`, `arriveBy`, `searchWindow`, `numItineraries`, `maxTransfers`, `maxPreTransitTime`, `maxPostTransitTime`, `pedestrianProfile` |
| `/api/experimental/one-to-many-intermodal` | **candidate for `windows`:** minimal durations from one place to many places, or many to one, with transit and street legs | `one`, `many`, `time`, `arriveBy`, `maxTravelTime`, `maxTransfers`, `maxPreTransitTime`, `maxPostTransitTime` |
| `/api/v6/one-to-all` | Alternative for `windows`: every stop reachable within a duration | `one`, `time`, `maxTravelTime`, `arriveBy` |
| `/api/v1/one-to-many` (`mode=WALK`) | `walk_seconds`, with **real street walking**, not straight line × 1.3 | `one`, `many`, `mode`, `max`, `arriveBy`, `withDistance` |
| `/api/v6/trip` | A trip's stops, for the map | `tripId` |

- **The unknown to settle first:** what exactly a duration from `one-to-many-intermodal` means.
  - **Outward:** is it the earliest arrival after `time`, measured from `time`? That gives `arrive` directly: `time + duration`.
  - **Return:** for the leg home, with `arriveBy=true`, many places → home, `time = back_by`, is the duration "back_by minus the latest departure"? If so, `leave = back_by − duration`. If it is a minimum travel time independent of the departure, it is **not** the same thing, and `leave` must come from `plan` with `arriveBy=true`, one call per place.
  - Test both on a known pair from G5 before relying on either.

## 3. Setup (question 1)

1. **Get the release** into `spike/motis/` (create it; ignore it in git, see §6). Record the version.
2. **OSM for the corridor:** download Geofabrik's Portugal extract (`portugal-latest.osm.pbf`). If import memory is a problem, cut it to the corridor box (latitude 40.40–41.20, longitude −8.82 to −8.40) with `osmium extract`, which may need installing.
3. **Config and import:**
   ```
   ./motis config portugal-latest.osm.pbf ../../data/gtfs/cp.zip ../../data/gtfs/aveiro.zip
   ./motis import
   ```
   Note the import's peak memory (`/usr/bin/time -v`) and how long it takes.
4. **Start** `./motis server`, and check that `/api/v6/plan` answers for Campanhã → Aveiro on a weekday.
5. **Memory:** stop the llama model server first (`cd ~/selfhostedLLM && docker compose stop`). Use the watchdog pattern in `~/selfhostedLLM/scripts/run_compact_bench.sh` for imports.

## 4. The comparisons (questions 1 and 2)

Write one throwaway script, `spike/motis/compare.py`. It calls our engine (`reach.load("engine/config")`) and MOTIS for the same queries and prints the differences.

**Journeys (G1–G5, G9, G10):** for each golden query, compare our engine's journey with MOTIS's `plan` result:
- departure and arrival times;
- the trips used (`trip_id`);
- the transfers.

Expect walking legs to differ: MOTIS walks the streets, while ours uses the longer of straight line × 1.3 and the OSM path. Note each difference and why. **Pass:** the same trips, and arrivals within ±5 minutes, unless walking explains the gap.

**`windows` (G6, G7, plus three real shortlists):**
- **Shortlists:** use eval requests r01 (Aveiro, relaxed), r16 (Porto, packed) and r03 (Aveiro, dinner) from `planner/eval/requests.jsonl`. For each, take the points our `places` shortlist sends to `windows`, about 20.
- **Build `windows` from MOTIS:** using the cheapest method §2 allows, try `one-to-many-intermodal` for both directions first. Fall back to one `plan` call per place for the return.
- **Compare per point:** the arrive and leave times against our engine, giving median and maximum absolute difference, plus the points one engine reaches and the other doesn't.
- **Time it:** the full `windows` call per request. Our engine takes about 0.07 s for one shortlist call. MOTIS over HTTP will be slower; **pass is under about 2 s per shortlist**, which keeps a plan responsive.

**Walking:** compare `walk_seconds` with MOTIS street walking on the five worst pairs from `data/paths/underestimates-review.csv`, such as Bar 7 → Cacia station: 160 m in the engine, 975 m on the OSM path. If MOTIS gets these right, the walking-overrides workaround becomes unnecessary in a MOTIS world.

## 5. Scale (question 3, optional second day)

1. **Get the inputs:**
   - Geofabrik `netherlands-latest.osm.pbf`, on the order of a gigabyte or more;
   - `https://gtfs.ovapi.nl/nl/gtfs-nl.zip` (214 MB; terms in `NetherlandsCheck.md` §3).

   Send a User-Agent that identifies you, as OVapi asks.
2. **Import with everything else stopped** (no model server, no VS Code if you can avoid it). Record peak memory and time.
3. **If it won't fit:** try the Noord-Holland extract plus the full GTFS, then a GTFS cut to the region (a small script that keeps the trips touching a bounding box). Record what fits.
4. **If it fits:** time `plan` for Amsterdam Centraal → Haarlem, Zandvoort and Alkmaar on a Saturday, and a `windows` for about 20 places around Amsterdam.

## 6. Constraints

- **The spike stays separate.** Everything lives in `spike/motis/`; add `spike/` to `.gitignore`, or work on a branch. **Do not change** `engine/`, `planner/`, `places/` or `mapdata/`, and run their tests to prove it.
- **Commit no data:** no OSM files, GTFS files or MOTIS `data/` folders. OSM data is ODbL; the Dutch GTFS has no impersonation clause and needs its citation (`NetherlandsCheck.md` §3).
- **Pin everything:** the MOTIS release (the API is versioned per endpoint: `v1`, `v6`, `experimental`), the OSM extract date, and the feed hashes.
- **No paid APIs.**

## 7. Write-up

Write `spike/motis/REPORT.md`, and copy its conclusion into `RESTART.md` §6:

| Question | Answer | Evidence |
|---|---|---|
| 1. Same journeys on Aveiro + CP? | yes / partly / no | the golden comparison table |
| 2. Can it supply `windows` fast enough? | yes / with N calls / no | which endpoint, timings, differences |
| 3. Dutch scale on this laptop? | yes / regional only / needs a server | import memory and time, query times |

Then add:
- **Verdict:** replace the engine with a MOTIS adapter, keep ours for Portugal, or neither.
- **If replacing, a rough shape:** a `reach`-compatible class (for example `reach.motis.Engine`) that implements the §1 methods over HTTP and keeps our GTFS reader for `feeds`, `coverage` and `health`. The existing engine and planner golden tests become its acceptance test. Give a size estimate in days.
- **Surprises:** feed-ID prefixes, time zones and the clock change, frequency-based trips, the ferry, stops without names, API quirks.
