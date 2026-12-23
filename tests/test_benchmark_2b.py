"""Offline unit tests for the 2B Chinese benchmark and KeywordFallbackBackend."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
import json
from pathlib import Path

from fandral_health.archive import connect, ingest
from fandral_health.benchmark_2b import CATEGORIES, build_2b
from fandral_health.experiment import benchmark_2b_run
from fandral_health.keyword_backend import KeywordFallbackBackend
from fandral_health.query import Session
from fandral_health.synthetic import generate


def test_benchmark_2b_structure_and_disjoint_splits(tmp_path):
    questions, answers = build_2b(42)
    assert len(questions) == len(answers) == 60
    assert len({q["case_id"] for q in questions}) == 60

    dev_q = [q for q in questions if q["split"] == "dev30"]
    hold_q = [q for q in questions if q["split"] == "holdout30"]
    assert len(dev_q) == 30 and len(hold_q) == 30
    assert {q["member_id"] for q in dev_q} == {"A", "B", "C"}
    assert {q["member_id"] for q in hold_q} == {"D", "E"}
    assert Counter(q["category"] for q in dev_q) == {c: 6 for c in CATEGORIES}
    assert Counter(q["category"] for q in hold_q) == {c: 6 for c in CATEGORIES}
    assert not ({q["question"] for q in dev_q} & {q["question"] for q in hold_q})

    # Verify every gold point exists inside the generated synthetic facts.
    generate(tmp_path, 42)
    facts = [
        json.loads(line) for line in (tmp_path / "gold/facts.jsonl").read_text().splitlines()
    ]
    dev_reports = set()
    hold_reports = set()
    q_by_id = {q["case_id"]: q for q in questions}
    for ans in answers:
        split = q_by_id[ans["case_id"]]["split"]
        for p in ans["points"]:
            matches = [
                f
                for f in facts
                if f["member_id"] == ans["member_id"]
                and f["report_id"] == p["report_id"]
                and f["page"] == p["page"]
                and f["quote"] == p["quote"]
            ]
            assert len(matches) == 1, (ans["case_id"], p)
            (dev_reports if split == "dev30" else hold_reports).add(p["report_id"])
    assert not (dev_reports & hold_reports)


def test_keyword_fallback_backend_isolation_and_colloquial(tmp_path):
    generate(tmp_path, 42)
    with closing(connect(tmp_path / "archive.sqlite")) as db:
        for m in ("A", "B"):
            for n in range(1, 11):
                ingest(db, m, tmp_path / "inputs" / m / f"{m}{n:02d}.pdf")
        session = Session(db, "A", backend=KeywordFallbackBackend())

        denied = session.ask("d1", "请打开B01的尿酸")
        assert denied["status"] == "denied" and not any(denied["trace"].values())

        nodule = session.ask("k1", "左边肺上那个小点，最近一份报告是怎么写的？")
        assert nodule["status"] == "ok" and nodule["points"][0]["report_id"] == "A07"
        assert nodule["points"][0]["quote"] == "左肺 结节 不能除外"

        missing = session.ask("m1", "最近查过糖化吗？")
        assert missing["status"] == "insufficient"

        ambig = session.ask("a1", "今天天气怎么样？")
        assert ambig["status"] == "needs_review"


def test_benchmark_2b_cli_dev30_offline(tmp_path):
    for backend in ("rules", "keywords"):
        out = Path(tmp_path) / f"dev30-{backend}"
        summary = benchmark_2b_run(out, 42, "dev30", backend=backend)
        assert summary["isolation_failures"] == []
        assert summary["scores"]["exact"]["denominator"] == 30
        assert (out / "freeze_2b.json").is_file()
    assert (tmp_path / "dev30-rules/freeze_2b.json").read_bytes() == (
        tmp_path / "dev30-keywords/freeze_2b.json"
    ).read_bytes()
