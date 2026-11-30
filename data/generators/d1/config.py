"""Factor grid, seeds and deterministic sampling for dataset D1.

The grid is defined in docs/02-experiment-design.md section 3:
pages x producer x fonts x images x compression x key/hash x incremental updates.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import random
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable, Iterator

FACTORS: dict[str, tuple] = {
    "pages": (1, 2, 4, 8, 16),
    "producer": ("latex", "libreoffice", "chromium"),
    "fonts": ("std14", "subset", "full"),
    "images": (0, 1, 5),
    "compression": ("none", "flate"),
    "key": ("rsa2048-sha256", "rsa3072-sha256", "rsa4096-sha256", "rsa2048-sha1"),
    "updates": (0, 1, 3),
}

FACTOR_ORDER = tuple(FACTORS)
REPO_ROOT = Path(__file__).resolve().parents[3]
# Generated datasets live in an untracked data root.  The default keeps the
# historical in-worktree layout; BZD_DATA_ROOT points at the canonical store
# (e.g. `zk-data/`) shared by all worktrees.
DATA_ROOT = Path(os.environ.get("BZD_DATA_ROOT", REPO_ROOT / "data" / "generated"))
DEFAULT_OUT = DATA_ROOT / "d1"
DEFAULT_MANIFEST = REPO_ROOT / "data" / "manifests" / "d1.csv"
DEFAULT_GROUNDTRUTH = REPO_ROOT / "data" / "manifests" / "d1-groundtruth.jsonl"
DEFAULT_PKI = DATA_ROOT / "pki"
DEFAULT_ASSETS = DATA_ROOT / "assets"

# Courses per page. Page 1 carries the student block and has less room.
COURSES_PAGE_1 = 10
COURSES_OTHER_PAGES = 16


@dataclass(frozen=True)
class Config:
    pages: int
    producer: str
    fonts: str
    images: int
    compression: str
    key: str
    updates: int

    @property
    def config_id(self) -> str:
        return (
            f"p{self.pages}_{self.producer}_{self.fonts}_i{self.images}_"
            f"{self.compression}_{self.key}_u{self.updates}"
        )

    @property
    def seed(self) -> int:
        digest = hashlib.sha256(self.config_id.encode("ascii")).digest()
        return int.from_bytes(digest[:8], "big")

    def factors(self) -> dict:
        return asdict(self)

    def as_row(self) -> dict:
        return {"config_id": self.config_id, "seed": self.seed, **asdict(self)}

    @property
    def key_size(self) -> int:
        return int(self.key.split("-")[0][3:])

    @property
    def md_algorithm(self) -> str:
        return self.key.rsplit("-", 1)[1]


def all_configs() -> list[Config]:
    """Full 3,240-config factorial grid in a stable order."""
    return [
        Config(*values)
        for values in itertools.product(*(FACTORS[name] for name in FACTOR_ORDER))
    ]


def config_from_id(config_id: str) -> Config:
    parts = config_id.split("_")
    if len(parts) != 7:
        raise ValueError(f"bad config id: {config_id!r}")
    return Config(
        pages=int(parts[0][1:]),
        producer=parts[1],
        fonts=parts[2],
        images=int(parts[3][1:]),
        compression=parts[4],
        key=parts[5],
        updates=int(parts[6][1:]),
    )


def _tiebreak(config: Config, seed: int = 0) -> str:
    return hashlib.sha256(f"{seed}:{config.config_id}".encode()).hexdigest()


def stratified_sample(
    configs: Iterable[Config],
    n: int,
    seed: int = 0,
    strata: tuple[str, ...] = FACTOR_ORDER,
) -> list[Config]:
    """Deterministically pick *n* configs with balanced coverage of every level.

    Greedy farthest-point style selection: each round pick the config whose
    factor levels are currently least represented.  Ties are broken by a seeded
    hash so the result is stable and independent of input order.
    """
    if not strata:
        strata = FACTOR_ORDER
    unknown = set(strata) - set(FACTORS)
    if unknown:
        raise ValueError(f"unknown strata: {sorted(unknown)}")
    pool = sorted(configs, key=lambda c: _tiebreak(c, seed))
    if n >= len(pool):
        return pool
    counts = {name: {level: 0 for level in FACTORS[name]} for name in strata}
    chosen: list[Config] = []
    remaining = list(pool)
    while len(chosen) < n and remaining:
        best_idx = 0
        best_score = None
        for idx, cfg in enumerate(remaining):
            score = 0.0
            for name in strata:
                level = getattr(cfg, name)
                score += 1.0 / (1.0 + counts[name][level])
            if best_score is None or score > best_score:
                best_score = score
                best_idx = idx
        cfg = remaining.pop(best_idx)
        chosen.append(cfg)
        for name in strata:
            counts[name][getattr(cfg, name)] += 1
    return chosen


def sample_report(configs: Iterable[Config]) -> dict:
    """Coverage counts used by tests and the report."""
    configs = list(configs)
    out = {name: {str(level): 0 for level in levels} for name, levels in FACTORS.items()}
    for cfg in configs:
        for name in FACTORS:
            out[name][str(getattr(cfg, name))] += 1
    return out
