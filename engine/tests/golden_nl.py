"""The Dutch golden journeys N1-N6 (NL1-RegionsAndMotis.md 4): the queries, shared by the recorder, the live tests and the replay."""
from __future__ import annotations

AMS = ("amsterdam-centraal", 52.37889, 4.90059)
LEI = ("leiden-centraal", 52.16611, 4.48178)
UTR = ("utrecht-centraal", 52.08950, 5.11000)
AMF = ("amersfoort-centraal", 52.15300, 5.37400)

SATURDAY = "2026-10-31"
FRIDAY = "2026-10-30"

# 20 points around Leiden and Utrecht (approximate centres of well-known sights; only their positions matter here)
POINTS = [
    ("naturalis", 52.1579, 4.4756), ("rmo", 52.1604, 4.4863), ("hortus", 52.1558, 4.4872), ("de-valk", 52.1648, 4.4789),
    ("pieterskerk", 52.1583, 4.4929), ("burcht", 52.1590, 4.4900), ("boerhaave", 52.1587, 4.4853), ("lakenhal", 52.1597, 4.4888),
    ("molen-de-put", 52.1581, 4.4915), ("volkenkunde", 52.1568, 4.4840),
    ("dom-utrecht", 52.0907, 5.1214), ("centraal-museum", 52.0863, 5.1275), ("spoorwegmuseum", 52.0906, 5.1337),
    ("rietveld", 52.0856, 5.1388), ("wilhelminapark", 52.0868, 5.1362), ("neude", 52.0937, 5.1175),
    ("tivoli", 52.0924, 5.1148), ("domtoren-gracht", 52.0912, 5.1190), ("botanische-tuinen", 52.0870, 5.1700),
    ("nijntje-museum", 52.0911, 5.1215),
]

QUERIES = {
    "N1": "Amsterdam Centraal -> Leiden Centraal, after 09:00 on a Saturday",
    "N2": "Amsterdam Centraal -> Utrecht Centraal, after 09:00 on a weekday",
    "N3": "Amsterdam Centraal -> Amersfoort Centraal, after 09:00 (weekday)",
    "N4": "Leiden Centraal -> Amsterdam Centraal, latest back by 21:00 on a Saturday",
    "N5": "Leiden Centraal -> Amsterdam Centraal, a late return after 23:00 on a Saturday",
    "N6": "windows for 20 points around Leiden and Utrecht, 09:00-20:00 on a Saturday",
}


def run_all(eng) -> dict:
    """Run N1-N6 on an engine; the same requests are made live and in the recorder, so a replay finds them."""
    return {
        "N1": eng.earliest(AMS, SATURDAY, "09:00", LEI),
        "N2": eng.earliest(AMS, FRIDAY, "09:00", UTR),
        "N3": eng.earliest(AMS, FRIDAY, "09:00", AMF),
        "N4": eng.latest(LEI, SATURDAY, AMS, "21:00"),
        "N5": eng.earliest(LEI, SATURDAY, "23:00", AMS),
        "N5b": eng.latest(LEI, SATURDAY, AMS, "23:59"),
        "N6": eng.windows(AMS, SATURDAY, "09:00", "20:00", POINTS, include_journeys=True),
    }
