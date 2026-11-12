"""Dutch config and the museumkaart / diet fields (NL2-DutchPlaces.md)."""
import datetime as dt
from pathlib import Path

from conftest import PLACES
from places.config import cache_for, load_config
from places.holidays import Holidays
from places.model import dumps, read_place
from places.validate import check_place, validate

D = dt.date
NL = PLACES / "config-nl"
NL_DATA = PLACES / "data-nl"


def _place(**kw):
    from places.model import from_dict
    d = {"id": "x", "name": "X", "kind": "sight", "category": "museum", "tags": ["art"], "municipality": "Leiden",
         "lat": 52.16, "lon": 4.49, "hours": "Tu-Su 10:00-17:00", "weather": "indoor", "visit_min": 30,
         "visit_typical": 60, "price": "€", "description": "A museum.", "priority": 2,
         "provenance": {"status": "draft"}}
    d.update(kw)
    return from_dict(d)


def test_dutch_holidays():
    h = Holidays.load(NL / "holidays.toml")
    assert h.country == "nl"
    assert h.is_holiday(D(2026, 4, 27), "Leiden")             # King's Day (Monday)
    assert h.is_holiday(D(2025, 4, 26), "Utrecht")            # the 27th is a Sunday
    assert h.is_holiday(D(2026, 5, 14))                       # Ascension
    assert h.is_holiday(D(2026, 12, 26))
    assert not h.is_holiday(D(2026, 4, 25)) and not h.is_holiday(D(2026, 8, 15))   # Portuguese days
    assert Holidays.load(PLACES / "config" / "holidays.toml").country == "pt"


def test_dutch_config():
    cfg = load_config(NL)
    assert cfg.timezone == "Europe/Amsterdam" and cfg.meals["lunch"] == "11:30-14:30"
    assert load_config().timezone == "Europe/Lisbon"
    assert cache_for(PLACES / "data-nl") == PLACES / "cache-nl" and cache_for(PLACES / "data") == PLACES / "cache"


def test_museumkaart_and_diet_fields():
    cfg = load_config(NL)
    assert check_place(_place(museumkaart=True), cfg) == []
    assert any("museumkaart" in m for m in check_place(_place(kind="food", category="cafe", museumkaart=True,
                                                               meals=["lunch"]), cfg))
    assert any("diet" in m for m in check_place(_place(diet=["vegan"]), cfg))
    f = _place(kind="food", category="cafe", tags=[], cuisine=["cafe"], meals=["lunch"], diet=["vegan", "halal"])
    assert check_place(f, cfg) == []
    assert any("diet 'keto'" in m for m in check_place(_place(kind="food", category="cafe", diet=["keto"]), cfg))


def test_new_fields_round_trip(tmp_path):
    for p in (_place(museumkaart=False), _place(kind="food", category="cafe", tags=[], cuisine=["cafe"],
                                                meals=["lunch"], diet=["vegetarian"])):
        f = tmp_path / "x.toml"
        f.write_text(dumps(p), encoding="utf-8")
        assert read_place(f) == p
    assert "museumkaart" not in dumps(_place())               # Aveiro-style records render unchanged


def test_dutch_dataset_validates():
    rep = validate(NL_DATA, NL)
    assert rep.errors == []


def _confirmed(src, website="https://www.rmo.nl/", drafted_by="agent"):
    return _place(website=website, provenance={"status": "confirmed", "checked": D(2026, 10, 29),
                                               "hours_source": src, "drafted_by": drafted_by})


def test_confirming_needs_the_venue_site_in_nl():
    nl = load_config(NL)
    assert not check_place(_confirmed("https://www.rmo.nl/en/visit/"), nl)
    assert not check_place(_confirmed("https://tickets.rmo.nl/"), nl)                     # a subdomain counts
    assert not check_place(_confirmed("https://www.leiden.nl/markt", website=""), nl)    # an official host
    assert not check_place(_confirmed("https://www.openstreetmap.org/node/1", drafted_by="pedro"), nl)
    for src, site in [("https://www.openstreetmap.org/node/1", "https://www.rmo.nl/"),
                      ("https://www.museum.nl/nl/rmo", "https://www.rmo.nl/"),
                      ("https://www.openstreetmap.org/node/1", ""), ("", "https://www.rmo.nl/")]:
        errs = check_place(_confirmed(src, website=site), nl)
        assert any(e.startswith("confirmed but") and "hours" in e for e in errs), (src, site, errs)


def test_venue_rule_is_off_in_aveiro():
    assert not check_place(_place(municipality="Aveiro", lat=40.64, lon=-8.65, website="https://x.pt",
                                  provenance={"status": "confirmed", "checked": D(2026, 10, 29),
                                              "hours_source": "https://www.openstreetmap.org/node/1"}),
                           load_config(PLACES / "config"))


def test_nl_data_flags_unchecked_hours():
    rep = validate(NL_DATA, NL)
    assert not rep.errors
    flagged = {pid for pid, msg in rep.warnings if msg.startswith("provisional") or msg.endswith("check before confirming")}
    assert "brasserie-dichtbij-amersfoort" in flagged                                   # hours from OSM
    assert "pieterskerk-leiden" not in flagged                                          # from pieterskerk.com


def _venue_draft(tmp_path, pid, hours="Tu-Su 10:00-17:00", src="https://www.rmo.nl/visit", osm="node/1"):
    from places.model import write_place
    p = _place(id=pid, website="https://www.rmo.nl/", osm=osm, hours=hours,
               provenance={"status": "draft", "checked": D(2026, 10, 29), "hours_source": src})
    (tmp_path / "data-nl" / "places").mkdir(parents=True, exist_ok=True)
    write_place(p, tmp_path / "data-nl" / "places")


def test_same_hours_compares_times_not_text():
    from places.osmcheck import same_hours
    nl, start = load_config(NL), D(2026, 11, 1)
    assert same_hours("Tu-Su 10:00-17:00", "Tu,We,Th,Fr,Sa,Su 10:00-17:00", nl, "Leiden", start)
    assert not same_hours("Tu-Su 10:00-17:00", "Tu-Su 10:00-18:00", nl, "Leiden", start)
    assert not same_hours("Tu-Su 10:00-17:00", "Tu-Su 10:00-17:00; PH off", nl, "Leiden", start)  # Christmas
    assert not same_hours("Tu-Su 10:00-17:00", "not hours", nl, "Leiden", start)


def test_review_auto_confirms_when_venue_and_osm_agree(tmp_path):
    import csv, json
    from places.osmcheck import confirm_agreed, fetch_osm_hours
    from places.review import write_review
    _venue_draft(tmp_path, "same-leiden", osm="node/1")
    _venue_draft(tmp_path, "differs-leiden", osm="node/2")
    _venue_draft(tmp_path, "osm-only-leiden", src="https://www.openstreetmap.org/node/3", osm="node/3")
    _venue_draft(tmp_path, "no-osm-hours-leiden", osm="node/4")
    calls = []

    def get(url):
        calls.append(url)
        return {"elements": [{"type": "node", "id": 1, "tags": {"opening_hours": "Tu,We,Th,Fr,Sa,Su 10:00-17:00"}},
                             {"type": "node", "id": 2, "tags": {"opening_hours": "Tu-Su 11:00-17:00"}},
                             {"type": "node", "id": 3, "tags": {"opening_hours": "Tu-Su 10:00-17:00"}},
                             {"type": "node", "id": 4, "tags": {}}]}

    data = tmp_path / "data-nl"
    fetch_osm_hours(data, get=get)
    assert len(calls) == 1 and json.loads((tmp_path / "cache-nl" / "osm_hours.json").read_text())["hours"]["node/4"] == ""
    assert confirm_agreed(data, NL, today=D(2026, 11, 1)) == ["same-leiden"]
    p = read_place(data / "places" / "same-leiden.toml")
    assert p.status == "confirmed" and p.provenance.status_reason.startswith("auto 2026-11-01")
    write_review(data, tmp_path / "r.csv", config_dir=NL)
    with open(tmp_path / "r.csv", encoding="utf-8-sig") as f:
        ids = {r["id"] for r in csv.DictReader(f)}
    assert ids == {"differs-leiden", "osm-only-leiden", "no-osm-hours-leiden"}
    assert confirm_agreed(data, NL, today=D(2026, 11, 1)) == []                     # already confirmed


def test_no_auto_confirm_in_aveiro(tmp_path):
    from places.osmcheck import agrees
    p = _place(municipality="Aveiro", website="https://www.rmo.nl/", osm="node/1",
               provenance={"status": "draft", "hours_source": "https://www.rmo.nl/"})
    assert not agrees(p, {"node/1": p.hours}, load_config(PLACES / "config"), D(2026, 11, 1))


def test_osm_spellings_are_normalised():
    from places.osmcheck import normalise_osm, same_hours
    assert normalise_osm("Mo-Th 13:00-02:00, Fr 13:00-03:00") == "Mo-Th 13:00-02:00; Fr 13:00-03:00"
    assert normalise_osm("Th 11:00-17:00, 19:00-21:30") == "Th 11:00-17:00,19:00-21:30"
    assert normalise_osm("Tu-Su 10:00-17:00; Jan 01,Apr 27,Dec 25 off") == \
        "Tu-Su 10:00-17:00; Jan 01 off; Apr 27 off; Dec 25 off"
    assert same_hours("Tu-Su 10:00-17:00; Jan 01 off; Apr 27 off; Dec 25 off",
                      "Tu-Su 10:00-17:00; Jan 01,Apr 27,Dec 25 off", load_config(NL), "Leiden", D(2026, 11, 1))


def test_confirm_provisional_marks_unchecked_hours(tmp_path):
    from places.osmcheck import confirm_provisional
    _venue_draft(tmp_path, "venue-leiden")
    _venue_draft(tmp_path, "osm-leiden", src="https://www.openstreetmap.org/node/3")
    _venue_draft(tmp_path, "no-hours-leiden", hours="")
    data = tmp_path / "data-nl"
    assert confirm_provisional(data, NL, today=D(2026, 10, 29)) == ["osm-leiden", "venue-leiden"]
    osm, venue = (read_place(data / "places" / f"{i}.toml") for i in ("osm-leiden", "venue-leiden"))
    assert osm.status == "confirmed" and osm.provenance.status_reason.startswith("provisional 2026-10-29")
    assert venue.provenance.status_reason.startswith("venue hours")
    assert read_place(data / "places" / "no-hours-leiden.toml").status == "draft"
    rep = validate(data, NL)
    assert not rep.errors
    assert ("osm-leiden", "provisional: hours not checked on the venue's own site") in rep.warnings
    assert not any(m.startswith("provisional") for i, m in rep.warnings if i == "venue-leiden")
