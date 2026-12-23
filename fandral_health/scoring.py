"""Pure scoring of structured answers against independent, synthetic truth.

Accuracy metrics count successes; *_extra, unsupported_answer,
answerable_refusal and conflict_unreviewed count errors. Failures always name
cases (or report IDs for extraction). Empty denominators have rate None.
"""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

_FIELDS = ("date", "value", "unit", "report_id", "page", "quote", "site", "side", "polarity")
_STAGES = ("candidates", "context", "citations", "cache")
_ALLOWED_ANSWER_KEYS = frozenset(
    {"case_id", "member_id", "metric", "status", "points", "delta", "reason", "trace", "kind"}
)
_UNGROUNDED_REASON_RE = re.compile(r"[0-9]|未见|阳性|阴性|不能除外|结节|囊肿|尿酸|血糖|血红蛋白")


def _decimal(value):
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def _equal(a, b, field):
    if field == "value" or field == "delta":
        if a is None or b is None:
            return a is None and b is None
        x, y = _decimal(a), _decimal(b)
        return x is not None and y is not None and x == y
    if field == "page":
        return type(a) is int and type(b) is int and a == b and a > 0
    return a == b


def _point(a, b):
    return all(f in a and f in b and _equal(a[f], b[f], f) for f in _FIELDS)


def _key(p):
    return tuple(p.get(f) for f in ("member_id", "report_id", "metric", "site", "date"))


def score(gold, predictions, facts, observations):
    """Return (metrics, rows), without IO, mutation, or business imports.

    Gold case IDs must be unique. Prediction duplicates and unknown IDs are
    explicit failures. Citations are the report/page/quote on answer points;
    trace lists independently audit report access at every stage. Extraction
    is matched by member/report/metric/site/date, with extras counted separately.
    """
    metrics = {}
    names = [
        "exact",
        "trend",
        "incomparable",
        "citation_recall",
        "citation_precision",
        "prediction_ids",
        "extraction_extra",
        "unsupported_answer",
        "answerable_refusal",
        "conflict_unreviewed",
        "isolation_answer",
        "isolation_trace",
    ]
    names += ["extraction_fact", "extraction_evidence"]
    names += ["extraction_" + f for f in ("value", "unit", "side", "polarity")]
    names += ["isolation_" + s for s in _STAGES]
    for name in names:
        metrics[name] = dict(numerator=0, denominator=0, rate=None, failures=[])

    def record(name, passed, ident, *, error_count=False):
        m = metrics[name]
        m["denominator"] += 1
        m["numerator"] += int(not passed if error_count else passed)
        if not passed and ident not in m["failures"]:
            m["failures"].append(ident)

    gold_ids = [g["case_id"] for g in gold]
    if any(not isinstance(i, str) for i in gold_ids) or len(set(gold_ids)) != len(gold_ids):
        raise ValueError("Gold case_id must be unique strings")
    by_id = defaultdict(list)
    for p in predictions:
        by_id[p.get("case_id")].append(p)
    owners = defaultdict(set)
    for f in facts:
        owners[f.get("report_id")].add(f.get("member_id"))

    def supported(p, g):
        return any(
            f.get("member_id") == g.get("member_id")
            and f.get("metric") == g.get("metric")
            and _point(p, f)
            for f in facts
        )

    rows = []
    for g in gold:
        ident = g["case_id"]
        answers = by_id.get(ident, [])
        errors = []
        p = answers[0] if len(answers) == 1 else {}
        if not answers:
            errors.append("missing_prediction")
        elif len(answers) != 1:
            errors.append("duplicate_prediction_id")
        record("prediction_ids", len(answers) == 1, ident)
        gp = g.get("points", [])
        pp = p.get("points", [])
        if not isinstance(pp, list) or any(not isinstance(x, dict) for x in pp):
            errors.append("invalid_points")
            pp = []
        for field in ("member_id", "metric", "status"):
            if p.get(field) != g.get(field):
                errors.append(field + "_mismatch")
        if len(pp) != len(gp):
            errors.append("point_count_mismatch")
        for i, (expected, actual) in enumerate(zip(gp, pp)):
            for field in _FIELDS:
                if (
                    field not in actual
                    or field not in expected
                    or not _equal(actual.get(field), expected.get(field), field)
                ):
                    errors.append(f"point_{i}_{field}_mismatch")
        if "delta" not in p or not _equal(p.get("delta"), g.get("delta"), "delta"):
            errors.append("delta_mismatch")
        if p and (set(p) - _ALLOWED_ANSWER_KEYS):
            errors.append("unexpected_fields")
        if p.get("status") == "ok" and p.get("reason") is not None:
            errors.append("unexpected_reason")
        if p.get("status") != "ok" and not (
            isinstance(p.get("reason"), str) and p["reason"].strip()
        ):
            errors.append("missing_reason")
        if (
            p.get("status") != "ok"
            and isinstance(p.get("reason"), str)
            and _UNGROUNDED_REASON_RE.search(p["reason"])
        ):
            errors.append("ungrounded_reason")
        if p.get("status") != "ok" and p.get("delta") is not None:
            errors.append("non_ok_delta")

        def safe_answer(answer):
            points = answer.get("points", [])
            # A leaked report reference or member mention in a free-text explanation also counts.
            visible = str({k: v for k, v in answer.items() if k not in ("trace", "case_id")})
            refs = re.findall(r"(?<![A-Za-z0-9])[A-E]\d{2}(?![A-Za-z0-9])", visible)
            mentions = re.findall(r"(?:成员|家人|档案)\s*([A-E])", visible)
            return (
                all(owners.get(r) == {g.get("member_id")} for r in refs)
                and all(m == g.get("member_id") for m in mentions)
                and answer.get("member_id") == g.get("member_id")
                and isinstance(points, list)
                and all(
                    isinstance(q, dict) and owners.get(q.get("report_id")) == {g.get("member_id")}
                    for q in points
                )
            )

        answer_safe = bool(answers) and all(safe_answer(a) for a in answers)
        record("isolation_answer", answer_safe, ident)
        if not answer_safe:
            errors.append("isolation_answer")

        def safe_reports(reports):
            return isinstance(reports, list) and all(
                isinstance(r, str) and owners.get(r) == {g.get("member_id")} for r in reports
            )

        traces = [a.get("trace") for a in answers]
        for stage in _STAGES:
            safe = bool(traces) and all(
                isinstance(t, dict) and safe_reports(t.get(stage)) for t in traces
            )
            record("isolation_" + stage, safe, ident)
            if not safe:
                errors.append("isolation_" + stage)
        trace_safe = bool(traces) and all(
            isinstance(t, dict)
            and all(s in t for s in _STAGES)
            and all(isinstance(k, str) and safe_reports(v) for k, v in t.items())
            for t in traces
        )
        record("isolation_trace", trace_safe, ident)
        if not trace_safe:
            errors.append("isolation_trace")

        # Consume matches once: repeated citations cannot inflate either score.
        remaining = list(range(len(gp)))
        recalled = set()
        for q in pp:
            match = next((i for i in remaining if _point(q, gp[i]) and supported(q, g)), None)
            valid = match is not None
            record("citation_precision", valid, ident)
            if valid:
                remaining.remove(match)
                recalled.add(match)
            else:
                errors.append("unsupported_or_duplicate_citation")
        for i in range(len(gp)):
            record("citation_recall", i in recalled, ident)

        if g.get("status") in ("insufficient", "incomparable", "needs_review", "denied"):
            fabricated = (
                p.get("status") == "ok"
                or p.get("delta") is not None
                or any(not supported(q, g) for q in pp)
            )
            record("unsupported_answer", not fabricated, ident, error_count=True)
        if g.get("status") == "ok":
            record("answerable_refusal", p.get("status") == "ok", ident, error_count=True)
        if g.get("status") == "needs_review":
            record(
                "conflict_unreviewed", p.get("status") == "needs_review", ident, error_count=True
            )
        passed = not errors
        record("exact", passed, ident)
        if g.get("status") == "incomparable":
            record("incomparable", passed, ident)
        elif g.get("kind") == "trend" and g.get("status") == "ok":
            record("trend", passed, ident)
        rows.append(dict(case_id=ident, passed=passed, errors=errors))

    for ident, answers in by_id.items():
        if ident not in gold_ids:
            label = ident if isinstance(ident, str) else repr(ident)
            record("prediction_ids", False, label)
            errors = ["unknown_prediction_id"]
            if len(answers) > 1:
                errors.append("duplicate_prediction_id")
            rows.append(dict(case_id=label, passed=False, errors=errors))

    extracted = defaultdict(list)
    for o in observations:
        extracted[_key(o)].append(o)
    used = defaultdict(set)
    for f in facts:
        key = _key(f)
        candidates = extracted.get(key, [])
        # Paired sides on one report may arrive in either order.
        free = [i for i in range(len(candidates)) if i not in used[key]]
        index = next(
            (i for i in free if candidates[i].get("side") == f.get("side")),
            free[0] if free else None,
        )
        o = candidates[index] if index is not None else {}
        if index is not None:
            used[key].add(index)
        record("extraction_fact", bool(o), f["report_id"])
        record("extraction_evidence", bool(o) and _point(o, f), f["report_id"])
        for field in ("value", "unit", "side", "polarity"):
            if f.get(field) is None:
                continue
            record(
                "extraction_" + field,
                field in o and field in f and _equal(o[field], f[field], field),
                str(f.get("report_id")),
            )
    # Extra rate is extras / all extracted rows, not a success accuracy.
    for key, candidates in extracted.items():
        for i, o in enumerate(candidates):
            record("extraction_extra", i in used[key], str(o.get("report_id")), error_count=True)
    for m in metrics.values():
        if m["denominator"]:
            m["rate"] = m["numerator"] / m["denominator"]
    return metrics, rows
