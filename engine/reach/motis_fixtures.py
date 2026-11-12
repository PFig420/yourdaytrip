"""Record MOTIS answers as JSON fixtures and replay them offline (NL1-RegionsAndMotis.md 4).

`RecordingTransport(inner)` wraps a live transport and keeps every request with a trimmed answer (only what motis.py reads);
`save()` writes them, gzip-compressed when the path ends in .gz. `ReplayTransport(path)` answers the same requests from the file
and raises KeyError for a request nobody recorded, so a test never reaches for a server.
`fake_feed_zip()` writes the small stops.txt zip a MotisEngine needs, from the stops the recorded answers mention.
"""
from __future__ import annotations

import gzip
import json
import re
import zipfile
from pathlib import Path


def request_key(path: str, params: dict) -> str:
    return path + "?" + json.dumps({k: str(v) for k, v in params.items()}, sort_keys=True, separators=(",", ":"))


def _place(p):
    keep = {k: p[k] for k in ("name", "stopId", "lat", "lon") if k in p}
    return keep


def trim(path: str, answer):
    """Keep only the fields motis.py reads, so fixtures stay small."""
    if path != "/api/v6/plan":
        return answer

    def leg(l):
        out = {k: l[k] for k in ("mode", "startTime", "endTime", "duration", "distance", "headsign", "routeId", "routeType",
                                 "routeShortName", "routeLongName", "displayName", "tripId") if k in l}
        out["from"], out["to"] = _place(l["from"]), _place(l["to"])
        if l.get("intermediateStops"):
            out["intermediateStops"] = [_place(s) for s in l["intermediateStops"]]
        if l.get("legGeometry"):
            out["legGeometry"] = l["legGeometry"]
        return out

    def itin(i):
        return {"startTime": i["startTime"], "endTime": i["endTime"], "duration": i.get("duration"),
                "transfers": i.get("transfers", 0), "legs": [leg(l) for l in i["legs"]]}

    return {"itineraries": [itin(i) for i in answer.get("itineraries") or ()], "direct": [itin(i) for i in answer.get("direct") or ()]}


class RecordingTransport:
    def __init__(self, inner):
        self.inner, self.url = inner, getattr(inner, "url", None)
        self.entries: dict = {}

    def get(self, path, params):
        key = request_key(path, params)
        try:
            ans = self.inner.get(path, params)
        except Exception as e:                      # an error answer is part of the behaviour: keep it
            self.entries[key] = {"path": path, "params": {k: str(v) for k, v in params.items()},
                                 "error": {"status": getattr(e, "status", None), "message": getattr(e, "message", str(e))}}
            raise
        self.entries[key] = {"path": path, "params": {k: str(v) for k, v in params.items()}, "response": trim(path, ans)}
        return ans

    def stops(self, tag="gtfs-nl"):
        """{feed stop_id: (name, lat, lon)} for every stop the recorded answers mention."""
        out = {}

        def see(p):
            sid = p.get("stopId")
            if sid and sid.startswith(tag + "_") and "lat" in p:
                out[sid[len(tag) + 1:]] = (p.get("name", ""), p["lat"], p["lon"])

        for e in self.entries.values():
            r = e.get("response")
            if not isinstance(r, dict):
                continue
            for i in (r.get("itineraries") or []) + (r.get("direct") or []):
                for l in i["legs"]:
                    see(l["from"]), see(l["to"])
                    for s in l.get("intermediateStops") or ():
                        see(s)
        return out

    def save(self, path, meta=None, extra_stops=None):
        stops = self.stops()
        stops.update(extra_stops or {})
        doc = {"meta": meta or {}, "stops": stops, "entries": list(self.entries.values())}
        text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".gz":
            with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as f:
                f.write(text)
        else:
            path.write_text(text, encoding="utf-8")
        return len(self.entries)


def _read(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)


class ReplayTransport:
    url = "replay"

    def __init__(self, path):
        doc = _read(path)
        self.meta, self.stops = doc.get("meta", {}), doc.get("stops", {})
        self._by_key = {request_key(e["path"], e["params"]): e for e in doc["entries"]}
        self.requests: list = []

    def get(self, path, params):
        key = request_key(path, params)
        self.requests.append(key)
        e = self._by_key.get(key)
        if e is None:
            raise KeyError(f"no recorded MOTIS answer for {key}")
        if "error" in e:
            from .motis import MotisHttpError
            raise MotisHttpError(e["error"].get("status") or 400, e["error"].get("message") or "")
        return e["response"]


def fake_feed_zip(path, stops: dict, first="20261028", last="20261212", tag_stops_only=True):
    """A GTFS zip with only what MotisEngine reads: stops.txt (stops: {stop_id: (name, lat, lon)}) and feed_info.txt."""
    rows = "stop_id,stop_name,stop_lat,stop_lon,location_type\n" + "".join(
        f'{sid},"{n}",{la},{lo},0\n' for sid, (n, la, lo) in stops.items())
    info = f"feed_publisher_name,feed_id,feed_start_date,feed_end_date,feed_version\nOVapi,NL,{first},{last},fixture\n"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("stops.txt", rows)
        z.writestr("feed_info.txt", info)
    return str(path)
