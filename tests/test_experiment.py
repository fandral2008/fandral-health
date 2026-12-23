"""Exercise the installed CLI with socket access disabled. Use only A-D in development."""

from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from fandral_health.experiment import demo, load


def test_offline_cli_and_repeat(tmp_path):
    (tmp_path / "sitecustomize.py").write_text("""
import sys
def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("network access disabled")
sys.addaudithook(offline)
print("offline guard active")
""")
    root = tmp_path / "demo"
    # Let pytest run against either editable installs or a source checkout.
    env = dict(
        os.environ,
        TZ="Asia/Shanghai",
        PYTHONPATH=os.pathsep.join([str(tmp_path), str(Path(__file__).resolve().parents[1])]),
    )

    def cli(*args):
        return subprocess.run(
            [sys.executable, "-m", "fandral_health", *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    args = ("demo", "--out", str(root), "--split", "dev")
    assert "offline guard active" in cli(*args)
    data = json.loads((root / "metrics.json").read_text())
    assert "holdout" not in data and not data["isolation_failures"]
    assert data["scores"]["exact"]["rate"] == 1
    assert len(load(root / "scores.jsonl")) == len(load(root / "predictions.jsonl")) == 54
    assert not load(root / "failures.jsonl")
    reports = load(root / "imports.jsonl")
    assert len(reports) == 40 and [r["report_id"] for r in reports[:3]] == ["A02", "B01", "A01"]
    assert {r["report_id"] for r in reports if r["status"] == "needs_review"} == {
        "A04",
        "A05",
        "B02",
    }
    assert "减少 27 μmol/L" in (root / "index.html").read_text()
    freeze = (root / "freeze.json").read_bytes()
    before = (root / "predictions.jsonl").read_bytes()
    assert "成员 B" in cli(*args, "--member", "B")
    assert (root / "predictions.jsonl").read_bytes() == before
    assert (root / "freeze.json").read_bytes() == freeze
    assert load(root / "imports.jsonl") == reports
    html = (root / "index.html").read_text()
    assert "缺少第二次" in html and "inputs/B/B01.pdf#page=2" in html
    assert "A01" not in html and "inputs/A" not in html and "成员A" not in html
    assert '"delta": "-27"' in cli("ask", "--out", str(root), "--member", "A", "对比两次UA")
    db = sqlite3.connect(root / "archive.sqlite")
    assert db.execute("select count(*) from reports").fetchone()[0] == 40
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    db.close()
    # Tampering must not be silently overwritten on the next run.
    pdf = root / "inputs/A/A02.pdf"
    pdf.write_bytes(b"not a pdf")
    with pytest.raises(ValueError):
        demo(root, 42, "A", "dev")
    assert pdf.read_bytes() == b"not a pdf"


def test_non_experiment_directory_refused(tmp_path):
    (tmp_path / "index.html").write_text("keep")
    with pytest.raises(ValueError):
        demo(tmp_path, 42, "A", "dev")
    assert (tmp_path / "index.html").read_text() == "keep"
