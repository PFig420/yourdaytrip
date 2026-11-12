# Gate 1 (Netherlands): MOTIS journeys to check by hand

Written for Pedro. Generated on 29 Oct 2026 from the Dutch feed (`gtfs-nl.zip` df87badf…, feed_version 9650, valid 20261028 to 20261212) through MOTIS v2.11.4, region `nl`.

**Result: passed, 2026-10-29.** Pedro checked all 8 rides (N1-N5b) against ns.nl: every boarding and alighting time matches.

**How to check:** for each ride, open ns.nl or 9292.nl for the same date and confirm the **boarding** and **alighting** times (they are the planned times; the engine uses no real-time data). Mark ✓ or ✗; for ✗, note what the source says. Walks aren't checked. Gate 1 passes when every ride matches.

**Two things to know:**
- Times are to the minute: MOTIS cuts seconds. A timetable that shows the same minute is a match.
- The engine asks MOTIS two minutes early and keeps only journeys whose changes allow 120 s plus the walk (`engine/README.md`, Decisions NL1), so a different train from the one on ns.nl can be chosen when both arrive together; check the ride shown here.

The feed changes daily. If a time no longer matches because the timetable was updated (ns.nl shows it as changed), regenerate this file: `tools/motis-nl.sh fetch && tools/motis-nl.sh import`, then rerun the queries in `engine/tests/golden_nl.py`.

## N1. Amsterdam Centraal → Leiden Centraal
Sat 31 Oct 2026 · leave after 09:00

Engine: depart 09:03, arrive 09:49, 1 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Intercity → Roosendaal | Amsterdam Centraal **09:06** | Leiden Centraal **09:43** | ns.nl or 9292.nl: Amsterdam Centraal → Leiden Centraal, departure 09:06 | ✓ |


## N2. Amsterdam Centraal → Utrecht Centraal
Fri 30 Oct 2026 · leave after 09:00

Engine: depart 09:09, arrive 09:39, 1 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Intercity → Maastricht | Amsterdam Centraal **09:09** | Utrecht Centraal **09:36** | ns.nl or 9292.nl: Amsterdam Centraal → Utrecht Centraal, departure 09:09 | ✓ |


## N3. Amsterdam Centraal → Amersfoort Centraal
Fri 30 Oct 2026 · leave after 09:00

Engine: depart 09:00, arrive 09:52, 2 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Sprinter → Utrecht Centraal | Amsterdam Centraal **09:04** | Duivendrecht **09:16** | ns.nl or 9292.nl: Amsterdam Centraal → Duivendrecht, departure 09:04 | ✓ |
| Intercity direct → Amersfoort Schothorst | Duivendrecht **09:20** | Amersfoort Centraal **09:48** | ns.nl or 9292.nl: Duivendrecht → Amersfoort Centraal, departure 09:20 | ✓ |


## N4. Leiden Centraal → Amsterdam Centraal
Sat 31 Oct 2026 · latest, arriving by 21:00

Engine: depart 20:13, arrive 20:58, 1 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Intercity → Amsterdam Centraal | Leiden Centraal **20:17** | Amsterdam Centraal **20:55** | ns.nl or 9292.nl: Leiden Centraal → Amsterdam Centraal, departure 20:17 | ✓ |


## N5. Leiden Centraal → Amsterdam Centraal, late
Sat 31 Oct 2026 · leave after 23:00

Engine: depart 23:13, arrive 23:57, 1 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Intercity → Amsterdam Centraal | Leiden Centraal **23:17** | Amsterdam Centraal **23:55** | ns.nl or 9292.nl: Leiden Centraal → Amsterdam Centraal, departure 23:17 | ✓ |


## N5b. Leiden Centraal → Amsterdam Centraal, latest
Sat 31 Oct 2026 · arriving by 23:59

Engine: depart 23:15, arrive 23:57, 2 ride(s)

| Ride | Board | Alight | Check against | ✓/✗ |
|---|---|---|---|---|
| Intercity → Utrecht Centraal | Leiden Centraal **23:16** | Amsterdam Zuid **23:39** | ns.nl or 9292.nl: Leiden Centraal → Amsterdam Zuid, departure 23:16 | ✓ |
| 52 → Noord | Station Zuid **23:46** | Centraal Station **23:55** | ns.nl or 9292.nl: Station Zuid → Centraal Station, departure 23:46 | ✓ |

