"""Determinism and page-assignment tests for the content model."""

from __future__ import annotations

from d1.config import Config, all_configs
from d1.content import (
    COURSES_OTHER_PAGES,
    COURSES_PAGE_1,
    GRADE_POINTS,
    build_content,
)


def test_same_seed_same_content():
    cfg = Config(4, "latex", "subset", 1, "flate", "rsa2048-sha256", 0)
    assert build_content(cfg) == build_content(cfg)


def test_different_configs_differ():
    a = build_content(Config(1, "latex", "subset", 0, "flate", "rsa2048-sha256", 0))
    b = build_content(Config(1, "latex", "subset", 0, "flate", "rsa2048-sha256", 1))
    assert a["student_id"] != b["student_id"]
    assert a["courses"] != b["courses"]


def test_course_pages_fill_requested_page_count():
    for pages in (1, 2, 4, 8, 16):
        cfg = Config(pages, "latex", "std14", 0, "none", "rsa2048-sha256", 0)
        content = build_content(cfg)
        expected = COURSES_PAGE_1 + COURSES_OTHER_PAGES * (pages - 1)
        assert len(content["courses"]) == expected
        assert {c["page"] for c in content["courses"]} == set(range(1, pages + 1))
        assert all(1 <= f["page"] <= pages for f in content["fields"])


def test_gpa_matches_course_grades():
    cfg = Config(8, "chromium", "full", 5, "flate", "rsa4096-sha256", 3)
    content = build_content(cfg)
    total = sum(c["credits"] for c in content["courses"])
    expected = sum(GRADE_POINTS[c["grade"]] * c["credits"] for c in content["courses"]) / total
    assert content["gpa"] == f"{round(expected, 2):.2f}"
    assert content["total_credits"] == total


def test_grid_has_3240_unique_ids():
    configs = all_configs()
    assert len(configs) == 3240
    assert len({c.config_id for c in configs}) == 3240
