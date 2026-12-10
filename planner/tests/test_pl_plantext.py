"""The text a traveller reads in a code-made plan (core._fallback_why, _sights_title, _tidy_ends, _respell)."""
import json
import re

from conftest import request

from planner.core import _about, _fallback_why


class _Item:
    def __init__(self, why, **place):
        self.why, self.place = why, {"kind": "sight", **place}


def test_reason_keeps_interests_and_drops_planner_inputs():
    it = _Item(["matches art-nouveau", "matches history", "open 09:29-17:07", "daylight only", "1 ride(s) from the origin"])
    assert _fallback_why(it) == "Matches your interests: art nouveau, history."


def test_reason_without_a_match_says_what_the_place_is():
    it = _Item(["open 10:00-12:30", "partly outdoors: check the weather"], description="A small museum. It has a garden.")
    assert _fallback_why(it) == "A small museum. Partly outdoors: check the weather."


def test_meal_place_reason_is_its_description():
    it = _Item(["matches indoor", "open 12:00-15:00"], kind="food", description="Seafood by the canal.")
    assert _fallback_why(it) == "Seafood by the canal."


def test_about_cuts_long_descriptions_at_a_word():
    s = _about({"description": "word " * 60})
    assert s.endswith("…") and len(s) <= 161 and "  " not in s


def _plans(pl, **kw):
    return pl.plans(request(date="2026-10-24", **kw), n=3, seed=0)


def test_code_plans_read_cleanly(pl):
    for origin in ("porto-campanha", "porto-sao-bento"):
        plans = _plans(pl, origin=origin, interests=["history", "maritime"])
        assert any(p.status == "ok" for p in plans)
        for p in plans:
            if p.status != "ok":
                continue
            tl = p.timeline
            name = p.request.origin.name
            assert not (tl[0].type == "wait" and tl[0].at == name)                    # nobody waits at their own start point
            assert not (tl[0].type == "walk" and tl[0].metres <= 50)
            assert not (tl[-1].type == "walk" and tl[-1].metres <= 50)
            text = json.dumps(p.to_json(), ensure_ascii=False)
            assert "Porto Campanha\"" not in text and "Sao Bento" not in text      # CP's spelling never reaches the traveller
            for e in tl:
                if e.type == "visit":
                    assert e.reason and not re.search(r"\bopen \d\d:\d\d", e.reason)
            assert p.title


def test_theme_label_only_when_every_sight_fits(pl):
    themes = {t["label"]: t for t in pl.cfg["generator"]["themes"].values()}
    for p in _plans(pl, interests=["beach", "nature", "viewpoint"]):
        label = p.title.split(": ", 1)[0] if ": " in p.title else None
        if label in themes:
            th = themes[label]
            for e in p.timeline:
                if e.type == "visit" and not e.meal and not e.inserted:
                    pl_ = pl.lib.get(e.place_id)
                    assert set(pl_.tags) & set(th["tags"]) or pl_.category in th.get("categories", []), (p.title, e.name)


def test_plans_of_one_answer_have_different_titles(pl):
    for kw in ({"origin": "aveiro-station", "a": "13:00", "b": "19:30", "interests": ["porcelain", "science", "art"]},
               {"interests": ["history", "maritime"]}):
        titles = [p.title for p in _plans(pl, **kw) if p.status == "ok"]
        assert len(titles) == len(set(titles)), titles
