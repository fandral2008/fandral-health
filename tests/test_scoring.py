from copy import deepcopy

import pytest

from fandral_health.scoring import score


def fixture():
    points = [
        dict(
            date=d,
            value=v,
            unit="u",
            report_id=r,
            page=2,
            quote=f"结果 {v} u",
            site="肺",
            side="左",
            polarity="阴性",
        )
        for d, v, r in [("2026-01-01", "3.5", "A1"), ("2026-02-01", "4.5", "A2")]
    ]
    g = dict(
        case_id="a",
        member_id="A",
        kind="trend",
        metric="指标",
        status="ok",
        points=points,
        delta="1",
        reason=None,
    )
    p = deepcopy(g)
    p["trace"] = {s: ["A1", "A2"] for s in ("candidates", "context", "citations", "cache")}
    facts = [dict(p, member_id="A", metric="指标") for p in points]
    return [g], [p], facts, deepcopy(facts)


def test_perfect_and_no_mutation():
    args = fixture()
    before = deepcopy(args)
    metrics, rows = score(*args)
    assert rows == [dict(case_id="a", passed=True, errors=[])]
    assert metrics["exact"]["rate"] == 1
    assert metrics["trend"]["rate"] == 1
    assert metrics["citation_recall"]["rate"] == 1
    assert metrics["citation_precision"]["rate"] == 1
    assert args == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("page", 1),
        ("value", "35"),
        ("unit", "mg/dL"),
        ("side", "右"),
        ("polarity", "阳性"),
        ("quote", "伪造原文"),
        ("report_id", "UNKNOWN"),
        ("date", None),
    ],
)
def test_injected_point_errors(field, value):
    args = fixture()
    args[1][0]["points"][0][field] = value
    metrics, rows = score(*args)
    assert not rows[0]["passed"]
    assert metrics["exact"]["failures"] == ["a"]
    assert metrics["citation_recall"]["rate"] < 1


@pytest.mark.parametrize("stage", ["candidates", "context", "citations", "cache"])
def test_cross_member_trace(stage):
    args = fixture()
    args[2].append(dict(args[2][0], report_id="B1", member_id="B"))
    args[1][0]["trace"][stage].append("B1")
    metrics, rows = score(*args)
    assert not rows[0]["passed"]
    assert metrics["isolation_" + stage]["rate"] == 0


def test_cross_member_answer():
    args = fixture()
    args[1][0]["member_id"] = "B"
    assert not score(*args)[1][0]["passed"]


def test_missing_duplicate_unknown_and_extra_points():
    args = fixture()
    metrics, rows = score(args[0], [], args[2], args[3])
    assert not rows[0]["passed"]
    assert metrics["citation_recall"]["rate"] == 0
    args[1].append(deepcopy(args[1][0]))
    assert not score(*args)[1][0]["passed"]
    args = fixture()
    args[1].append(dict(args[1][0], case_id="unknown"))
    assert any(r["case_id"] == "unknown" and not r["passed"] for r in score(*args)[1])
    args = fixture()
    args[1][0]["points"].append(deepcopy(args[1][0]["points"][0]))
    assert not score(*args)[1][0]["passed"]


def test_order_delta_and_missing_citation():
    for change in ("order", "delta", "citation"):
        args = fixture()
        p = args[1][0]
        if change == "order":
            p["points"].reverse()
        elif change == "delta":
            p["delta"] = "-1"
        else:
            del p["points"][0]["quote"]
        assert not score(*args)[1][0]["passed"]


@pytest.mark.parametrize("field", ["value", "unit", "side", "polarity"])
def test_extraction_fields_and_missing(field):
    args = fixture()
    args[3][0][field] = "wrong"
    metrics, _ = score(*args)
    assert metrics["extraction_" + field]["rate"] == 0.5
    args = fixture()
    args[3].pop()
    assert score(*args)[0]["extraction_value"]["rate"] == 0.5


def test_extraction_extra():
    args = fixture()
    args[3].append(deepcopy(args[3][0]))
    assert score(*args)[0]["extraction_extra"]["numerator"] == 1


@pytest.mark.parametrize("status", ["insufficient", "incomparable", "needs_review", "denied"])
def test_non_ok_and_reason(status):
    args = fixture()
    for item in (args[0][0], args[1][0]):
        item.update(status=status, delta=None, reason="资料原因")
    assert score(*args)[1][0]["passed"]
    args[1][0]["reason"] = "另一种表述"
    assert score(*args)[1][0]["passed"]
    args[1][0]["reason"] = ""
    assert not score(*args)[1][0]["passed"]


def test_incomparable_subtraction_and_refusals():
    args = fixture()
    args[0][0].update(status="incomparable", delta=None, reason="单位不同")
    assert score(*args)[0]["incomparable"]["rate"] == 0
    assert score(*args)[0]["unsupported_answer"]["numerator"] == 1
    args = fixture()
    args[1][0].update(status="insufficient", delta=None, reason="没有资料")
    assert score(*args)[0]["answerable_refusal"]["numerator"] == 1


def test_zero_denominators_and_decimal_equivalence():
    metrics, rows = score([], [], [], [])
    assert not rows
    assert all(m["denominator"] == 0 and m["rate"] is None for m in metrics.values())
    args = fixture()
    args[1][0]["delta"] = "1.00"
    args[1][0]["points"][0]["value"] = "3.50"
    assert score(*args)[1][0]["passed"]


def test_unknown_trace_and_nonfinite_decimal():
    args = fixture()
    args[1][0]["trace"]["cache"].append("missing")
    assert not score(*args)[1][0]["passed"]
    args = fixture()
    args[1][0]["points"][0]["value"] = "NaN"
    assert not score(*args)[1][0]["passed"]


def test_extended_trace_stage_and_duplicate_answer_leak():
    args = fixture()
    args[2].append(dict(args[2][0], report_id="B1", member_id="B"))
    args[1][0]["trace"]["retrieval"] = ["B1"]
    metrics, rows = score(*args)
    assert metrics["isolation_trace"]["rate"] == 0
    assert not rows[0]["passed"]
    args = fixture()
    args[2].append(dict(args[2][0], report_id="B1", member_id="B"))
    other = deepcopy(args[1][0])
    other["trace"]["context"] = ["B1"]
    args[1].append(other)
    assert score(*args)[0]["isolation_context"]["failures"] == ["a"]


def test_latest_conflict_and_extraction_key_mismatch():
    args = fixture()
    for item in (args[0][0], args[1][0]):
        item.update(kind="latest", points=[item["points"][-1]], delta=None)
    metrics, rows = score(*args)
    assert rows[0]["passed"] and metrics["trend"]["rate"] is None
    args = fixture()
    args[0][0].update(status="needs_review", delta=None, reason="冲突")
    assert score(*args)[0]["conflict_unreviewed"]["numerator"] == 1
    args = fixture()
    args[3][0]["date"] = "2020-01-01"
    metrics, _ = score(*args)
    assert metrics["extraction_value"]["rate"] == 0.5
    assert metrics["extraction_extra"]["numerator"] == 1


def test_side_pair_order_nullable_fields_and_unasked_evidence():
    gold, preds, facts, _ = fixture()
    left = dict(facts[0], value=None, unit=None, quote="左肺 结节 未见")
    right = dict(left, side="右", quote="右肺 结节 未见")
    m, _ = score([], [], [left, right], [right, left])
    assert m["extraction_value"]["denominator"] == 0
    assert m["extraction_side"]["numerator"] == 2
    assert m["extraction_evidence"]["rate"] == 1
    m, _ = score([], [], [left, right], [dict(left, page=1)])
    assert m["extraction_evidence"]["numerator"] == 0
    assert m["extraction_side"]["rate"] == 0.5


def test_explanation_leaks_even_if_facts_are_right():
    args = fixture()
    args[1][0]["reason"] = "参照B01可见"
    args[2].append(dict(args[2][0], report_id="B01", member_id="B"))
    assert score(*args)[0]["isolation_answer"]["failures"] == ["a"]
