"""Stratified sampling tests."""

from __future__ import annotations

from d1.config import FACTORS, all_configs, sample_report, stratified_sample


def test_sample_is_deterministic():
    a = stratified_sample(all_configs(), 300, seed=7)
    b = stratified_sample(reversed(all_configs()), 300, seed=7)
    assert [c.config_id for c in a] == [c.config_id for c in b]


def test_sample_300_covers_every_level():
    sample = stratified_sample(all_configs(), 300)
    assert len(sample) == 300
    coverage = sample_report(sample)
    for name, levels in FACTORS.items():
        for level in levels:
            assert coverage[name][str(level)] > 0, (name, level, coverage[name])


def test_sample_larger_than_grid_returns_grid():
    grid = all_configs()
    result = stratified_sample(grid, 5000)
    assert {c.config_id for c in result} == {c.config_id for c in grid}
    assert len(result) == len(grid)
