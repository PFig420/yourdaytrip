"""Public transport reachability engine."""
from .engine import BadInput, CoverageError, Engine, Options, ReachError
from .models import Coverage, Journey, RideLeg, StopWindow, WalkLeg, Window, WindowResult
from .region import Region, RegionError, load_region


def load(config_dir=None, region=None):
    """The engine of a region (config/regions/<region>.toml; YDT_REGION; default aveiro). An explicit `config_dir`
    loads the pure-Python engine on that folder and wins over the region file."""
    if config_dir is not None:
        return Engine(config_dir)
    reg = load_region(region)
    kind = reg.engine["kind"]
    if kind == "python":
        eng = Engine(reg.path(reg.engine["config_dir"]))
    else:
        from .motis import MotisEngine
        eng = MotisEngine(reg)
    eng.region = reg
    return eng


__all__ = ["load", "load_region", "Region", "RegionError", "Engine", "Options", "ReachError", "BadInput", "CoverageError",
           "Coverage", "Journey", "RideLeg", "WalkLeg", "Window", "WindowResult", "StopWindow"]
