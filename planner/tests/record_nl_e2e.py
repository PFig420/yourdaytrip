"""Record the MOTIS answers of the Dutch end-to-end plan (planner/tests/test_pl_nl.py) from a live server.

    tools/motis-nl.sh serve && PYTHONPATH=planner:places:engine /usr/bin/python3 planner/tests/record_nl_e2e.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import nl_e2e  # noqa: E402
import planner  # noqa: E402
import reach  # noqa: E402
from planner.models import PlanRequest, origins  # noqa: E402
from reach.motis import HttpTransport, MotisEngine  # noqa: E402
from reach.motis_fixtures import RecordingTransport  # noqa: E402


def main():
    region = reach.load_region("nl")
    rec = RecordingTransport(HttpTransport(region.engine["url"]))
    eng = MotisEngine(region, transport=rec)
    eng.region = region
    pl = planner.load(engine=eng, region="nl", places_data=str(nl_e2e.PLACES), places_config=str(nl_e2e.PLACES / "config"))
    req = PlanRequest(origin=origins("nl")[nl_e2e.ORIGIN], **nl_e2e.REQUEST)
    plans = pl.plans(req, n=3, seed=0)
    print([p.status for p in plans], "calls:", eng.stats)
    n = rec.save(nl_e2e.FIXTURE, {"motis": "v2.11.4", "feed_sha256": eng.feeds[0].sha256, "request": nl_e2e.REQUEST})
    print(f"{n} answers -> {nl_e2e.FIXTURE} ({nl_e2e.FIXTURE.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
