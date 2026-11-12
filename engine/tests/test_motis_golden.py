"""The Dutch golden journeys N1-N6 (NL1-RegionsAndMotis.md 4).

Each runs twice: against the recorded answers (always; engine/tests/fixtures/motis/golden.json.gz, written by record_motis.py) and
against a live MOTIS server (marked `motis`, skipped when none answers on the region's URL). The assertions are the same, so they
describe the journeys (rail between the right stations, in the right hours), not one day's train numbers."""
import datetime as dt
import time
import urllib.request
from pathlib import Path

import pytest

import reach
from reach.calendar import iso_local, use_tz
from reach.motis import HttpTransport, MotisEngine
from reach.motis_fixtures import ReplayTransport, fake_feed_zip

import golden_nl as g

FIXTURE = Path(__file__).parent / "fixtures" / "motis" / "golden.json.gz"
REGION = reach.load_region("nl")


def _server_up():
    try:
        urllib.request.urlopen(REGION.engine["url"] + "/api/v1/map/initial", timeout=2).read(1)
        return True
    except OSError:
        return False


@pytest.fixture(scope="module", params=["replay", pytest.param("live", marks=pytest.mark.motis)])
def run(request, tmp_path_factory):
    """-> (engine, results of N1-N6) for the recorded answers or the live server."""
    if request.param == "replay":
        tr = ReplayTransport(FIXTURE)
        feed = fake_feed_zip(tmp_path_factory.mktemp("feed") / "gtfs-nl.zip", tr.stops)
        eng = MotisEngine(REGION, transport=tr, feed_path=feed)
    else:
        if not _server_up():
            pytest.skip("no MOTIS server at " + REGION.engine["url"] + " (tools/motis-nl.sh serve)")
        eng = MotisEngine(REGION)
    t = time.perf_counter()
    res = g.run_all(eng)
    return eng, res, time.perf_counter() - t, request.param


def hm(eng, t):
    with use_tz(eng.tz):
        return iso_local(t)[11:16]


def rides(j):
    return [l for l in j.legs if l.type == "ride"]


def test_n1_amsterdam_leiden_saturday(run):
    eng, res, _, _ = run
    j = res["N1"]
    assert j is not None
    assert "09:00" <= hm(eng, j.depart) < "09:30"                 # leaves after 09:00, soon
    r = rides(j)
    assert r[0].board_stop == "Amsterdam Centraal" and r[-1].alight_stop == "Leiden Centraal"
    assert r[0].mode == "rail" and j.rides <= 2
    assert 30 * 60 <= j.arrive - j.depart <= 75 * 60              # Amsterdam-Leiden is about 35 minutes by train
    assert all(l.trip_id.startswith("nl:") and l.board_stop_id.startswith("nl:") for l in r)


def test_n2_amsterdam_utrecht_weekday(run):
    eng, res, _, _ = run
    j = res["N2"]
    r = rides(j)
    assert r[0].board_stop == "Amsterdam Centraal" and r[-1].alight_stop == "Utrecht Centraal"
    assert "09:00" <= hm(eng, j.depart) < "09:30" and j.arrive - j.depart <= 60 * 60


def test_n3_amsterdam_amersfoort(run):
    eng, res, _, _ = run
    j = res["N3"]
    r = rides(j)
    assert r[-1].alight_stop == "Amersfoort Centraal" and j.rides <= 2
    assert 40 * 60 <= j.arrive - j.depart <= 90 * 60


def test_n4_leiden_amsterdam_latest_by_21(run):
    eng, res, _, _ = run
    j = res["N4"]
    assert j is not None and hm(eng, j.arrive) <= "21:00"
    assert hm(eng, j.arrive) >= "20:30"                           # a late-evening service: the last arrival before 21:00 is close
    r = rides(j)
    assert r[0].board_stop == "Leiden Centraal" and r[-1].alight_stop in ("Amsterdam Centraal", "Amsterdam Zuid")


def test_n5_late_return_after_23(run):
    eng, res, _, _ = run
    j, jl = res["N5"], res["N5b"]
    assert j is not None and hm(eng, j.depart) >= "23:00"
    assert hm(eng, j.arrive) <= "23:59" or j.arrive - j.depart < 90 * 60
    assert jl is not None and jl.depart >= j.depart - 3600 and hm(eng, jl.arrive) <= "23:59"


def test_n6_windows_around_leiden_and_utrecht(run):
    eng, res, secs, mode = run
    wr = res["N6"]
    ok = [w for w in wr.windows if w.status == "ok"]
    assert len(wr.windows) == 20 and len(ok) >= 18                # a Saturday 09:00-20:00 reaches them all
    leiden = {w.id: w for w in wr.windows}
    assert 25 * 60 <= leiden["naturalis"].arrive - wr.leave_after <= 90 * 60
    assert all(w.outbound.rides >= 1 and w.return_.rides >= 1 for w in ok)
    assert all(w.available_s > 3 * 3600 for w in ok)
    if mode == "live":                                            # the brief: 20 points in under a second
        t = time.perf_counter()
        eng.windows(g.AMS, g.SATURDAY, "09:00", "20:00", g.POINTS, include_journeys=True)
        assert time.perf_counter() - t < 1.0
