"""Build the static demo: a fixed set of example requests, planned by the code-only generator, saved as JSON.

The demo needs no server, model or API key: every plan is computed here, on a machine that has the feeds
(see the main README, "Data"), and the page in site/ only reads the JSON. Run from the repo root:

    PYTHONPATH=planner:places:engine python demo/build.py

Then commit demo/site/ and push; the Cloudflare Worker serves demo/site as static assets.
Dates must fall inside every feed's calendar (the build stops otherwise).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import planner
from planner import mapview
from planner.models import PlanRequest

SITE = Path(__file__).with_name("site")
OUT = SITE / "data"

# id, title, origin id, date, leave after, deadline time, deadline kind, interests, pace, weather[, seed]
# The seed is the generator's (the test page's "Different ones" button steps it); 0 unless set. The beaches example
# uses seed 2, chosen by hand: with seed 0 none of its three plans includes a beach (PlanGenerator.md: drafts are
# scored per stop, so a day built around one long beach visit ranks below days of several short stops).
SCENARIOS = [
    ("heritage", "Saturday from Porto: history and azulejos", "porto-campanha", "2026-12-12", "08:00", "21:00", "home",
     ["history", "azulejos", "art-nouveau"], "relaxed", "any"),
    ("ria", "Saturday from Porto: the ria and the salt pans", "porto-sao-bento", "2026-12-12", "08:30", "21:00", "home",
     ["maritime", "ria", "boat", "salt"], "relaxed", "any"),
    ("beach", "Saturday from Porto: beaches and viewpoints", "porto-campanha", "2026-12-12", "09:00", "20:00", "home",
     ["beach", "nature", "viewpoint"], "relaxed", "any", 2),
    ("packed", "Friday from Porto: art and local life, packed", "porto-campanha", "2026-12-11", "08:00", "22:00", "home",
     ["art", "street-art", "local-life"], "packed", "any"),
    ("rain", "Rainy Saturday from Porto", "porto-sao-bento", "2026-12-12", "09:30", "19:30", "home",
     ["indoor", "rainy-day", "history"], "relaxed", "rain"),
    ("family", "Saturday from Porto with kids", "porto-campanha", "2026-12-12", "09:00", "19:00", "home",
     ["family", "kids", "nature"], "relaxed", "any"),
    ("leaveby", "Saturday from Porto: leave Aveiro by 18:30", "porto-campanha", "2026-12-12", "10:00", "18:30", "leave",
     ["architecture", "walk"], "relaxed", "any"),
    ("local", "Friday afternoon from Aveiro station", "aveiro-station", "2026-12-11", "13:00", "19:30", "home",
     ["porcelain", "science", "art"], "relaxed", "any"),
]


def main() -> int:
    pl = planner.load(config="planner/config.toml", backend="api")
    health = pl.engine.health()
    first = max(f["first_date"] for f in health["feeds"])
    last = min(f["last_date"] for f in health["feeds"])
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for sid, title, origin, date, after, by, kind, interests, pace, weather, *rest in SCENARIOS:
        seed = rest[0] if rest else 0
        if not first <= date.replace("-", "") <= last:
            print(f"{sid}: {date} is outside the feeds ({first}-{last})", file=sys.stderr)
            return 1
        req = PlanRequest(origin=pl.origins[origin], date=date, leave_after=after, back_by=by, deadline=kind,
                          interests=interests, pace=pace, weather=weather)
        plans = pl.plans(req, n=3, seed=seed)
        out = []
        for p in plans:
            if p.status == "ok":
                p.map = mapview.build(p, pl.engine, pl.lib)
            out.append(p.to_json())
        ok = sum(1 for p in plans if p.status == "ok")
        print(f"{sid}: {ok}/{len(plans)} plans")
        if not ok:
            continue
        (OUT / f"{sid}.json").write_text(json.dumps({"plans": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        index.append({"id": sid, "title": title, "plans": ok, "seed": seed, "request": out[0]["request"]})
    meta = {
        "built": dt.date.today().isoformat(),
        "feeds": [{"id": f["id"], "first_date": f["first_date"], "last_date": f["last_date"]} for f in health["feeds"]],
        "aveiro_feed_version": "20261019",
        "places": len(pl.lib.places),
        "tile_url": pl.cfg.get("web", {}).get("tile_url", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
        "tile_attribution": pl.cfg.get("web", {}).get("tile_attribution", "© OpenStreetMap contributors"),
        "scenarios": index,
    }
    (OUT / "index.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
