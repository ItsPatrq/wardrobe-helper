"""The made-up data for screenshots must load in the app and hold no real shop or account."""

import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "demo_data.py"


def test_demo_data_is_made_up_and_never_overwrites(tmp_path):
    folder = tmp_path / "demo"
    run = [sys.executable, str(SCRIPT), str(folder)]
    subprocess.run(run, check=True, capture_output=True)
    db = sqlite3.connect(folder / "wardrobe.sqlite3")
    assert db.execute("SELECT count(*) FROM inspiration").fetchone() == (11,)
    assert db.execute(
        "SELECT count(*) FROM product WHERE url NOT LIKE '%.example/%'"
    ).fetchone() == (0,)
    assert db.execute(
        "SELECT count(*) FROM inspiration WHERE source NOT LIKE 'https://example.com/%'"
    ).fetchone() == (0,)
    again = subprocess.run(run, capture_output=True, text=True)
    assert again.returncode and "already holds data" in again.stderr
