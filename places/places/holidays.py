"""Public holidays: national dates computed, municipal dates from config/holidays.toml."""
from __future__ import annotations

import tomllib
from datetime import date, timedelta
from pathlib import Path


def easter(y: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a = y % 19
    b, c = divmod(y, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(y, month, day + 1)


def national_holidays(y: int) -> set[date]:
    """Copied from converter/gtfsconv/calendars.py (national_holidays, Carnival excluded)."""
    e = easter(y)
    return {
        date(y, 1, 1), e - timedelta(days=2), e, date(y, 4, 25), date(y, 5, 1),
        e + timedelta(days=60), date(y, 6, 10), date(y, 8, 15), date(y, 10, 5),
        date(y, 11, 1), date(y, 12, 1), date(y, 12, 8), date(y, 12, 25),
    }


def national_holidays_nl(y: int) -> set[date]:
    """Dutch days that museums and shops treat as public holidays (nl: 1 Jan, Easter Sunday and Monday, King's Day,
    Ascension, Whit Sunday and Monday, 25 and 26 Dec). Liberation Day (5 May) is left out: it is a day off only
    every fifth year and most venues open as usual. Goede Vrijdag is left out too: shops and museums are often open and the
    state gives no day off (NL1, 2026-10-29: `PH` in opening hours means these nine days only).
    List checked against https://rijksoverheid.nl/vraag-en-antwoord/arbeidsovereenkomst-en-cao/officiele-feestdagen
    (Goede Vrijdag and Bevrijdingsdag are listed there, but "a holiday is not automatically a day off": cao or contract decide)."""
    e = easter(y)
    kings = date(y, 4, 27)
    if kings.weekday() == 6:                      # King's Day moves to the 26th when the 27th is a Sunday
        kings = date(y, 4, 26)
    return {date(y, 1, 1), e, e + timedelta(days=1), kings, e + timedelta(days=39), e + timedelta(days=49),
            e + timedelta(days=50), date(y, 12, 25), date(y, 12, 26)}


NATIONAL = {"pt": national_holidays, "nl": national_holidays_nl}


class Holidays:
    def __init__(self, municipal: dict[str, list[str]] | None = None, country: str = "pt"):
        self.municipal = municipal or {}
        if country not in NATIONAL:
            raise ValueError(f"unknown holiday country {country!r}")
        self.country = country

    @classmethod
    def load(cls, path) -> "Holidays":
        p = Path(path)
        if not p.exists():
            return cls()
        with open(p, "rb") as f:
            d = tomllib.load(f)
        return cls(d.get("municipal", {}), d.get("country", "pt"))

    @staticmethod
    def resolve(entry: str, y: int) -> date:
        """'MM-DD' or 'easter+N' -> the date in year y."""
        if entry.startswith("easter"):
            return easter(y) + timedelta(days=int(entry[6:] or 0))
        m, dd = (int(x) for x in entry.split("-"))
        return date(y, m, dd)

    def for_year(self, y: int, municipality: str | None = None) -> set[date]:
        out = set(NATIONAL[self.country](y))
        for entry in self.municipal.get(municipality or "", ()):
            out.add(self.resolve(entry, y))
        return out

    def is_holiday(self, d: date, municipality: str | None = None) -> bool:
        return d in self.for_year(d.year, municipality)
