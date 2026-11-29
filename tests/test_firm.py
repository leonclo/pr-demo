"""A firm is a folder: its profile is read and checked at start, and the demo firm's folder is a valid one."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app import firm
from app.config import ROOT
from app.firm import FIRM

TEST_FIRM = ROOT / "tests" / "firm"


def test_the_suite_runs_on_the_test_firm():
    assert FIRM.name == "Testwell Studio"
    assert [t.key for t in FIRM.items] == ["topic", "tool", "takeaway", "followup"]
    assert [p.kind for p in FIRM.parts] == ["session", "coaching"]
    assert FIRM.sections_for("session") == ("topic", "tool", "takeaway") and FIRM.sections_for("nope") == ()
    assert FIRM.item("tool").pinned_from == "requested" and not FIRM.item("takeaway").searchable
    assert FIRM.category_name("data") == "Data & Analytics" and FIRM.category_name("unknown") == "unknown"
    assert [f.key for f in FIRM.proposal_fields if f.private] == ["contact"]


def _copy(tmp_path: Path, old: str, new: str) -> Path:
    folder = tmp_path / "firm"
    shutil.copytree(TEST_FIRM, folder)
    profile = folder / "profile.toml"
    text = profile.read_text(encoding="utf-8")
    assert old in text
    profile.write_text(text.replace(old, new), encoding="utf-8")
    return folder


@pytest.mark.parametrize("old, new, complaint", [
    ('sections = ["followup"]', 'sections = ["followup", "topic"]', "exactly one part"),  # a section in two parts
    ('sections = ["topic", "tool", "takeaway"]', 'sections = ["topic", "tool"]', "exactly one part"),  # in none
    ('default = ["session"]', 'default = ["workshop"]', "not declared"),
    ('mode = "peers"', 'mode = "random"', "mode is one of"),
    ('pinned_from = "requested"', 'pinned_from = "wishes"', "names no subject field"),
    ('key = "topic"', 'key = "highlights"', "can't be used"),
])
def test_a_wrong_profile_is_refused_with_the_reason(tmp_path, old, new, complaint):
    with pytest.raises(ValueError, match=complaint):
        firm.load(_copy(tmp_path, old, new))


def test_the_demo_firm_folder_is_valid():
    """The firm the repo ships with: its profile loads and its data files can be ingested."""
    env = {**os.environ, "FIRM_DIR": "firms/demo"}
    done = subprocess.run([sys.executable, "-m", "app.cli", "check"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "can be loaded" in done.stdout
