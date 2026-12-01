"""Source registry: one module per source, all implementing `crawl(ctx) -> SourceResult`."""

from __future__ import annotations

from .cppp import CpppNhai
from .gepnic import GepnicPortals
from .news import News
from .nhai import Nhai
from .nhai_datalake import NhaiDataLake
from .pib import Pib
from .probes import Bse, Cag, EGazette, Mospi
from .sansad import Sansad

# Crawl order = priority order from the brief.
REGISTRY = {
    "cppp": CpppNhai,
    "pib": Pib,
    "sansad": Sansad,
    "news": News,
    "nhai": Nhai,
    "nhai_dl": NhaiDataLake,
    "egazette": EGazette,
    "mospi": Mospi,
    "bse": Bse,
    "cag": Cag,
    # opt-in (default = False): every GePNIC state / central portal except CPPP etenders, run beside the main
    # crawl by scripts/daily.sh (`tracker tenders crawl`); `tracker crawl -s gepnic` runs it explicitly
    "gepnic": GepnicPortals,
}


def get_sources(names: list[str] | None = None):
    names = names or [n for n, cls in REGISTRY.items() if getattr(cls, "default", True)]
    unknown = [n for n in names if n not in REGISTRY]
    if unknown:
        raise KeyError(f"unknown source(s): {', '.join(unknown)}; known: {', '.join(REGISTRY)}")
    return [REGISTRY[n]() for n in names]
