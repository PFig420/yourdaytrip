"""Record the Dutch golden journeys N1-N6 from a live MOTIS server into engine/tests/fixtures/motis/golden.json.gz.

    tools/motis-nl.sh serve && /usr/bin/python3 engine/tests/record_motis.py

Run it again after a feed refresh if the golden tests need new answers (the dates are fixed in golden_nl.py)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

import golden_nl  # noqa: E402
import reach  # noqa: E402
from reach.motis import HttpTransport, MotisEngine  # noqa: E402
from reach.motis_fixtures import RecordingTransport  # noqa: E402

OUT = HERE / "fixtures" / "motis" / "golden.json.gz"


def main():
    region = reach.load_region("nl")
    rec = RecordingTransport(HttpTransport(region.engine["url"]))
    eng = MotisEngine(region, transport=rec)
    results = golden_nl.run_all(eng)
    meta = {"motis": "v2.11.4", "feed_sha256": eng.feeds[0].sha256, "feed_info": eng.feed_info, "queries": golden_nl.QUERIES,
            "results": {k: ("none" if v is None else "ok") for k, v in results.items()}}
    n = rec.save(OUT, meta)
    print(f"{n} answers -> {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
