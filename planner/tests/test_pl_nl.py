"""Regions (NL1-RegionsAndMotis.md): Aveiro loaded by name equals the default; a Dutch plan from fixture places and recorded MOTIS answers."""
import datetime as dt

import pytest

import planner
import reach
from conftest import ROOT, FakeClient, request
from reach.calendar import current_tz
from reach.motis import MotisEngine
from reach.motis_fixtures import ReplayTransport, fake_feed_zip

from nl_e2e import FIXTURE, ORIGIN, PLACES, REQUEST
from planner import mapview
from planner.models import PlanRequest, origins


def test_aveiro_by_name_gives_the_same_plan_as_the_default(pl):
    explicit = planner.load(config=str(ROOT / "planner/config.toml"), client=FakeClient([]), region="aveiro")
    assert explicit.region.id == "aveiro" and explicit.engine.region.timezone == "Europe/Lisbon"
    assert len(explicit.lib.places) == len(pl.lib.places) and explicit.lib.cfg.holidays.country == "pt"
    req = request()
    a, b = pl.plans(req, n=2, seed=3), explicit.plans(req, n=2, seed=3)
    assert [p.to_json()["timeline"] for p in a] == [p.to_json()["timeline"] for p in b]
    assert a[0].disclaimers == b[0].disclaimers and len(a[0].disclaimers) == 3
    assert list(explicit.origins) == ["porto-campanha", "porto-sao-bento", "aveiro-station"]


def test_regions_are_listed_and_unknown_ones_fail():
    assert reach.load_region("nl").timezone == "Europe/Amsterdam" and reach.load_region("nl").engine["kind"] == "motis"
    with pytest.raises(reach.RegionError):
        reach.load_region("atlantis")
    assert [o["id"] for o in reach.load_region("nl").origins][0] == "amsterdam-centraal"


@pytest.fixture(scope="module")
def nl(tmp_path_factory):
    tr = ReplayTransport(FIXTURE)
    feed = fake_feed_zip(tmp_path_factory.mktemp("feed") / "gtfs-nl.zip", tr.stops)
    region = reach.load_region("nl")
    eng = MotisEngine(region, transport=tr, feed_path=feed)
    eng.region = region
    return planner.load(engine=eng, region="nl", places_data=str(PLACES), places_config=str(PLACES / "config"),
                        config=str(ROOT / "planner/config.toml"))


def test_dutch_plan_from_fixture_places(nl):
    req = PlanRequest(origin=origins("nl")[ORIGIN], **REQUEST)
    before = current_tz()
    plans = nl.plans(req, n=3, seed=0)
    assert current_tz() is before                       # the region's zone was scoped to the call, nothing global changed
    ok = [p for p in plans if p.status == "ok"]
    assert ok and ok[0].source == "generated"
    p = ok[0]
    assert all(e.start[-6:] == "+01:00" for e in p.timeline if e.type == "visit")       # Europe/Amsterdam on 31 Oct (CET)
    assert p.timeline[0].type in ("wait", "walk", "ride") and p.home_by.startswith("2026-10-31T") and p.home_by[-6:] == "+01:00"
    visits = [e for e in p.timeline if e.type == "visit"]
    assert len(visits) >= 2 and all(v.place_id.startswith("fx-") for v in visits)
    rides = [e for e in p.timeline if e.type == "ride"]
    assert rides[0].board_stop == "Amsterdam Centraal" and rides[0].alight_stop == "Leiden Centraal" and rides[0].feed == "nl"
    assert rides[0].board_time[11:16] >= "09:00" and rides[-1].alight_time[11:16] <= "19:00"
    assert any("OVapi" in d for d in p.disclaimers) and len(p.disclaimers) == 4
    assert p.last_safe_return is not None


def test_dutch_map_follows_the_engine_geometry(nl):
    req = PlanRequest(origin=origins("nl")[ORIGIN], **REQUEST)
    p = nl.plans(req, n=1, seed=0)[0]
    m = mapview.build(p, nl.engine, nl.lib)
    kinds = [f["properties"]["kind"] for f in m["features"]]
    assert "ride" in kinds and "walk" in kinds and "visit" in kinds
    ride = next(f for f in m["features"] if f["properties"]["kind"] == "ride")
    assert ride["properties"]["path"] == "osm" and len(ride["geometry"]["coordinates"]) > 50       # MOTIS's shape, not stop to stop
    assert not [w for w in m["properties"]["warnings"] if "paths" in w or "cache" in w]
    walks = [f for f in m["features"] if f["properties"]["kind"] == "walk"]
    assert walks and all(f["properties"]["path"] == "osm" for f in walks)
