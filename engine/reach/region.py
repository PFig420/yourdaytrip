"""Regions: one TOML per region under config/regions/ picks the engine, feeds, time zone, places data, origins and credits."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
REGIONS_DIR = ROOT / "config" / "regions"
DEFAULT_REGION = "aveiro"
ENV_VAR = "YDT_REGION"


class RegionError(ValueError):
    pass


@dataclass(frozen=True)
class Region:
    id: str
    name: str
    timezone: str
    engine: dict
    places_data: str
    places_config: str
    origins: tuple
    holidays: str
    credits: tuple
    map: str
    root: Path = ROOT

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def path(self, rel: str) -> str:
        """A path from the region file, made absolute against the repo root."""
        p = Path(rel)
        return str(p if p.is_absolute() else self.root / p)

    @property
    def origins_by_id(self) -> dict:
        return {o["id"]: dict(o) for o in self.origins}


def region_id(name: str | None = None) -> str:
    """Explicit name, else the YDT_REGION environment variable, else the default."""
    return name or os.environ.get(ENV_VAR) or DEFAULT_REGION


def load_region(name: str | None = None, regions_dir=None) -> Region:
    rid = region_id(name)
    d = Path(regions_dir) if regions_dir else REGIONS_DIR
    path = d / f"{rid}.toml"
    if not path.exists():
        known = sorted(p.stem for p in d.glob("*.toml"))
        raise RegionError(f"unknown region {rid!r} (known: {', '.join(known) or 'none'})")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    missing = [k for k in ("id", "name", "timezone", "engine", "places_data", "places_config", "origins", "holidays", "map")
               if k not in raw]
    if missing:
        raise RegionError(f"region file {path.name} lacks: {', '.join(missing)}")
    if raw["id"] != rid:
        raise RegionError(f"region file {path.name} has id {raw['id']!r}")
    kind = raw["engine"].get("kind")
    need = {"python": ("config_dir",), "motis": ("url", "feed", "data_dir")}.get(kind)
    if need is None:
        raise RegionError(f"region {rid}: engine.kind must be 'python' or 'motis', not {kind!r}")
    if any(k not in raw["engine"] for k in need):
        raise RegionError(f"region {rid}: engine.kind = {kind!r} needs {', '.join(need)}")
    if raw["map"] not in ("osm_cache", "engine_geometry"):
        raise RegionError(f"region {rid}: map must be 'osm_cache' or 'engine_geometry'")
    ZoneInfo(raw["timezone"])          # fail now on an unknown zone
    return Region(raw["id"], raw["name"], raw["timezone"], dict(raw["engine"]), raw["places_data"], raw["places_config"],
                  tuple(dict(o) for o in raw["origins"]), raw["holidays"], tuple(raw.get("credits", ())), raw["map"],
                  ROOT if regions_dir is None else d.parent.parent)
