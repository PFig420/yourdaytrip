"""MotisEngine mapping on hand-made MOTIS answers: times, ids, the one-minute offset, the transfer buffer, window statuses, coverage."""
import datetime as dt
import zipfile

import pytest

import reach
from reach.calendar import local_instant
from reach.engine import BadInput, CoverageError
from reach.motis import MotisEngine, MotisHttpError, decode_polyline
from reach.motis_fixtures import fake_feed_zip

REGION = reach.load_region("nl")
STOPS = {"1": ("Alpha", 52.0, 4.0), "2": ("Beta", 52.1, 4.1), "3": ("Gamma", 52.2, 4.2), "stoparea:9": ("Area", 52.3, 4.3)}
O = ("home", 52.0001, 4.0001)
T = ("target", 52.2001, 4.2001)
D = dt.date(2026, 10, 31)       # CET (UTC+1) after the clock change on 25 Oct


def z(hhmm):
    """UTC epoch of local Amsterdam wall time hhmm on D."""
    from reach.calendar import use_tz
    with use_tz(REGION.tz):
        return local_instant(D, hhmm)


def iso(hhmm):
    return dt.datetime.fromtimestamp(z(hhmm), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def place(name, sid=None, lat=52.0, lon=4.0):
    p = {"name": name, "lat": lat, "lon": lon}
    if sid:
        p["stopId"] = "gtfs-nl_" + sid
    return p


def walk(a, b, start, end, dur, metres, frm=None, to=None):
    return {"mode": "WALK", "from": frm or place(a), "to": to or place(b), "startTime": iso(start), "endTime": iso(end),
            "duration": dur, "distance": metres}


def ride(frm, to, start, end, trip="20261031_10:00_gtfs-nl_555", route="gtfs-nl_77", short="IC", rtype=2):
    return {"mode": "REGIONAL_RAIL", "from": place(frm[0], frm[1]), "to": place(to[0], to[1]), "startTime": iso(start),
            "endTime": iso(end), "duration": 0, "tripId": trip, "routeId": route, "routeShortName": short, "routeType": rtype,
            "routeLongName": "Alpha <-> Gamma", "headsign": "Gamma", "intermediateStops": [place("Beta", "2")]}


def itin(legs):
    return {"startTime": legs[0]["startTime"], "endTime": legs[-1]["endTime"], "transfers": 0, "legs": legs}


class Fake:
    """Answers every call with the next canned answer (or by path) and keeps the requests."""
    url = "fake"

    def __init__(self, **by_path):
        self.by_path, self.calls = by_path, []

    def get(self, path, params):
        self.calls.append((path, dict(params)))
        a = self.by_path[path]
        if isinstance(a, Exception):
            raise a
        return a(params) if callable(a) else a


@pytest.fixture()
def feed(tmp_path):
    return fake_feed_zip(tmp_path / "gtfs-nl.zip", STOPS)


def engine(feed, **by_path):
    tr = Fake(**by_path)
    return MotisEngine(REGION, transport=tr, feed_path=feed), tr


def plan(*itins, direct=()):
    return {"/api/v6/plan": {"itineraries": list(itins), "direct": list(direct)}}


# ---- earliest / latest ---------------------------------------------------------------------------------------------------
def test_earliest_maps_times_ids_and_names(feed):
    legs = [walk("START", "Alpha", "10:00", "10:03", 180, 200, to=place("Alpha", "1")), ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40"),
            walk("Gamma", "END", "10:40", "10:44", 240, 300, frm=place("Gamma", "3"))]
    e, tr = engine(feed, **plan(itin(legs)))
    j = e.earliest(O, D, "10:00", T)
    w0, r, w1 = j.legs
    assert (j.depart, j.arrive, j.rides, j.walk_s) == (z("10:00"), z("10:44"), 1, 420)
    assert (w0.from_, w0.from_id, w0.to_id, w0.metres, w0.seconds) == ("home", "home", "nl:1", 200, 180)
    assert (r.feed, r.mode, r.trip_id, r.route_id, r.route_short) == ("nl", "rail", "nl:555", "nl:77", "IC")
    assert (r.board_stop_id, r.alight_stop_id, r.board_time, r.alight_time) == ("nl:1", "nl:3", z("10:05"), z("10:40"))
    assert (w1.to, w1.to_id, w1.from_id) == ("target", "target", "nl:3")
    assert r.geometry is None and e.leg_geometry("ride", "nl:555", "nl:1", "nl:3") is None


def test_the_query_is_made_two_minutes_early_and_in_utc(feed):
    e, tr = engine(feed, **plan(itin([ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40")])))
    e.earliest(("nl:1", 52.0, 4.0), D, "10:05", T)
    path, p = tr.calls[0]
    assert path == "/api/v6/plan" and p["time"] == iso("10:03") and p["arriveBy"] == "false"
    assert p["fromPlace"] == "gtfs-nl_1"          # a stop id from one answer works as an origin in the next
    assert p["toPlace"] == "52.200100,4.200100"
    assert p["maxPreTransitTime"] == 1300 and p["maxDirectTime"] == 1300     # 1200 m x 1.3 / 1.2 m/s
    e.latest(O, D, T, "21:00")
    assert tr.calls[1][1]["time"] == iso("21:02") and tr.calls[1][1]["arriveBy"] == "true"


def test_a_vehicle_leaving_at_the_query_minute_is_caught_but_one_before_it_is_not(feed):
    # MOTIS started the 60 s walk at 10:03 (two minutes early); the train leaves at 10:05 = leave_after: ok. One at 10:04 is not.
    ok = itin([walk("START", "Alpha", "10:03", "10:04", 60, 10, to=place("Alpha", "1")), ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40")])
    early = itin([walk("START", "Alpha", "10:02", "10:03", 60, 10, to=place("Alpha", "1")), ride(("Alpha", "1"), ("Gamma", "3"), "10:04", "10:30")])
    e, _ = engine(feed, **plan(early, ok))
    j = e.earliest(O, D, "10:05", T)
    assert (j.depart, j.arrive) == (z("10:05"), z("10:40"))        # the 10:04 train is dropped; the tiny first walk (10 m) is not a walk
    assert [l.type for l in j.legs] == ["ride"]


def test_a_real_first_walk_is_shifted_to_leave_after(feed):
    legs = [walk("START", "Alpha", "10:03", "10:08", 300, 360, to=place("Alpha", "1")), ride(("Alpha", "1"), ("Gamma", "3"), "10:12", "10:40")]
    e, _ = engine(feed, **plan(itin(legs)))
    j = e.earliest(O, D, "10:05", T)
    assert (j.legs[0].depart, j.legs[0].arrive, j.depart) == (z("10:05"), z("10:10"), z("10:05"))
    e2, _ = engine(feed, **plan(itin([walk("START", "Alpha", "10:03", "10:08", 300, 360, to=place("Alpha", "1")),
                                      ride(("Alpha", "1"), ("Gamma", "3"), "10:09", "10:40")])))
    assert e2.earliest(O, D, "10:05", T) is None                  # shifting the walk to 10:05 would miss the 10:09 train


def test_earliest_picks_the_earliest_arrival_then_fewer_rides(feed):
    a = itin([ride(("Alpha", "1"), ("Gamma", "3"), "10:10", "11:00")])
    b = itin([ride(("Alpha", "1"), ("Beta", "2"), "10:05", "10:20", trip="20261031_10:05_gtfs-nl_1"),
              ride(("Beta", "2"), ("Gamma", "3"), "10:30", "10:50", trip="20261031_10:30_gtfs-nl_2")])
    e, _ = engine(feed, **plan(a, b))
    j = e.earliest(("nl:1", 52.0, 4.0), D, "10:00", ("nl:3", 52.2, 4.2))
    assert j.arrive == z("10:50") and j.rides == 2 and [l.trip_id for l in j.legs] == ["nl:1", "nl:2"]


def test_latest_picks_the_latest_departure_and_ends_by_the_deadline(feed):
    late = itin([ride(("Alpha", "1"), ("Gamma", "3"), "20:00", "20:50")])
    later = itin([ride(("Alpha", "1"), ("Gamma", "3"), "20:10", "21:01")])      # MOTIS was asked until 21:02; this one ends after 21:00
    e, tr = engine(feed, **plan(late, later))
    j = e.latest(("nl:1", 52.0, 4.0), D, ("nl:3", 52.2, 4.2), "21:00")
    assert (j.depart, j.arrive) == (z("20:00"), z("20:50"))


def test_transfer_buffer_drops_a_change_that_is_too_short(feed):
    tight = itin([ride(("Alpha", "1"), ("Beta", "2"), "10:00", "10:20", trip="20261031_10:00_gtfs-nl_1"),
                  ride(("Beta", "2"), ("Gamma", "3"), "10:21", "10:50", trip="20261031_10:21_gtfs-nl_2")])     # 60 s < 120 s
    walky = itin([ride(("Alpha", "1"), ("Beta", "2"), "10:00", "10:20", trip="20261031_10:00_gtfs-nl_1"),
                  walk("Beta", "Beta", "10:20", "10:23", 180, 200, frm=place("Beta", "2"), to=place("Beta", "2")),
                  ride(("Beta", "2"), ("Gamma", "3"), "10:24", "10:50", trip="20261031_10:24_gtfs-nl_2")])     # walk 180 s + 120 s > 240 s
    fine = itin([ride(("Alpha", "1"), ("Beta", "2"), "10:00", "10:20", trip="20261031_10:00_gtfs-nl_1"),
                 ride(("Beta", "2"), ("Gamma", "3"), "10:22", "10:55", trip="20261031_10:22_gtfs-nl_2")])      # exactly 120 s
    for first in (tight, walky):
        e, _ = engine(feed, **plan(first, fine))
        assert e.earliest(("nl:1", 52.0, 4.0), D, "10:00", ("nl:3", 52.2, 4.2)).arrive == z("10:55")
    e, _ = engine(feed, **plan(tight))
    assert e.earliest(("nl:1", 52.0, 4.0), D, "10:00", ("nl:3", 52.2, 4.2)) is None
    e, _ = engine(feed, **plan(tight))
    assert e.earliest(("nl:1", 52.0, 4.0), D, "10:00", ("nl:3", 52.2, 4.2), transfer_buffer_s=60).arrive == z("10:50")


def test_options(feed):
    e, tr = engine(feed, **plan(itin([ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40")])))
    with pytest.raises(BadInput):
        e.earliest(O, D, "10:00", T, nonsense=1)
    with pytest.raises(BadInput):
        e.earliest(O, D, "10:00", T, max_walk_m=5000)
    with pytest.raises(BadInput):
        e.earliest(O, D, "25:00", T)
    e.earliest(O, D, "10:00", T, exclude_route_types=[1, 3], max_walk_m=2000, transfer_buffer_s=300)
    p = tr.calls[-1][1]
    assert p["transitModes"] == "FERRY,RAIL,TRAM" and p["maxPreTransitTime"] == 2167 and p["additionalTransferTime"] == 3
    e2, _ = engine(feed, **plan(itin([ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40", route="gtfs-nl_77")])))
    assert e2.earliest(O, D, "10:00", T, exclude_routes=["nl:77"]) is None
    with pytest.raises(CoverageError):
        e.earliest(O, dt.date(2027, 3, 1), "10:00", T, strict_coverage=True)


def test_a_date_outside_the_timetable_is_no_journey_and_a_warning(feed):
    err = MotisHttpError(400, "query time 2027-03-31 07:58 is outside of loaded timetable window [2026-10-28 00:00, 2026-12-13 00:00[")
    e, _ = engine(feed, **{"/api/v6/plan": err})
    assert e.earliest(O, dt.date(2027, 3, 31), "09:00", T) is None
    assert "No Dutch public transport data after 2026-12-12" in e.coverage(dt.date(2027, 3, 31)).warnings[0]


def test_geometry_is_kept_for_the_map(feed):
    leg = ride(("Alpha", "1"), ("Gamma", "3"), "10:05", "10:40")
    leg["legGeometry"] = {"points": "_p~iF~ps|U_ulLnnqC_mqNvxq`@", "precision": 5, "length": 3}
    e, _ = engine(feed, **plan(itin([leg])))
    j = e.earliest(("nl:1", 52.0, 4.0), D, "10:00", ("nl:3", 52.2, 4.2))
    g = e.leg_geometry("ride", "nl:555", "nl:1", "nl:3")
    assert g["coords"] == [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]] and g["stops"] == ["nl:1", "nl:2", "nl:3"]
    assert j.legs[0].to_json()["geometry"]["coords"][0] == [-120.2, 38.5]
    assert "geometry" not in reach.WalkLeg("walk", "a", "b", 1, 1, 0, 1).to_json()      # Aveiro's JSON is unchanged


def test_decode_polyline():
    assert decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5) == [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]


# ---- windows -------------------------------------------------------------------------------------------------------------
def one_to_many(out, back):
    def answer(params):
        return out if params["arriveBy"] == "false" else back
    return {"/api/experimental/one-to-many-intermodal": answer}


def test_windows_arrive_and_leave_from_durations_and_statuses(feed):
    P = [("a", 52.01, 4.01), ("b", 52.02, 4.02), ("c", 52.03, 4.03), ("d", 52.04, 4.04), ("e", 52.05, 4.05)]
    out = {"transit_durations": [[{"duration": 3600, "transfers": 1}, {"duration": 3000, "transfers": 2}], [], [{"duration": 1800, "transfers": 0}],
                                 [{"duration": 600, "transfers": 0}], [{"duration": 30600, "transfers": 0}]],
           "street_durations": [{}, {}, {}, {"duration": 400}, {}]}
    back = {"transit_durations": [[{"duration": 4000, "transfers": 0}], [{"duration": 900, "transfers": 0}], [], [{"duration": 500, "transfers": 1}],
                                  [{"duration": 100, "transfers": 0}]],
            "street_durations": [{}, {}, {}, {}, {}]}
    e, tr = engine(feed, **one_to_many(out, back))
    wr = e.windows(O, D, "09:00", "18:00", P, include_journeys=True, min_stay_s=3600)
    w = {x.id: x for x in wr.windows}
    # outward is asked 2 minutes early: arrive = 08:58 + duration; the fastest Pareto point counts (3000 s, 2 changes -> 3 rides)
    assert w["a"].arrive == z("08:58") + 3000 and w["a"].outbound.rides == 3
    assert w["a"].leave == z("18:02") - 4000 and w["a"].status == "ok" and w["a"].available_s == w["a"].leave - w["a"].arrive
    assert w["b"].status == "unreachable" and w["b"].arrive is None
    assert w["c"].status == "no_return" and w["c"].arrive == z("08:58") + 1800
    assert w["d"].arrive == z("09:00") + 400 and w["d"].outbound.rides == 0         # a walk beats the train; it starts at leave_after
    assert w["e"].arrive == z("08:58") + 30600 and w["e"].status == "no_window"     # 32 minutes on the ground, less than min_stay_s
    assert w["e"].leave == z("18:00")                                                # leave is capped at back_by
    assert w["a"].outbound.arrive == w["a"].arrive and w["a"].return_.depart == w["a"].leave
    assert [c[1]["arriveBy"] for c in tr.calls] == ["false", "true"]
    assert tr.calls[0][1]["one"] == "52.000100;4.000100" and tr.calls[0][1]["many"].startswith("52.010000;4.010000,")
    assert tr.calls[0][1]["maxTravelTime"] == 542


def test_windows_chunk_long_lists_and_reject_a_reversed_day(feed):
    pts = [(f"p{i}", 52.0 + i * 1e-4, 4.0) for i in range(250)]
    none = {"transit_durations": [[] for _ in range(130)], "street_durations": [{} for _ in range(130)]}
    calls = []

    def answer(params):
        n = len(params["many"].split(","))
        calls.append(n)
        return {"transit_durations": [[] for _ in range(n)], "street_durations": [{} for _ in range(n)]}
    e, _ = engine(feed, **{"/api/experimental/one-to-many-intermodal": answer})
    wr = e.windows(O, D, "09:00", "18:00", pts)
    assert calls == [120, 120, 10, 120, 120, 10] and len(wr.windows) == 250 and {x.status for x in wr.windows} == {"unreachable"}
    with pytest.raises(BadInput):
        e.windows(O, D, "18:00", "09:00", pts)


# ---- walking, feed facts -------------------------------------------------------------------------------------------------
def test_walk_seconds_uses_street_routing_and_caches(feed):
    e, tr = engine(feed, **{"/api/v1/one-to-many": lambda p: [{"duration": 773.4}, {}]})
    assert e.walk_seconds_many((52.0, 4.0), [(52.01, 4.0), (60.0, 9.0)]) == [773, None]
    assert e.walk_seconds((52.0, 4.0), (52.01, 4.0)) == 773 and len(tr.calls) == 1
    p = tr.calls[0][1]
    assert p["mode"] == "WALK" and p["one"] == "52.000000;4.000000" and p["many"] == "52.010000;4.000000,60.000000;9.000000"


def test_feed_facts_and_coverage_come_from_a_tiny_feed(feed):
    e, _ = engine(feed)
    f = e.feeds[0]
    assert (f.id, len(f.stops), f.first_date, f.last_date) == ("nl", 4, "20261028", "20261212")
    assert f.stops["nl:stoparea:9"][0] == "Area" and len(f.sha256) == 64 and f.routes == {} and f.trips == {}
    assert e.coverage(D).missing_feeds == () and e.coverage(dt.date(2026, 12, 13)).missing_feeds == ("nl",)
    h = e.health()
    assert h["feeds"][0]["feed_info"]["feed_version"] == "fixture" and h["engine"] == "motis"
    assert e.net._within(52.0, 4.0, 500) == [(0, pytest.approx(0, abs=1))]


def test_feed_without_feed_info_uses_calendar_dates(tmp_path):
    p = tmp_path / "f.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\n1,A,52,4\n")
        zf.writestr("calendar_dates.txt", "service_id,date,exception_type\nS,20261101,1\nS,20261120,1\nS,20261105,2\n")
    e = MotisEngine(REGION, transport=Fake(), feed_path=str(p))
    assert (e.feeds[0].first_date, e.feeds[0].last_date) == ("20261101", "20261120")


def test_stop_ids_map_back_and_forth(feed):
    e, _ = engine(feed)
    assert e._motis_id["nl:stoparea:9"] == "gtfs-nl_stoparea:9" and e._our_id["gtfs-nl_2"] == "nl:2"
    assert e._strip("20261031_09:06_gtfs-nl_389504342") == "nl:389504342" and e._strip("gtfs-nl_139876") == "nl:139876"
    assert e.stop_point("nl:2") == ("nl:2", 52.1, 4.1)
