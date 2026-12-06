"""Paths, settings and project (seed) configuration."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("TRACKER_DATA_DIR", REPO_ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
DB_URL = os.environ.get("TRACKER_DB_URL", f"sqlite:///{DATA_DIR / 'tracker.db'}")
REPORTS_DIR = Path(os.environ.get("TRACKER_REPORTS_DIR", REPO_ROOT / "reports"))
PROJECTS_FILE = Path(os.environ.get("TRACKER_PROJECTS_FILE", REPO_ROOT / "config" / "projects.toml"))
# Citizen site data (contract v2, read by the Next.js app in app/)
CITIZEN_OUT = Path(os.environ.get("TRACKER_CITIZEN_OUT", REPO_ROOT / "app" / "public" / "data"))
LOG_DIR = DATA_DIR / "logs"

USER_AGENT = "infra-tracker/0.1"
DEFAULT_MIN_INTERVAL = 1.5  # seconds between requests to the same host
HOST_MIN_INTERVAL = {
    # GDELT asks for at most one request every 5 seconds.
    "api.gdeltproject.org": 6.0,
    # NHAI Data Lake GeoServer: at least 2 s between requests (one request per layer per run).
    "datalakew.nhai.gov.in": 2.5,
    # data.gov.in OGD API (registered key): a little above the default
    "api.data.gov.in": 2.0,
    # Local Government Directory web service (name_i18n.fetch_lgd: one request per state, about 20 a run)
    "lgdirectory.gov.in": 2.5,
}


@dataclass
class ProjectConfig:
    slug: str
    name: str
    state: str
    agency: str
    nh_numbers: list[str]
    old_nh_numbers: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    division: str = ""
    mode: str = ""
    length_km: float | None = None
    ref_prefixes: list[str] = field(default_factory=list)
    chainage_design: tuple[float, float] | None = None
    chainage_existing: tuple[float, float] | None = None
    conflict_terms: list[str] = field(default_factory=list)
    unique_tokens: list[str] = field(default_factory=list)
    # regexes: distinctive place name(s) of the project vs. the more common other endpoint
    primary_patterns: list[str] = field(default_factory=list)
    secondary_patterns: list[str] = field(default_factory=list)
    queries: dict[str, list[str]] = field(default_factory=dict)
    notes: str = ""
    # Registry records (NHAI Data Lake etc.) that ARE this project, as "<agency>:<native id>", e.g.
    # "nhai:N/05032/01001/TS" (NHAI UPC), "morth:59205" / "nhidcl:60018" (PMIS project id). Linked by `tracker link`.
    registry_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "ProjectConfig":
        d = dict(d)
        for k in ("chainage_design", "chainage_existing"):
            if d.get(k):
                d[k] = (float(d[k][0]), float(d[k][1]))
        return cls(**d)


def primary_re(p: "ProjectConfig"):
    import re
    return re.compile("|".join(p.primary_patterns) or r"(?!x)x", re.I)


def secondary_re(p: "ProjectConfig"):
    import re
    return re.compile("|".join(p.secondary_patterns) or r"(?!x)x", re.I)


def load_projects(path: Path | None = None) -> list[ProjectConfig]:
    path = path or PROJECTS_FILE
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    return [ProjectConfig.from_dict(p) for p in raw.get("project", [])]


def get_project(slug: str) -> ProjectConfig:
    for p in load_projects():
        if p.slug == slug:
            return p
    raise KeyError(f"unknown project slug: {slug}")
