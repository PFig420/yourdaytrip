"""The request of the Dutch end-to-end test (NL1-RegionsAndMotis.md 4), shared by the recorder and the test."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLACES = HERE / "fixtures" / "nl-places"
FIXTURE = HERE / "fixtures" / "motis" / "e2e-leiden.json.gz"

REQUEST = dict(date="2026-10-31", leave_after="09:00", back_by="19:00", pace="relaxed")     # a Saturday, Amsterdam -> Leiden
ORIGIN = "amsterdam-centraal"
