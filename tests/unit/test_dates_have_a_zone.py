"""
@file tests/unit/test_dates_have_a_zone.py
@description Z4: every date the backend makes carries its time zone. No
datetime.utcnow() or utcfromtimestamp(), whose dates have none and which
Python is removing: app.core.clock.utc_now() instead, and UTCDateTime for
the database columns.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NAIVE = re.compile(r"\.utc" + r"(now|fromtimestamp)\(")
PLAIN_COLUMN = re.compile(r"Column\(\s*DateTime\b")


def _python(*folders: str):
    for folder in folders:
        root = REPO / folder
        for path in [root] if root.is_file() else sorted(root.rglob("*.py")):
            if path != Path(__file__).resolve():
                yield path, path.read_text(encoding="utf-8")


def test_no_date_without_zone():
    found = [
        f"{path.relative_to(REPO)}:{text.count(chr(10), 0, match.start()) + 1}"
        for path, text in _python("backend/app", "backend/main.py", "scripts", "evals", "tests")
        for match in NAIVE.finditer(text)
    ]
    assert not found, f"Use app.core.clock.utc_now(): {found}"


def test_every_date_column_is_utc():
    found = [str(path.relative_to(REPO)) for path, text in _python("backend/app/domain") if PLAIN_COLUMN.search(text)]
    assert not found, f"A date column is UTCDateTime (app/core/clock.py): {found}"
