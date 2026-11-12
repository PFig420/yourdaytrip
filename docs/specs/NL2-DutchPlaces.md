# NL2-DutchPlaces.md: places for Leiden, Utrecht and Amersfoort

This is a build brief for a coding agent working in this repository. Read it fully before starting. Then read `NLPort.md` (the roadmap and its rules, §3), `NLDayTrip.md` §4 and §7, `PlacesLayer.md`, and `places/README.md`, including its Decisions. Look at a few records in `places/data/places/` (for example `agueda-street-art.toml`) to see the format and provenance in practice. Record every choice this brief leaves open, dated, under "Decisions" in `places/README.md`.

Written 2026-10-29.

## 0. Goal

- **Places data for three Dutch cities,** in the existing record format, with sources, enough to plan a day: `plannable` = **at least 15 confirmed sights and 8 confirmed food places** per city.
- **A Dutch places config:** area, meal windows, vocabulary, cluster radius.
- **Two new optional fields:** `museumkaart` and diet tags.

This brief can run **alongside NL1**:
- It needs only the record format and `places validate` with the engine off (`--no-engine` or equivalent; add it if missing, and record it).
- Reachability checks against MOTIS are done after NL1 lands (§5, step 5).

## 1. Layout

- **Data:** `places/data-nl/places/<id>.toml`. **Config:** `places/config-nl/` (`places.toml`, `vocabulary.toml`, `holidays.toml`).
- NL1's `config/regions/nl.toml` points at these. If NL1 isn't done yet, pass the paths on the command line.
- Ids: `<name>-<city>`, as in Aveiro (`hortus-botanicus-leiden`).
- `municipality` is the Dutch gemeente (Leiden, Utrecht, Amersfoort). Include Katwijk or Oegstgeest only for clear day-trip pairings (for example Leiden plus the beach), and record which.

## 2. Config for the Netherlands

- **Area:** bounding boxes covering the three cities and the pairings you include.
- **Meal windows:** Dutch habits differ from Portuguese ones. As a starting point, to check and record: `lunch = "11:30-14:30"`, `dinner = "17:30-21:30"`, `snack = "14:30-17:30"`, `drinks = "16:00-01:00"`.
- **Vocabulary:**
  - **Keep the tags that carry over:** history, religious, art, architecture, science, local-life, street-art, beach, nature, walk, viewpoint, garden, boat, family, kids, romantic, nightlife, rainy-day, free, indoor, outdoor.
  - **Drop the Aveiro-only ones:** salt, ria, azulejos, art-nouveau, porcelain, ovos-moles, eel.
  - **Add Dutch ones,** for example: canals, windmills, golden-age, university, botanical, cheese, markets, cycling-route, design, war-history.
  - **Cuisine:** Dutch, Indonesian, pancakes, bakery, cafe, brown-cafe, beer, seafood, vegetarian-friendly, vegan-friendly, halal.
  - Keep the vocabulary small and record the list.
- **New fields** (optional; add them to the schema and `places validate`, and leave Aveiro records valid without them):
  - `museumkaart = true|false`: the place accepts the Museumkaart. Only set it when the museum's own site or museum.nl says so.
  - `diet = [...]` on food records: vegetarian, vegan, halal, gluten-free options, from the place's own menu or site.

## 3. What to collect per city

| Kind | Target | Notes |
|---|---|---|
| Sights and activities | 20–40 | Museums, churches, gardens, canal tours, viewpoints, markets (with their days), walks |
| Food and drink | 15–25 | Lunch and dinner spread across the centre; some near the station. Hours, meals, cuisine, price, diet |

**For Leiden, cover at least:** Rijksmuseum van Oudheden, Naturalis, Museum De Lakenhal, the Hortus botanicus, Molen de Valk, Rijksmuseum Boerhaave, the Burcht, the Pieterskerk, a canal boat tour, and the Saturday market.

**For Utrecht:** the Domtoren, Centraal Museum, the Nijntje Museum, the Spoorwegmuseum, Museum Speelklok, the Oudegracht wharves, and the Rietveld Schröderhuis (booking needed).

**For Amersfoort:** the Koppelpoort, the Onze Lieve Vrouwetoren, Mondriaanhuis, Kunsthal KAdE, and the Muurhuizen walk.

Check each before adding it: some may be closed for renovation.

**Per record,** as in Aveiro:
- `kind`, `category`, `tags`, a position at the entrance (with `[[points]]` for long places such as a canal walk);
- `hours` in OSM `opening_hours` syntax, with `PH` rules where the source says so; `last_entry_min`; `fixed entry times` for tours;
- `visit_min`, `visit_typical`, `price`, `booking`, `weather`;
- `description`: 1–2 plain factual sentences, written by you, never copied;
- `priority`;
- `[provenance]` with sources, `hours_source`, `checked`, `drafted_by = "agent"`, `status = "draft"`, `estimates`.

## 4. Sources and rules

- **In order:** the place's own site for hours, closing days and prices; the city's tourist site; OpenStreetMap for positions, `opening_hours` and gaps; museum.nl for Museumkaart status.
- **Foursquare Open Source Places** may be a cross-check, only after checking its licence and recording it. **Don't use the Google Places API** or scrape Google Maps: their terms forbid storing the results.
- **Never guess hours.**
  - If a source can't be found, leave `hours` out, set `status = "draft"`, and add a note.
  - If sources disagree, use the place's own site and note the other.
- **Keep the fetched pages** in a git-ignored `places/cache-nl/`, as `places/cache/` does for Aveiro.
- **The venue-site check is obligatory (Pedro, 2026-10-29).** A Dutch record can only be `confirmed` when `hours_source` is the venue's own site (the host of `website` or a subdomain), a municipality site for markets and public places (`[sources] official_hosts` in `config-nl/places.toml`), or Pedro typed the hours in the review sheet. OpenStreetMap, museum.nl, resellers, Wikipedia and Google don't count. `places validate` enforces it: an error on confirmed records, a warning ("check before confirming") on drafts. Save the raw page, not a summary.
- **Everything starts as `draft`.** Pedro reviews through the existing flow: `places review` → `build/review.csv` → `places apply-review`. Make sure those commands take the Dutch paths.

## 5. Order of work and acceptance

1. Config, vocabulary and the new fields. `places validate` passes on the empty Dutch set, and Aveiro is unchanged (places 56 tests, planner 209).
2. **Leiden first.** Draft records, then validate. Stop and report counts before moving on. This is the check that the record format and sources work for the Netherlands.
3. Utrecht, then Amersfoort.
4. Write a review sheet for Pedro, with all records as `draft`.
5. **When NL1 is done:** run `places shortlist --region nl --from amsterdam-centraal --date <a Saturday> --after 09:00 --back-by 20:00 --drafts` for each city. Every record must be reachable or explained. Clusters must look right (check `cluster_minutes` for Dutch city centres, and record the value).

**Done when:**
- Each city has at least 15 sights and 8 food records with hours and sources, all `validate` clean.
- The review sheet is written.
- Aveiro's suites pass unchanged.
- `places/README.md` has a Dutch section: counts per city and kind, what is missing, and the sources used.

`plannable` needs Pedro's confirmation, so this brief ends at drafts plus the review sheet.

## 6. Things not to do

- Don't change Aveiro records or config.
- No Google Places API or Google Maps scraping.
- Don't copy descriptions from sources.
- No LLM API calls. Writing the records is your own work, as `drafted_by = "agent"` says.
- Don't commit.
