"""Deterministic transcript content for one D1 config.

All values are derived from ``Config.seed``; the same seed always yields the
same student, program and course rows.  Page numbers are derived from the
layout contract in ``config.py`` (page 1 holds 10 courses, every later page 16)
and are checked against the rendered page count by the pipeline.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from faker import Faker

from .config import COURSES_OTHER_PAGES, COURSES_PAGE_1, Config

UNIVERSITY = "Northbridge University"
FACULTY = "Faculty of Science and Engineering"

DEGREES = (
    ("Bachelor of Science", "BSc"),
    ("Bachelor of Engineering", "BEng"),
    ("Master of Science", "MSc"),
    ("Master of Engineering", "MEng"),
)
MAJORS = (
    "Computer Science",
    "Software Engineering",
    "Data Science",
    "Electrical Engineering",
    "Mathematics",
    "Information Security",
    "Applied Physics",
    "Statistics",
)
GRADE_POINTS = {
    "A": 4.0,
    "A-": 3.7,
    "B+": 3.3,
    "B": 3.0,
    "B-": 2.7,
    "C+": 2.3,
    "C": 2.0,
    "C-": 1.7,
    "D": 1.0,
    "F": 0.0,
}
GRADE_WEIGHTS = (8, 6, 5, 4, 3, 2, 2, 1, 1, 1)

DEPARTMENTS = ("CS", "SE", "DS", "EE", "MA", "IS", "PH", "ST")
TOPICS = (
    "Discrete Mathematics",
    "Linear Algebra",
    "Calculus",
    "Probability",
    "Statistics",
    "Algorithms",
    "Data Structures",
    "Operating Systems",
    "Computer Networks",
    "Database Systems",
    "Software Architecture",
    "Compiler Design",
    "Machine Learning",
    "Deep Learning",
    "Computer Vision",
    "Natural Language Processing",
    "Cryptography",
    "Network Security",
    "Digital Forensics",
    "Secure Programming",
    "Embedded Systems",
    "Digital Logic",
    "Signals and Systems",
    "Control Theory",
    "Numerical Methods",
    "Optimisation",
    "Graph Theory",
    "Information Theory",
    "Distributed Systems",
    "Cloud Computing",
    "Software Testing",
    "Human Computer Interaction",
    "Data Visualisation",
    "Big Data Systems",
    "Quantum Computing",
    "Applied Physics",
    "Electromagnetism",
    "Thermodynamics",
    "Operations Research",
    "Formal Methods",
    "Program Analysis",
    "Wireless Networks",
    "Real-Time Systems",
    "Parallel Computing",
    "Data Mining",
    "Recommender Systems",
    "Natural Computation",
    "Bioinformatics",
    "Robotics",
    "Computer Graphics",
    "Image Processing",
    "Audio Processing",
    "Game Theory",
    "Econometrics",
    "Enterprise Systems",
    "Web Engineering",
    "Mobile Computing",
    "Usability Engineering",
    "Risk Management",
    "Project Management",
    "Academic Writing",
    "Research Methods",
    "Ethics in Computing",
    "Entrepreneurship",
    "Technical Communication",
    "Systems Modelling",
    "Simulation",
    "Stochastic Processes",
    "Combinatorics",
    "Number Theory",
    "Real Analysis",
    "Complex Analysis",
    "Topology",
    "Abstract Algebra",
    "Differential Equations",
    "Signal Processing",
    "Computer Architecture",
    "Microprocessors",
    "Virtual Machines",
    "Storage Systems",
    "Network Programming",
    "Penetration Testing",
    "Malware Analysis",
    "Privacy Engineering",
)


@dataclass(frozen=True)
class ImageSpec:
    name: str
    kind: str
    width_px: int
    height_px: int
    colour: tuple[int, int, int]
    label: str


IMAGE_LIBRARY = (
    ImageSpec("logo", "logo", 240, 240, (24, 52, 110), "NU"),
    ImageSpec("seal", "seal", 220, 220, (140, 30, 40), "SEAL"),
    ImageSpec("signature", "signature", 260, 120, (30, 30, 30), "SIGNED"),
    ImageSpec("stamp", "stamp", 220, 220, (20, 90, 70), "REGISTRAR"),
    ImageSpec("watermark", "watermark", 240, 240, (90, 90, 110), "VERIFIED"),
)


def courses_per_page(pages: int) -> list[int]:
    if pages < 1:
        raise ValueError("pages must be >= 1")
    return [COURSES_PAGE_1] + [COURSES_OTHER_PAGES] * (pages - 1)


def course_page(index: int) -> int:
    if index < COURSES_PAGE_1:
        return 1
    return 2 + (index - COURSES_PAGE_1) // COURSES_OTHER_PAGES


def _course_catalog(rng: random.Random, count: int) -> list[dict]:
    rows = []
    for i in range(count):
        dept = DEPARTMENTS[i % len(DEPARTMENTS)]
        topic = TOPICS[(i * 7 + rng.randrange(len(TOPICS))) % len(TOPICS)]
        level = 100 + (i * 37) % 900
        code = f"{dept}{level:04d}"
        credits = rng.choice((2, 3, 3, 4))
        grade = rng.choices(list(GRADE_POINTS), weights=GRADE_WEIGHTS, k=1)[0]
        rows.append(
            {
                "index": i,
                "code": code,
                "title": topic,
                "credits": credits,
                "grade": grade,
                "page": course_page(i),
            }
        )
    return rows


def build_content(cfg: Config) -> dict:
    """Build the complete deterministic content model for *cfg*."""
    rng = random.Random(cfg.seed)
    fake = Faker("en_US")
    fake.seed_instance(cfg.seed)

    first = fake.first_name()
    last = fake.last_name()
    student_name = f"{first} {last}"
    student_id = f"NB-{cfg.seed % 10000:04d}-{rng.randrange(100000, 999999)}"
    degree, degree_short = rng.choice(DEGREES)
    major = rng.choice(MAJORS)
    grad_year = rng.randrange(2015, 2026)
    issue_month = rng.choice((6, 7, 7, 8))
    issue_day = rng.randrange(1, 29)
    issue_date = f"{grad_year}-{issue_month:02d}-{issue_day:02d}"

    total_courses = sum(courses_per_page(cfg.pages))
    courses = _course_catalog(rng, total_courses)
    total_credits = sum(c["credits"] for c in courses)
    gpa = round(
        sum(GRADE_POINTS[c["grade"]] * c["credits"] for c in courses) / total_credits,
        2,
    )

    fields = [
        {"name": "university", "value": UNIVERSITY, "page": 1},
        {"name": "faculty", "value": FACULTY, "page": 1},
        {"name": "student_name", "value": student_name, "page": 1},
        {"name": "student_id", "value": student_id, "page": 1},
        {"name": "degree", "value": degree, "page": 1},
        {"name": "major", "value": major, "page": 1},
        {"name": "gpa", "value": f"{gpa:.2f}", "page": 1},
        {"name": "graduation_year", "value": str(grad_year), "page": 1},
        {"name": "issue_date", "value": issue_date, "page": 1},
        {"name": "total_credits", "value": str(total_credits), "page": 1},
    ]

    return {
        "config_id": cfg.config_id,
        "seed": cfg.seed,
        "university": UNIVERSITY,
        "faculty": FACULTY,
        "student_name": student_name,
        "student_id": student_id,
        "degree": degree,
        "degree_short": degree_short,
        "major": major,
        "gpa": f"{gpa:.2f}",
        "graduation_year": grad_year,
        "issue_date": issue_date,
        "total_credits": total_credits,
        "courses": courses,
        "pages": cfg.pages,
        "images": list(IMAGE_LIBRARY[: cfg.images]),
        "fields": fields,
    }


def groundtruth_record(cfg: Config, content: dict) -> dict:
    """Compact record: fields are name -> [value, page]; course rows are arrays.

    Course tuple order is [code, title, credits, grade, page]; the row index is
    the position in the list.  The schema is documented in README.md.
    """
    return {
        "config_id": cfg.config_id,
        "seed": cfg.seed,
        "producer": cfg.producer,
        "fonts": cfg.fonts,
        "pages": cfg.pages,
        "fields": {f["name"]: [f["value"], f["page"]] for f in content["fields"]},
        "courses": [
            [c["code"], c["title"], c["credits"], c["grade"], c["page"]]
            for c in content["courses"]
        ],
    }
