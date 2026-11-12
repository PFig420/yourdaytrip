"""Venue site versus OpenStreetMap (Pedro, 2026-10-29): when the hours taken from the venue's own site and OSM's
opening_hours give the same times on every day of the coming year, the record is confirmed without a review row."""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.request
from pathlib import Path

from .config import Config, cache_for, load_config
from .hours import HoursError, parse
from .model import Place, read_place, write_place
from .validate import _host, check_place, venue_hours_problem

API = "https://api.openstreetmap.org/api/0.6"
AGENT = "YourDayTrip places check (github.com/KR7)"
DAYS = 366
CACHE_FILE = "osm_hours.json"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def fetch_osm_hours(data_dir, get=_get) -> dict:
    """opening_hours for every record's `osm` element, one API call per element type, saved in the cache.
    Missing tag -> ""; element gone -> absent."""
    places = [read_place(f) for f in sorted((Path(data_dir) / "places").glob("*.toml"))]
    by_type: dict[str, list[str]] = {}
    for p in places:
        if "/" in p.osm:
            t, i = p.osm.split("/", 1)
            by_type.setdefault(t, []).append(i)
    found = {}
    for t, ids in by_type.items():
        for k in range(0, len(ids), 100):
            chunk = ",".join(ids[k:k + 100])
            for el in get(f"{API}/{t}s.json?{t}s={chunk}")["elements"]:
                found[f"{el['type']}/{el['id']}"] = el.get("tags", {}).get("opening_hours", "")
    out = {"fetched": dt.date.today().isoformat(), "hours": found}
    path = cache_for(data_dir) / CACHE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    return out


def load_osm_hours(data_dir) -> dict:
    path = cache_for(data_dir) / CACHE_FILE
    return json.loads(path.read_text(encoding="utf-8"))["hours"] if path.exists() else {}


_DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b"
_DATE = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d\d"


def normalise_osm(s: str) -> str:
    """OSM opening_hours spellings the hours parser doesn't take: ', ' between rules, 'closed',
    date lists ('Jan 01,Apr 27 off'), and a space after a comma between times."""
    s = re.sub(r"\bclosed\b", "off", s.strip())
    s = re.sub(rf",\s+(?={_DAY})", "; ", s)
    s = re.sub(r",\s+(?=\d)", ",", s)

    def split_dates(m):
        dates, rest = m.group(1).split(","), m.group(2)
        return "; ".join(f"{d.strip()} {rest}" for d in dates)
    return re.sub(rf"({_DATE}(?:,{_DATE})+) ([^;]+)", split_dates, s)


def same_hours(a: str, b: str, cfg: Config, municipality: str, start: dt.date, days: int = DAYS) -> bool:
    """True when both rules give the same open intervals on every day from start (holidays included)."""
    try:
        ha, hb = parse(a), parse(normalise_osm(b))
    except HoursError:
        return False
    hol = set()
    for y in range(start.year, (start + dt.timedelta(days=days)).year + 1):
        hol |= cfg.holidays.for_year(y, municipality)
    for k in range(days):
        d = start + dt.timedelta(days=k)
        if ha.intervals(d, d in hol) != hb.intervals(d, d in hol):
            return False
    return True


def agrees(p: Place, osm_hours: dict, cfg: Config, today: dt.date) -> bool:
    """A draft whose hours come from the venue's own site (not a municipality or Pedro) and match OSM."""
    if p.status != "draft" or not p.hours.strip() or not p.website or not cfg.require_venue_hours:
        return False
    if venue_hours_problem(p, cfg) or p.provenance.drafted_by == "pedro":
        return False
    src, site = _host(p.provenance.hours_source), _host(p.website)
    if not (src == site or src.endswith("." + site)):
        return False
    osm = osm_hours.get(p.osm, "")
    return bool(osm.strip()) and same_hours(p.hours, osm, cfg, p.municipality, today)


def confirm_agreed(data_dir, config_dir=None, today=None) -> list[str]:
    """Confirm every draft that agrees with OSM and has no other errors; returns their ids."""
    cfg = load_config(config_dir)
    today = today or dt.date.today()
    osm = load_osm_hours(data_dir)
    done = []
    for f in sorted((Path(data_dir) / "places").glob("*.toml")):
        p = read_place(f)
        if not agrees(p, osm, cfg, today):
            continue
        p.provenance.status = "confirmed"
        p.provenance.status_reason = (f"auto {today}: hours on {_host(p.provenance.hours_source)} "
                                      f"match OpenStreetMap {p.osm} for the next {DAYS} days")
        if check_place(p, cfg, cache_for(data_dir)):
            continue
        write_place(p, f.parent)
        done.append(p.id)
    return done


def confirm_provisional(data_dir, config_dir=None, today=None) -> list[str]:
    """Pedro, 2026-10-29: confirm every draft that has hours and no other errors, marked `provisional` when its hours
    are not from the venue's own site, until a trust mechanic replaces manual review. Returns the ids confirmed."""
    cfg = load_config(config_dir)
    today = today or dt.date.today()
    done = []
    for f in sorted((Path(data_dir) / "places").glob("*.toml")):
        p = read_place(f)
        if p.status != "draft" or not p.hours.strip():
            continue
        why = venue_hours_problem(p, cfg)
        p.provenance.status = "confirmed"
        p.provenance.status_reason = (f"provisional {today}: {why}; confirmed unchecked until the trust mechanic"
                                      if why else f"venue hours {today}: from {_host(p.provenance.hours_source)}, not compared with OSM")
        if check_place(p, cfg, cache_for(data_dir)):
            continue
        write_place(p, f.parent)
        done.append(p.id)
    return done
