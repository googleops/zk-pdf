"""Shared page layout: how content is split across the requested pages."""

from __future__ import annotations

from .content import course_page


def pages(content: dict) -> list[dict]:
    """Split the course rows into the exact requested page sequence."""
    by_page: dict[int, list[dict]] = {p: [] for p in range(1, content["pages"] + 1)}
    for row in content["courses"]:
        by_page[row["page"]].append(row)
    out = []
    for p in range(1, content["pages"] + 1):
        out.append(
            {
                "number": p,
                "total": content["pages"],
                "first": p == 1,
                "courses": by_page[p],
                "images": content["images"] if p == 1 else [],
            }
        )
    return out


def assert_page_contract(content: dict) -> None:
    for row in content["courses"]:
        expected = course_page(row["index"])
        if row["page"] != expected:
            raise AssertionError(f"course {row['index']} page {row['page']} != {expected}")
