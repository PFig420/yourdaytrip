# YourDayTrip

**A car-free day-trip planner that only suggests what you can actually reach — and get back from — on today's timetables.**

Most trip planners answer "what's near me?". YourDayTrip answers a different question: *leaving after 08:00 and home by 21:00, without a car, what can I do today, and which bus, train or ferry gets me there and back?* Every leg in a plan comes from a published timetable and is checked in code; the language model never invents a time, a route or a connection.

Regions: **Aveiro, Portugal** (pilot, visitors arriving by train from Porto) and **Leiden, Utrecht and Amersfoort, Netherlands**.

**[Live demo](https://yourdaytrip.pedrofigueiredoproject.workers.dev)**: example plans for real days from Porto to Aveiro, computed by the code-only planner (see [`demo/`](demo/)).

> Status: working prototype, not launched. Timetable and map data are not included in this repository (see [Data](#data)).

![Planner test page: request form, map of the day's route in Aveiro and three alternative plans](docs/screenshot-planner.png)

<p align="center">
  <img src="docs/screenshot-timeline.png" width="480" alt="A day plan from Porto: train to Aveiro, Museu de Aveiro, Art Nouveau route, lunch, moliceiro boat tour, train home, with the last safe return connection">
  <br><em>A checked day plan: every ride is a real scheduled trip, and "last safe return" gives the latest connection that still gets you home.</em>
</p>

## How it works

```
 operator PDF timetables ──► converter ──► GTFS feed ─┐
 CP rail GTFS / Dutch national GTFS ─────────────────┤
 OpenStreetMap paths ─────► mapdata ──► walking times ┤
                                                      ▼
 request ──────────────────────────────────►  reachability engine
 ("from Porto, Saturday,                      "when can I first be at each place,
  after 08:00, back by 21:00,                  and when must I leave to get home?"
  museums and seafood")                               │
                                                      ▼
                                              places layer
                                              open + reachable + fits the interests
                                                      │ shortlist with time windows
                                                      ▼
                                              LLM (picks and orders places only)
                                                      │ draft
                                                      ▼
                                              scheduler + validator ──errors──► retry (≤ 2)
                                                      │                         └──► code-only fallback plan
                                                      ▼
                                              checked day plan + map
```

**The key design decision: the model chooses, code schedules.** The LLM sees a shortlist of places that are already known to be open and reachable, and returns only an ordered selection with suggested stay lengths. The scheduler then times every walk and ride from the engine, and the validator rejects plans that overrun opening hours, miss a meal, wait too long or miss the last safe connection home. Errors are fed back for up to two retries; if the model still fails, a deterministic planner builds the day from code alone, so the user always gets a valid plan.

## Components

| Package | What it does |
|---|---|
| [`converter/`](converter/) | Turns the Aveiro bus and ferry operators' PDF timetables (via an extracted CSV) into a static GTFS feed: 828 trips, 319 stops, 0 errors from the MobilityData GTFS validator. Handles fused stop names, school calendars and holiday services. |
| [`engine/`](engine/) | Reachability engine: forward and reverse **Connection Scan** over the GTFS feeds plus walking, answering "earliest arrival / latest departure" for many places at once. Standard library only. The Netherlands uses a [MOTIS](https://github.com/motis-project/motis) adapter behind the same interface. |
| [`mapdata/`](mapdata/) | Builds walking paths and barrier overrides from OpenStreetMap, so walking times follow real streets instead of straight lines. |
| [`places/`](places/) | Curated places layer (117 places in Aveiro, 106 in the Netherlands) with opening hours, visit lengths, meals and provenance per record; produces the time-windowed shortlist. |
| [`planner/`](planner/) | LLM planner, scheduler, validator, code-only fallback and multi-plan generator, plus a local web test page with a map of the day. Three model backends: Claude API, Claude Code CLI (testing), and a self-hosted OpenAI-compatible server. |
| [`planner/eval/`](planner/eval/) | Evaluation harness: batches of plan requests run through each model configuration, measuring first-try validity, retries, fallback rate and error types, used to choose the model and target prompt fixes. |

Each package has its own README with commands and recorded design decisions.

## Running it

Python 3.11+. The engine, places and converter cores use only the standard library; the planner needs `anthropic`, and the web pages need `fastapi` and `uvicorn`.

```bash
pip install -e "engine[web,dev]" -e "places[web,dev]" -e "planner[web,dev]" -e "converter[dev]"

# tests (run each suite separately; they share test file names)
python -m pytest planner/tests
(cd engine && python -m pytest)
(cd places && python -m pytest)
(cd converter && python -m pytest)
(cd mapdata && python -m pytest)
```

Most tests need the feeds and map data described below; without them they error or skip. With the data in place all suites pass (461 tests).

A plan from the command line, code-only (no model, no API key):

```bash
export PYTHONPATH=planner:places:engine
python -m planner plan --from porto-campanha --date 2026-10-24 --after 08:00 --back-by 21:00 \
       --interests history,maritime --pace relaxed
```

Add `--llm` to have Claude draft the plan (needs `ANTHROPIC_API_KEY`), or run the test page with `python -m planner.web` (http://127.0.0.1:8300/).

## Data

The repository holds code, configuration and the curated places. **Timetable feeds and OpenStreetMap extracts are not included** and must be rebuilt locally:

- **Aveiro bus and ferry:** extracted from the operators' published PDF timetables by `schedules/` and built by `converter/` (`data/gtfs/aveiro.zip`).
- **CP (Portuguese rail):** CP's public GTFS feed.
- **Netherlands:** the national GTFS feed published by OVapi, run through MOTIS (`tools/motis-nl.sh`).
- **Walking paths:** OpenStreetMap via Overpass (`python -m mapdata.build`).

Map data © OpenStreetMap contributors, available under the [ODbL](https://opendatacommons.org/licenses/odbl/). Timetables are the operators' published schedules and are indicative; this project is not affiliated with any transport operator.

## How it was built

The design lives in [`docs/specs/`](docs/specs/): one build spec per component (engine, converter, places, planner, map, Netherlands port), each with milestones, acceptance tests and recorded decisions. Implementation was done with Claude Code working from those specs; design decisions, data review and the hand-checked journey gates in [`docs/gate1/`](docs/gate1/) were done by me.

## Licence

Code under the [MIT licence](LICENSE). Data sources keep their own licences (see above).
