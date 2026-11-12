# NL1-RegionsAndMotis.md: regions, and MOTIS as the Dutch engine

This is a build brief for a coding agent working in this repository. Read it fully before starting. Then read `NLPort.md` (the roadmap and its rules, §3), `spike/motis/REPORT.md` in full (especially "Surprises" and the adapter sketch under "Verdict"), `EngineSpike.md` §1, `engine/reach/engine.py`, `engine/reach/models.py`, and `planner/planner/core.py` `load()`. Record every choice this brief leaves open, dated, under "Decisions" in `engine/README.md` (engine and adapter) or `planner/README.md` (regions, planner).

Written 2026-10-29.

## 0. Goal

1. **A region setting,** `aveiro` (the default) or `nl`, that picks the engine, the feeds, the time zone, the holidays, the places data and config, the origins, the disclaimers and the map source.
2. **A MOTIS-backed engine for `nl`** with the same interface and the same result classes as `reach.Engine`, so that the places layer and the planner run unchanged on top of it.
3. **Proof:** Dutch golden journeys, and an end-to-end Dutch plan built from a few fixture places.

**Not in this brief:** Dutch places data (NL2), the generator's Dutch themes and the eval (NL3), and the destination step (NL4).

## 1. Region config

- **Location:** `config/regions/aveiro.toml` and `config/regions/nl.toml` at the repo root. The fields:
  - `id`, `name`, `timezone`;
  - `engine` (`kind = "python"` with `config_dir`, or `kind = "motis"` with `url`, `feed` and `data_dir`);
  - `places_data`, `places_config`;
  - `origins` (a list of `{id, name, lat, lon}`);
  - `holidays` (`"pt"` or `"nl"`);
  - `credits` (extra disclaimer lines);
  - `map` (`"osm_cache"` or `"engine_geometry"`).
- **Selection:**
  - `planner.load(region="aveiro")` and `places.load(..., region=...)`;
  - `--region` on the CLIs (`planner`, `places`, `planner.web`);
  - the environment variable `YDT_REGION`;
  - the default is `aveiro`. Explicit arguments win over the region file.
- **`aveiro.toml` reproduces today exactly:**
  - Python engine on `engine/config`, `Europe/Lisbon`;
  - `places/data` and `places/config`;
  - the three current origins, `pt` holidays, `osm_cache` map.
  - **With it, every existing test passes untouched.** Add one test that loads `aveiro` explicitly and gets the same pack and plan as today's default for the golden request.
- **Remove the hard-coding:**
  - The time zone (`reach/calendar.py` `TZ`, `places/sun.py` `TZ`, `planner/timeutil.py`) comes from the loaded region. Pass it in; don't use a module global that a second region could overwrite. Decide how and record it.
  - `ORIGINS` comes from the region; `planner/models.py` keeps a helper to read it.
  - `DISCLAIMERS` gains the region's `credits`.
- **Holidays:** make `places/holidays.py` pick national rules by country code.
  - Implement `nl`: Nieuwjaarsdag, Goede Vrijdag (shops and museums often open: record how `PH` is treated), Eerste and Tweede Paasdag, Koningsdag (27 Apr, or 26 Apr when the 27th is a Sunday), Bevrijdingsdag (5 May), Hemelvaartsdag, Eerste and Tweede Pinksterdag, Eerste and Tweede Kerstdag.
  - **Check the list against rijksoverheid.nl** and cite the URL in a comment, as the Portuguese list cites the Câmaras.
  - Dutch municipalities have no municipal holidays of this kind, so `[municipal]` stays empty.

## 2. The MOTIS adapter (`engine/reach/motis.py`)

### 2.1 Interface
Class `MotisEngine`, with the methods the planner, places layer and map use:
- `earliest`, `latest`, `windows`, `walk_seconds`;
- `coverage`, `health`;
- the attributes `warnings` and `feeds`, and whatever the map needs (§3).

`grep` the planner and places packages for every engine call and option they pass (for example `max_walk_m`, `transfer_buffer_s` and the others in `_OPT_NAMES`). Support each one, or reject it with a clear error and record which.

It returns the same dataclasses: `Journey`, `RideLeg`, `WalkLeg`, `Window`, `WindowResult`, `Coverage`.

### 2.2 Mapping (from the spike)
- **`earliest` / `latest`:** `/api/v6/plan` (with `arriveBy` for `latest`). Pick the itinerary with the earliest arrival, or the latest departure, from the returned set.
- **`windows`:** two `/api/experimental/one-to-many-intermodal` calls per `max_walk_m` group.
  - `arrive = leave_after + duration` outward; `leave = back_by − duration` on the return.
  - Status is derived: `unreachable`, `no_return`, `no_window`.
  - `rides = transfers + 1`.
- **`walk_seconds`:** `/api/v1/one-to-many`, mode WALK.
- **Times:** MOTIS answers in UTC and cuts seconds. The engine's instants are UTC epoch seconds.
- **Ids:** strip MOTIS's `YYYYMMDD_HH:MM_<dataset>_` prefix from trip ids, and map stop ids back to the feed's own ids. The planner's plan B and safe return ask for journeys from a boarding stop, so a stop id from one answer must work as an origin in the next.
- **Known differences:**
  - MOTIS adds a one-minute street leg at each end, so a vehicle leaving at the query minute is missed. Ask 1–2 minutes earlier when the point is at a stop, as in the spike's G1.
  - MOTIS allows tighter changes than `transfer_buffer_s = 120`. Enforce the buffer: drop an itinerary whose change is shorter. Record how.

### 2.3 Feed facts without reading the whole feed
- **Don't load `stop_times.txt` in Python** (932 MB unpacked).
- `coverage` and `health` read only `feed_info.txt`, `calendar.txt` / `calendar_dates.txt` and the zip's hash.
- Stop names and positions can come from `stops.txt` (small) or from MOTIS.

### 2.4 Running MOTIS
- **Pin MOTIS v2.11.4** (the spike's binary and sha256 in `spike/motis/REPORT.md` "Pins").
- **Script `tools/motis-nl.sh`** with `fetch`, `import`, `serve` and `status`:
  - **fetch:** `gtfs-nl.zip` from gtfs.ovapi.nl with an identifying User-Agent, plus the Geofabrik Netherlands extract when older than 3 months.
  - **import:** with the memory watchdog of `spike/motis/run_import.sh`. Set `first_day` to today, and `rm -rf` the data directory when `num_days` changes (spike note).
- Data lives in a git-ignored `data/motis-nl/`. Keep the config as `config/motis-nl.yml`, starting from `spike/motis/nl/config.yml`.
- **Shapes:** decide whether the map needs `with_shapes: true` (259 MB more; §3). Measure the import peak with it before turning it on.

## 3. The map for `nl`

- `mapview.py` draws rides through their trip's stops and uses the Aveiro OSM path cache. For `map = "engine_geometry"`, take each leg's geometry from MOTIS's plan answer (its leg polyline and intermediate stops) instead.
- Keep it in the `Journey` you return. Add an optional field if needed; Aveiro's stay unchanged.
- Walks: MOTIS's street geometry.
- **`mapdata` is not built for the Netherlands.**

## 4. Tests

**Offline:**
- Record MOTIS answers as JSON fixtures in `engine/tests/fixtures/motis/`, with a small recorder script.
- Unit-test the mapping: times, ids, the window statuses, the transfer buffer, the one-minute offset, and `coverage` from a tiny fake feed.

**Dutch golden journeys** (live, marked `motis`, skipped when no server is running), with the answers also kept as fixtures:

| Test | Query |
|---|---|
| N1 | Amsterdam Centraal → Leiden Centraal, after 09:00 on a Saturday |
| N2 | Amsterdam Centraal → Utrecht Centraal, weekday |
| N3 | Amsterdam Centraal → Amersfoort Centraal |
| N4 | Leiden Centraal → Amsterdam Centraal, latest back by 21:00 |
| N5 | A late return after 23:00 |
| N6 | `windows` for 20 points around Leiden and Utrecht, under 1 s |

**Write `gate1/Gate1-NL.md`:** N1–N5 with the trips and times, for Pedro to check by hand against ns.nl or 9292, like `gate1/Gate1Checklist.md`.

**End to end:**
- Five or six hand-made Leiden place records, marked as fixtures (not data), in `planner/tests/fixtures/nl-places/`.
- With them and the recorded MOTIS answers, `plans()` on `region=nl` returns at least one valid plan, with times in `Europe/Amsterdam`.

**Aveiro:** all existing suites pass unchanged.

## 5. Order of work and acceptance

1. Region config, with `aveiro` reproducing today. All suites pass.
2. Time zone, origins, holidays and credits per region.
3. `MotisEngine`, its fixtures and unit tests.
4. `tools/motis-nl.sh`, then a fresh import and N1–N6 live.
5. The map from MOTIS geometry.
6. The end-to-end Dutch plan from fixture places.
7. Docs: `engine/README.md`, `planner/README.md`, a new `RESTART.md` row for the Dutch feed (refresh daily; it covers about six weeks), and `NLPort.md` §2 state.

**Done when:**
- All existing suites pass.
- The new tests pass offline.
- N1–N6 pass live.
- `gate1/Gate1-NL.md` is written.
- `python -m planner plans --region nl --from amsterdam-centraal ...` prints a plan, using the fixture places.

## 6. Things not to do

- Don't change Aveiro's behaviour, data, or golden expectations.
- Don't read the full Dutch feed in Python.
- Don't add OV-fiets, real-time data or fares.
- No LLM calls.
- Don't run the MOTIS import alongside another heavy job.
- Don't commit.
