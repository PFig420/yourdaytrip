"""MotisEngine: the Engine interface over a running MOTIS server (NL1-RegionsAndMotis.md 2).

Same methods and result classes as `reach.Engine`, so the places layer and the planner run on it unchanged. The routing is
MOTIS's (`/api/v6/plan`, `/api/experimental/one-to-many-intermodal`, `/api/v1/one-to-many`); this module maps its answers
(UTC, cut to the minute, prefixed ids) to the engine's: UTC epoch seconds, feed-prefixed ids (`nl:<gtfs stop_id>`).
The feed is never read whole: only stops.txt, feed_info.txt, calendar_dates.txt (and calendar.txt if present) and the zip's hash.
"""
from __future__ import annotations

import csv
import datetime as dt
import functools
import io
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

from . import coverage as cov
from .calendar import local_instant, to_date, use_tz
from .engine import BadInput, CoverageError, Options, ReachError, _point, zoned
from .gtfs import Feed, route_mode, sha256_file
from .models import Journey, RideLeg, WalkLeg, Window, WindowResult
from .network import haversine

FEED_ID = "nl"
STREET_MODES = {"WALK", "BIKE", "CAR", "RENTAL", "CAR_PARKING", "CAR_DROPOFF", "FLEX"}
# GTFS basic route types -> MOTIS transit modes (for exclude_route_types)
MODE_OF_TYPE = {0: "TRAM", 1: "SUBWAY", 2: "RAIL", 3: "BUS", 4: "FERRY"}
ALL_TRANSIT_TYPES = frozenset(MODE_OF_TYPE)
ENDPOINT_WALK_M = 25            # a first or last street leg this short is MOTIS's one-minute minimum, not a walk (2.2)
OFFSET_S = 120                  # ask this much earlier (later for latest): a vehicle leaving at the query minute is missed (2.2)
MANY_CHUNK = 120                # MOTIS caps `many` at onetomany_max_many (128 by default)
NO_TIMETABLE = "outside of loaded timetable window"


class MotisError(ReachError):
    code = "engine_unavailable"
    http = 503


class HttpTransport:
    """GET JSON from the MOTIS server. `get(path, params) -> dict | list`; tests and the recorder swap in their own."""

    def __init__(self, url="http://127.0.0.1:8080", timeout=60):
        self.url, self.timeout = url.rstrip("/"), timeout

    def get(self, path, params):
        q = urllib.parse.urlencode(params, quote_via=urllib.parse.quote, safe=",;:")
        req = urllib.request.Request(f"{self.url}{path}?{q}", headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                msg = json.loads(body).get("error", body)
            except ValueError:
                msg = body
            raise MotisHttpError(e.code, str(msg)) from None
        except (urllib.error.URLError, OSError) as e:
            raise MotisError(f"MOTIS is not reachable at {self.url} ({e}); start it with tools/motis-nl.sh serve") from e


class MotisHttpError(MotisError):
    def __init__(self, status, message):
        super().__init__(f"MOTIS answered {status}: {message}")
        self.status, self.message = status, message


# ---- small helpers ---------------------------------------------------------------------------------------------------------------
def _utc(instant: int) -> str:
    return dt.datetime.fromtimestamp(instant, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso: str) -> int:
    return int(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def decode_polyline(s: str, precision: int = 6):
    """Google encoded polyline -> [[lon, lat], ...] (GeoJSON order)."""
    out, i, lat, lon, f = [], 0, 0, 0, 10 ** precision
    while i < len(s):
        for k in (0, 1):
            shift = result = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            d = ~(result >> 1) if result & 1 else result >> 1
            if k == 0:
                lat += d
            else:
                lon += d
        out.append([lon / f, lat / f])
    return out


class _StopIndex:
    """Nearest-stop lookups on a 0.01 degree grid; stands in for Engine.net where the places validator asks for `_within`."""

    def __init__(self, stops: dict):
        self.ids = list(stops)
        self.lat = [stops[i][1] for i in self.ids]
        self.lon = [stops[i][2] for i in self.ids]
        self.names = [stops[i][0] for i in self.ids]
        self._grid: dict = {}
        for n, (la, lo) in enumerate(zip(self.lat, self.lon)):
            self._grid.setdefault((int(la * 100), int(lo * 100)), []).append(n)

    def _within(self, lat, lon, limit_m):
        """[(stop index, metres)] for stops within limit_m."""
        reach = int(limit_m / 1000) + 2             # cells of 0.01 degree are at least ~0.7 km wide in the Netherlands
        ci, cj = int(lat * 100), int(lon * 100)
        out = []
        for i in range(ci - reach, ci + reach + 1):
            for j in range(cj - 2 * reach, cj + 2 * reach + 1):
                for n in self._grid.get((i, j), ()):
                    m = haversine(lat, lon, self.lat[n], self.lon[n])
                    if m <= limit_m:
                        out.append((n, m))
        return out


def _csv_rows(z: zipfile.ZipFile, name: str):
    if name not in z.namelist():
        return
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def read_feed_facts(feed_id: str, path: str, sha: str | None = None) -> tuple[Feed, dict]:
    """A Feed holding stops and validity only (routes and trips stay empty: MOTIS owns the timetable), and the feed_info row.
    Reads stops.txt, feed_info.txt, calendar.txt and calendar_dates.txt; never stop_times.txt (932 MB unpacked for NL)."""
    p = feed_id + ":"
    stops, dates = {}, []
    info = {}
    with zipfile.ZipFile(path) as z:
        for r in _csv_rows(z, "stops.txt"):
            if r.get("location_type", "") not in ("", "0"):
                continue
            stops[p + r["stop_id"]] = (r["stop_name"], float(r["stop_lat"]), float(r["stop_lon"]))
        for r in _csv_rows(z, "feed_info.txt"):
            info = dict(r)
        calendar, added, removed = {}, {}, {}
        for r in _csv_rows(z, "calendar.txt"):
            days = [r[d] == "1" for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")]
            calendar[p + r["service_id"]] = (days, r["start_date"], r["end_date"])
            dates += [r["start_date"], r["end_date"]]
        for r in _csv_rows(z, "calendar_dates.txt"):
            if r["exception_type"] == "1":
                added.setdefault(p + r["service_id"], set()).add(r["date"])
                dates.append(r["date"])
    first = info.get("feed_start_date") or (min(dates) if dates else "")
    last = info.get("feed_end_date") or (max(dates) if dates else "")
    return Feed(feed_id, str(path), sha or sha256_file(str(path)), stops, {}, {}, {}, {}, {}, first, last), info


def _imported_window(data_dir) -> tuple[str, str] | None:
    """(first, last) service dates 'YYYYMMDD' the MOTIS import covers, from its config.yml (first_day, num_days), or None."""
    try:
        text = (Path(data_dir) / "config.yml").read_text(encoding="utf-8")
        first = re.search(r"^\s*first_day:\s*(\d{4}-\d{2}-\d{2})", text, re.M)
        days = re.search(r"^\s*num_days:\s*(\d+)", text, re.M)
        if not (first and days):
            return None
        d0 = dt.date.fromisoformat(first[1])
        d1 = d0 + dt.timedelta(days=int(days[1]) - 1)
        return d0.strftime("%Y%m%d"), d1.strftime("%Y%m%d")
    except (OSError, ValueError):
        return None


# ---- the engine -------------------------------------------------------------------------------------------------------------------
_OPT_NAMES = {"max_walk_m", "transfer_buffer_s", "min_stay_s", "exclude_route_types", "exclude_routes",
              "include_journeys", "strict_coverage"}


class MotisEngine:
    """`reach.Engine` over MOTIS. Differences from the Python engine are listed in engine/README.md (Decisions, NL1)."""

    kind = "motis"

    def __init__(self, region, transport=None, feed_path=None):
        self.region = region
        ec = region.engine
        self.tz = ZoneInfo(region.timezone)
        self.tag = ec.get("tag", "gtfs-nl")                     # MOTIS prefixes ids with the dataset name
        self.cfg = {
            "walk_speed_mps": float(ec.get("walk_speed_mps", 1.2)),
            "walk_detour": float(ec.get("walk_detour", 1.3)),
            "access_max_m": float(ec.get("access_max_m", 1200)),
            "access_max_limit_m": float(ec.get("access_max_limit_m", 2000)),
            "transfer_buffer_s": int(ec.get("transfer_buffer_s", 120)),
            "num_itineraries": int(ec.get("num_itineraries", 4)),
            "search_window_s": int(ec.get("search_window_s", 3600)),
        }
        self.transport = transport or HttpTransport(ec["url"], float(ec.get("timeout_s", 60)))
        self.warnings: list[str] = []
        path = Path(feed_path) if feed_path else Path(region.path(ec["feed"]))
        feed, self.feed_info = read_feed_facts(FEED_ID, str(path))
        self.raw_validity = (feed.first_date, feed.last_date)
        win = _imported_window(region.path(ec["data_dir"])) if ec.get("data_dir") and not feed_path else None
        if win:                                              # what MOTIS can answer: the feed's dates inside the imported days
            feed.first_date, feed.last_date = max(feed.first_date, win[0]), min(feed.last_date, win[1])
        self.feeds = [feed]
        self._stops = feed.stops
        self._motis_id = {sid: self.tag + "_" + sid[len(FEED_ID) + 1:] for sid in self._stops}
        self._our_id = {m: sid for sid, m in self._motis_id.items()}
        self.net = _StopIndex(self._stops)
        self._trip_prefix = re.compile(r"^\d{8}_\d\d:\d\d_" + re.escape(self.tag) + "_")
        self._geometry: dict = {}                            # leg geometry for the map, filled as journeys are built
        self._walk_cache: dict = {}
        self.stats = {"calls": 0, "seconds": 0.0}

    # ---- transport ------------------------------------------------------------------------------------------------------------
    def _get(self, path, params):
        t = time.perf_counter()
        try:
            return self.transport.get(path, params)
        finally:
            self.stats["calls"] += 1
            self.stats["seconds"] += time.perf_counter() - t

    # ---- helpers --------------------------------------------------------------------------------------------------------------
    def health(self):
        f = self.feeds[0]
        return {"feeds": [{"id": f.id, "path": f.path, "sha256": f.sha256, "stops": len(f.stops), "routes": None,
                           "trips": None, "first_date": f.first_date, "last_date": f.last_date,
                           "feed_info": dict(self.feed_info), "feed_valid": list(self.raw_validity)}],
                "engine": "motis", "url": getattr(self.transport, "url", None), "walk_overrides": None,
                "warnings": self.warnings}

    def coverage(self, date):
        return cov.check(self.feeds, date)

    def _opts(self, kw) -> Options:
        bad = set(kw) - _OPT_NAMES
        if bad:
            raise BadInput(f"unknown option(s): {', '.join(sorted(bad))}")
        mw = float(kw.get("max_walk_m", self.cfg["access_max_m"]))
        if not 0 <= mw <= self.cfg["access_max_limit_m"]:
            raise BadInput(f"max_walk_m must be between 0 and {self.cfg['access_max_limit_m']:g}")
        buf = int(kw.get("transfer_buffer_s", self.cfg["transfer_buffer_s"]))
        if buf < 0:
            raise BadInput("transfer_buffer_s must be >= 0")
        return Options(mw, buf, int(kw.get("min_stay_s", 0)),
                       frozenset(int(x) for x in kw.get("exclude_route_types") or ()),
                       frozenset(str(x) for x in kw.get("exclude_routes") or ()),
                       bool(kw.get("include_journeys", False)), bool(kw.get("strict_coverage", False)))

    def _prepare(self, date, kw):
        try:
            d = to_date(date)
        except ValueError as e:
            raise BadInput(f"bad date: {date}") from e
        o = self._opts(kw)
        c = self.coverage(d)
        if o.strict_coverage and c.missing_feeds:
            raise CoverageError("; ".join(c.warnings))
        return d, o, c

    @staticmethod
    def _time(d, s, what):
        try:
            return local_instant(d, s)
        except (ValueError, TypeError) as e:
            raise BadInput(f"bad {what}: {s}") from e

    def _walk_limit_s(self, max_walk_m: float) -> int:
        """The engine's walk rule in seconds: metres x detour / speed (MOTIS walks real streets, so this is only the limit)."""
        return int(math.ceil(max_walk_m * self.cfg["walk_detour"] / self.cfg["walk_speed_mps"]))

    def _common(self, o: Options) -> dict:
        lim = self._walk_limit_s(o.max_walk_m)
        p = {"maxPreTransitTime": lim, "maxPostTransitTime": lim, "pedestrianSpeed": self.cfg["walk_speed_mps"],
             "maxMatchingDistance": 250}
        extra = math.ceil((o.transfer_buffer_s - 120) / 60)       # MOTIS's own minimum change is the config's 2 minutes
        if extra > 0:
            p["additionalTransferTime"] = extra
        if o.exclude_route_types:
            keep = sorted(MODE_OF_TYPE[t] for t in ALL_TRANSIT_TYPES - o.exclude_route_types)
            p["transitModes"] = ",".join(keep) if keep else "NONE"
        return p

    def _place(self, p):
        """A MOTIS place for a point: its stop id when the point's id is one of the feed's stops (a stop id from one answer must
        work as an origin in the next), else 'lat,lon'."""
        m = self._motis_id.get(p[0])
        return m if m else f"{p[1]:.6f},{p[2]:.6f}"

    @staticmethod
    def _latlon(p):
        return f"{p[1]:.6f};{p[2]:.6f}"

    def stop_point(self, stop_id):
        n, la, lo = self._stops[stop_id]
        return (stop_id, la, lo)

    # ---- id mapping -----------------------------------------------------------------------------------------------------------
    def _stop_id(self, place) -> str:
        sid = place.get("stopId")
        if not sid:
            return ""
        ours = self._our_id.get(sid)
        if ours:
            return ours
        return FEED_ID + ":" + (sid[len(self.tag) + 1:] if sid.startswith(self.tag + "_") else sid)

    def _strip(self, motis_id: str) -> str:
        if not motis_id:
            return ""
        m = self._trip_prefix.match(motis_id)
        if m:
            return FEED_ID + ":" + motis_id[m.end():]
        if motis_id.startswith(self.tag + "_"):
            return FEED_ID + ":" + motis_id[len(self.tag) + 1:]
        return motis_id

    # ---- itinerary -> Journey -------------------------------------------------------------------------------------------------
    def _legs(self, it, origin, target):
        """MOTIS legs -> engine legs (no clamping yet). Walk legs keep MOTIS's street time; the first and last carry the point ids."""
        legs = []
        last = len(it["legs"]) - 1
        for i, l in enumerate(it["legs"]):
            frm, to = l["from"], l["to"]
            b, a = _epoch(l["startTime"]), _epoch(l["endTime"])
            if l["mode"] in STREET_MODES:
                fid = origin[0] if i == 0 and not frm.get("stopId") else self._stop_id(frm)
                tid = target[0] if i == last and not to.get("stopId") else self._stop_id(to)
                legs.append(WalkLeg("walk", origin[0] if fid == origin[0] else frm.get("name", ""),
                                    target[0] if tid == target[0] else to.get("name", ""),
                                    round(l.get("distance") or 0), int(l.get("duration", a - b)), b, a, fid, tid,
                                    self._walk_geometry(l)))
                continue
            mode, _basic = route_mode(int(l["routeType"])) if l.get("routeType") is not None else (l["mode"].lower(), 0)
            legs.append(RideLeg("ride", mode, FEED_ID, self._strip(l.get("routeId", "")),
                                l.get("routeShortName") or l.get("displayName") or "", l.get("routeLongName") or "",
                                self._strip(l.get("tripId", "")), l.get("headsign") or "",
                                self._stop_id(frm), frm.get("name", ""), b, self._stop_id(to), to.get("name", ""), a,
                                self._ride_geometry(l)))
        return legs

    def _poly(self, l):
        g = l.get("legGeometry") or {}
        pts = g.get("points") or ""
        return decode_polyline(pts, int(g.get("precision", 6))) if pts else []

    def _walk_geometry(self, l):
        c = self._poly(l)
        return {"coords": c} if len(c) >= 2 else None

    def _ride_geometry(self, l):
        c = self._poly(l)
        if len(c) < 2:
            return None
        ids = [self._stop_id(l["from"])] + [self._stop_id(s) for s in l.get("intermediateStops") or ()] + [self._stop_id(l["to"])]
        return {"coords": c, "stops": [i for i in ids if i]}

    def _remember(self, legs):
        """Keep each leg's geometry for the map, keyed by what the plan's own entries carry (leg_geometry)."""
        for l in legs:
            if l.geometry:
                key = ("ride", l.trip_id, l.board_stop_id, l.alight_stop_id) if l.type == "ride" else ("walk", l.from_id, l.to_id)
                self._geometry[key] = l.geometry

    def leg_geometry(self, kind, *key):
        """The geometry MOTIS returned for a leg: ('ride', trip_id, board_stop_id, alight_stop_id) or ('walk', from_id, to_id);
        {'coords': [[lon, lat], ...], 'stops': [...]} or None when no such leg was built in this process."""
        return self._geometry.get((kind, *key))

    @staticmethod
    def _gap_ok(legs, buffer_s):
        """Every change needs its walk plus the buffer (the Python engine's rule); MOTIS allows tighter ones."""
        rides = [i for i, l in enumerate(legs) if l.type == "ride"]
        for a, b in zip(rides, rides[1:]):
            walk = sum(l.seconds for l in legs[a + 1:b])
            if legs[b].board_time - legs[a].alight_time - walk < buffer_s:
                return False
        return True

    def _journey(self, it, origin, target, o: Options, coverage, lo=None, hi=None):
        """-> Journey or None. lo: the earliest the visitor may leave; hi: the latest they may arrive (the 1-2 minute offset
        means MOTIS can start early or end late: tiny end walks are dropped, the rest is checked against lo/hi)."""
        legs = self._legs(it, origin, target)
        if not legs:
            return None
        if o.exclude_routes and any(l.type == "ride" and l.route_id in o.exclude_routes for l in legs):
            return None
        if len(legs) > 1 and legs[0].type == "walk" and legs[0].metres < ENDPOINT_WALK_M and legs[0].to_id != target[0]:
            legs.pop(0)
        if len(legs) > 1 and legs[-1].type == "walk" and legs[-1].metres < ENDPOINT_WALK_M and legs[-1].from_id != origin[0]:
            legs.pop()
        if not self._gap_ok(legs, o.transfer_buffer_s):
            return None
        depart = legs[0].board_time if legs[0].type == "ride" else legs[0].depart
        arrive = legs[-1].alight_time if legs[-1].type == "ride" else legs[-1].arrive
        if lo is not None and depart < lo:
            # a street leg that MOTIS started early can start at `lo` if the next leg is not hit
            first = legs[0]
            if first.type == "walk" and len(legs) > 1:
                shift = lo - first.depart
                nxt = legs[1].board_time if legs[1].type == "ride" else legs[1].depart
                if first.arrive + shift > nxt:
                    return None
                legs[0] = WalkLeg(first.type, first.from_, first.to, first.metres, first.seconds, first.depart + shift,
                                  first.arrive + shift, first.from_id, first.to_id, first.geometry)
                depart = lo
            elif first.type == "walk":                      # a walk-only journey: start it at lo
                legs[0] = WalkLeg(first.type, first.from_, first.to, first.metres, first.seconds, lo, lo + first.seconds,
                                  first.from_id, first.to_id, first.geometry)
                depart, arrive = lo, lo + first.seconds
            else:
                return None
        if hi is not None and arrive > hi:
            last = legs[-1]
            if last.type == "walk" and len(legs) == 1:
                legs[0] = WalkLeg(last.type, last.from_, last.to, last.metres, last.seconds, hi - last.seconds, hi,
                                  last.from_id, last.to_id, last.geometry)
                depart, arrive = hi - last.seconds, hi
            else:
                return None
        rides = sum(1 for l in legs if l.type == "ride")
        walk_s = sum(l.seconds for l in legs if l.type == "walk")
        self._remember(legs)
        return Journey(depart, arrive, tuple(legs), rides, walk_s, coverage, tuple(coverage.warnings))

    # ---- plan -----------------------------------------------------------------------------------------------------------------
    def _plan(self, origin, target, t, arrive_by, o: Options):
        params = {"fromPlace": self._place(origin), "toPlace": self._place(target), "time": _utc(t),
                  "arriveBy": "true" if arrive_by else "false", "numItineraries": self.cfg["num_itineraries"],
                  "searchWindow": self.cfg["search_window_s"], "maxDirectTime": self._walk_limit_s(o.max_walk_m),
                  **self._common(o)}
        try:
            d = self._get("/api/v6/plan", params)
        except MotisHttpError as e:
            if NO_TIMETABLE in e.message:
                return []
            raise
        out = list(d.get("itineraries") or [])
        out += list(d.get("direct") or [])
        return out

    @zoned
    def earliest(self, origin, date, leave_after, target, **opts):
        origin, target = _point(origin), _point(target)
        d, o, c = self._prepare(date, opts)
        t0 = self._time(d, leave_after, "leave_after")
        js = [self._journey(it, origin, target, o, c, lo=t0) for it in self._plan(origin, target, t0 - OFFSET_S, False, o)]
        js = [j for j in js if j is not None]
        if not js:
            return None
        return min(js, key=lambda j: (j.arrive, j.rides, -j.depart))

    @zoned
    def latest(self, origin, date, target, back_by, **opts):
        origin, target = _point(origin), _point(target)
        d, o, c = self._prepare(date, opts)
        deadline = self._time(d, back_by, "back_by")
        js = [self._journey(it, origin, target, o, c, hi=deadline) for it in self._plan(origin, target, deadline + OFFSET_S, True, o)]
        js = [j for j in js if j is not None]
        if not js:
            return None
        return max(js, key=lambda j: (j.depart, -j.rides, -j.arrive))

    # ---- walking --------------------------------------------------------------------------------------------------------------
    def walk_seconds_many(self, a, bs, max_s=7200):
        """Street walking seconds from (lat, lon) `a` to each of `bs`; None where MOTIS finds no walk within max_s."""
        out = [None] * len(bs)
        todo = []
        for i, b in enumerate(bs):
            k = (round(a[0], 6), round(a[1], 6), round(b[0], 6), round(b[1], 6))
            if k in self._walk_cache:
                out[i] = self._walk_cache[k]
            else:
                todo.append((i, k, b))
        for s in range(0, len(todo), MANY_CHUNK):
            chunk = todo[s:s + MANY_CHUNK]
            res = self._get("/api/v1/one-to-many", {"one": f"{a[0]:.6f};{a[1]:.6f}",
                                                   "many": ",".join(f"{b[0]:.6f};{b[1]:.6f}" for _, _, b in chunk),
                                                   "mode": "WALK", "max": max_s, "maxMatchingDistance": 250, "arriveBy": "false"})
            for (i, k, _), r in zip(chunk, res):
                v = int(round(r["duration"])) if r and "duration" in r else None
                self._walk_cache[k] = out[i] = v
        return out

    def walk_seconds(self, a, b):
        """Walking time in seconds on the street network between two (lat, lon) points, or None if MOTIS finds none."""
        return self.walk_seconds_many(a, [b])[0]

    # ---- windows --------------------------------------------------------------------------------------------------------------
    def _many(self, origin, pts, t, arrive_by, span_min, o: Options):
        """One-to-many-intermodal in chunks -> per point (duration_s, transfers) of the quickest way, or None."""
        common = {**self._common(o), "maxTravelTime": span_min, "maxDirectTime": self._walk_limit_s(o.max_walk_m)}
        res = []
        for s in range(0, len(pts), MANY_CHUNK):
            chunk = pts[s:s + MANY_CHUNK]
            try:
                d = self._get("/api/experimental/one-to-many-intermodal",
                              {"one": self._latlon(origin), "many": ",".join(self._latlon(p) for p in chunk), "time": _utc(t),
                               "arriveBy": "true" if arrive_by else "false", **common})
            except MotisHttpError as e:
                if NO_TIMETABLE in e.message:
                    res += [None] * len(chunk)
                    continue
                raise
            tr = d.get("transit_durations") or []
            st = d.get("street_durations") or []
            for i in range(len(chunk)):
                best = None
                for x in (tr[i] if i < len(tr) and tr[i] else ()):
                    cand = (float(x["duration"]), int(x.get("transfers", 0)) + 1, "transit")
                    if best is None or cand[:2] < best[:2]:
                        best = cand
                w = st[i] if i < len(st) else None
                if w and "duration" in w:
                    cand = (float(w["duration"]), 0, "walk")
                    if best is None or cand[:2] < best[:2]:
                        best = cand
                res.append(best)
        return res

    @zoned
    def windows(self, origin, date, leave_after, back_by, points, **opts):
        origin = _point(origin)
        pts = [_point(p) for p in points]
        d, o, c = self._prepare(date, opts)
        t0 = self._time(d, leave_after, "leave_after")
        deadline = self._time(d, back_by, "back_by")
        if deadline <= t0:
            raise BadInput("back_by must be after leave_after")
        span = math.ceil((deadline - t0) / 60) + 2
        out_r = self._many(origin, pts, t0 - OFFSET_S, False, span, o) if pts else []
        back_r = self._many(origin, pts, deadline + OFFSET_S, True, span, o) if pts else []
        out = []
        for p, ro, rb in zip(pts, out_r, back_r):
            arrive = leave = None
            if ro:
                arrive = (t0 if ro[2] == "walk" else t0 - OFFSET_S) + int(ro[0])
                arrive = max(arrive, t0)
                if arrive > deadline:
                    arrive = None
            if rb:
                leave = deadline - int(rb[0]) if rb[2] == "walk" else deadline + OFFSET_S - int(rb[0])
                leave = min(leave, deadline)
                if leave < t0:
                    leave = None
            avail = leave - arrive if arrive is not None and leave is not None else None
            if arrive is None:
                status = "unreachable"
            elif leave is None:
                status = "no_return"
            else:
                status = "ok" if avail >= o.min_stay_s else "no_window"
            outj = retj = None
            if o.include_journeys:
                # summaries, not routes: depart/arrive and the number of rides (what the shortlist uses); real legs come from earliest/latest
                if arrive is not None:
                    outj = Journey(t0, arrive, (), ro[1], 0, c, tuple(c.warnings))
                if leave is not None:
                    retj = Journey(leave, deadline, (), rb[1], 0, c, tuple(c.warnings))
            out.append(Window(p[0], p[1], p[2], arrive, leave, avail, status, outj, retj))
        return WindowResult({"id": origin[0], "lat": origin[1], "lon": origin[2]}, d.isoformat(), t0, deadline,
                            tuple(out), c, tuple(c.warnings))

    def stop_windows(self, *a, **kw):
        raise BadInput("stop_windows is not supported by the MOTIS engine")
