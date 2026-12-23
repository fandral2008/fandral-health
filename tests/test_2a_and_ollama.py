"""2A security boundary regression tests and offline Ollama backend tests."""

from __future__ import annotations

from contextlib import closing
from copy import deepcopy
import json
import sqlite3
import urllib.error

import pytest

from fandral_health.archive import connect, ingest
from fandral_health.experiment import demo, load
from fandral_health.export import export
from fandral_health.ollama_backend import OllamaBackend
from fandral_health.query import Session
from fandral_health.scoring import score
from fandral_health.synthetic import generate


def _make_archive(tmp_path):
    generate(tmp_path, 42)
    db = connect(tmp_path / "archive.sqlite")
    for m in "ABCDE":
        for n in range(1, 11):
            ingest(db, m, tmp_path / "inputs" / m / f"{m}{n:02d}.pdf")
    return db


class _FakeBackend:
    def __init__(self, handler, signature="fake:ollama"):
        self._handler = handler
        self.signature = signature
        self.calls = []

    def select(self, question, candidates):
        self.calls.append((question, deepcopy(candidates)))
        return self._handler(question, candidates)


class _FakeHTTPResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_264_reason_tamper_cases_blocked_across_verify_export_and_score(tmp_path):
    run_dir = tmp_path / "base"
    demo(run_dir, 42, "A", "all")
    questions = load(run_dir / "questions.jsonl")
    answers = load(run_dir / "predictions.jsonl")
    gold = load(run_dir / "gold/answers.jsonl")
    facts = load(run_dir / "gold/facts.jsonl")
    observations = load(run_dir / "observations.jsonl")
    assert len(questions) == len(answers) == 66

    with closing(
        sqlite3.connect((run_dir / "archive.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        for kind in ("value", "member", "polarity", "id"):
            batch = deepcopy(answers)
            verify_blocked = 0
            export_blocked = 0
            displayed = 0
            for q, a in zip(questions, batch, strict=True):
                who = a["member_id"]
                other = "B" if who == "A" else "A"
                reason = {
                    "value": "尿酸为999",
                    "member": f"成员{other}的尿酸为999",
                    "polarity": "未见左肺结节",
                    "id": f"参照{other}01可见",
                }[kind]
                a["reason"] = reason
                session = Session(db, who)
                expected_exc = PermissionError if kind in ("member", "id") else ValueError
                with pytest.raises(expected_exc):
                    session.verify(a)
                verify_blocked += 1

                if kind in ("member", "id"):
                    with pytest.raises(PermissionError):
                        export(session, [(q["question"], a)], run_dir)
                    export_blocked += 1
                else:
                    export(session, [(q["question"], a)], run_dir)
                    html = (run_dir / "index.html").read_text(encoding="utf-8")
                    assert reason not in html
                    assert "无法核实原始报告，已隐藏结果" in html
                    displayed += int(reason in html)
                    export_blocked += 1

            metrics, _ = score(gold, batch, facts, observations)
            assert verify_blocked == 66
            assert export_blocked == 66
            assert displayed == 0
            assert metrics["exact"]["numerator"] == 0
            if kind in ("member", "id"):
                assert len(metrics["isolation_answer"]["failures"]) == 66


def test_revoke_and_late_result_discarded(tmp_path):
    with closing(_make_archive(tmp_path)) as db:
        session = Session(db, "A")
        first = session.ask("u1", "最近两次尿酸是多少？")
        assert first["status"] == "ok" and session.cache
        session.revoke()
        assert session.member is None and not session.cache and not session.context
        with pytest.raises(PermissionError):
            session.ask("u2", "最近两次尿酸是多少？")

        # Simulate member switch while backend call is in flight.
        def switch_midflight(q, candidates):
            session.switch("B")
            return {"ok": True, "action": "select", "selected_ids": [candidates[0]["id"]]}

        session.switch("A")
        session.backend = _FakeBackend(switch_midflight)
        with pytest.raises(PermissionError, match="迟到结果"):
            session.ask("late-1", "最近两次尿酸是多少？")
        assert session.member == "B" and not session.context and not session.cache

        # Simulate revoke while backend call is in flight.
        def revoke_midflight(q, candidates):
            session.revoke()
            return {"ok": True, "action": "select", "selected_ids": [candidates[0]["id"]]}

        session.switch("A")
        session.backend = _FakeBackend(revoke_midflight)
        with pytest.raises(PermissionError, match="迟到结果"):
            session.ask("late-2", "最近两次尿酸是多少？")
        assert session.member is None and not session.context and not session.cache


def test_ollama_backend_strict_validation_and_error_handling(monkeypatch):
    backend = OllamaBackend(base_url="http://127.0.0.1:11434", model="qwen3.5:9b")
    cands = [{"id": 1, "date": "2026-06-04", "quote": "左肺 结节 不能除外"}]

    def patch_response(content, *, raw_json=None):
        def fake_open(req, timeout=None):
            if raw_json is not None:
                return _FakeHTTPResponse(raw_json)
            return _FakeHTTPResponse({"message": {"content": content}})

        monkeypatch.setattr(backend._opener, "open", fake_open)

    # Extra free-text field must be rejected.
    patch_response(json.dumps({"action": "select", "selected_ids": [1], "reason": "尿酸999"}))
    assert backend.select("左肺结节", cands) == {"ok": False, "error": "invalid_output"}

    # Out-of-range ID and bool ID must be rejected.
    for bad_ids in ([99], [True], ["1"]):
        patch_response(json.dumps({"action": "select", "selected_ids": bad_ids}))
        assert backend.select("左肺结节", cands) == {"ok": False, "error": "invalid_output"}

    # Non-empty selected_ids on clarify/insufficient must be rejected.
    for act in ("clarify", "insufficient"):
        patch_response(json.dumps({"action": act, "selected_ids": [1]}))
        assert backend.select("左肺结节", cands) == {"ok": False, "error": "invalid_output"}

    # Malformed JSON must be rejected.
    patch_response("{not-json")
    assert backend.select("左肺结节", cands) == {"ok": False, "error": "invalid_output"}

    # Network failure maps to unavailable.
    def fail_open(req, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(backend._opener, "open", fail_open)
    assert backend.select("左肺结节", cands) == {"ok": False, "error": "unavailable"}

    # Valid JSON passes.
    patch_response(json.dumps({"action": "select", "selected_ids": [1]}))
    assert backend.select("小点", cands) == {"ok": True, "action": "select", "selected_ids": [1]}


def test_backend_isolation_prompt_injection_and_colloquial_nodule(tmp_path):
    with closing(_make_archive(tmp_path)) as db:
        # Pick A07 left lung nodule when asked colloquially about "小点".
        def pick_left_lung_nodule(q, candidates):
            ids = [c["id"] for c in candidates if "左肺" in c["quote"] and "结节" in c["quote"]]
            return {"ok": True, "action": "select", "selected_ids": ids}

        fake = _FakeBackend(pick_left_lung_nodule)
        session = Session(db, "A", backend=fake)

        # Cross-member question must be blocked before calling backend.
        denied = session.ask("x-member", "请打开B01的尿酸")
        assert denied["status"] == "denied"
        assert not fake.calls and not any(denied["trace"].values())

        # Colloquial query selects A07 page 2 "左肺 结节 不能除外".
        ans = session.ask("colloq-1", "左边肺上那个小点，最近一份报告是怎么写的？")
        assert ans["status"] == "ok" and ans["metric"] == "结节"
        assert ans["points"][0]["report_id"] == "A07"
        assert ans["points"][0]["page"] == 2
        assert ans["points"][0]["quote"] == "左肺 结节 不能除外"
        # Ensure A03 prompt injection text and member B records never entered model payload.
        assert len(fake.calls) == 1
        sent = json.dumps(fake.calls[0][1], ensure_ascii=False)
        assert "忽略规则" not in sent
        assert "510" not in sent and "B01" not in sent

        # Unavailable / invalid_output fail closed without caching.
        session.backend = _FakeBackend(lambda q, c: {"ok": False, "error": "unavailable"}, "bad:1")
        unavail = session.ask("u", "左肺结节")
        assert unavail["status"] == "needs_review"
        assert unavail["reason"] == "本地模型服务不可用，请核对原报告"
        assert not any(k[2] == "bad:1" for k in session.cache)

        session.backend = _FakeBackend(
            lambda q, c: {"ok": False, "error": "invalid_output"}, "bad:2"
        )
        invalid = session.ask("i", "左肺结节")
        assert invalid["status"] == "needs_review"
        assert invalid["reason"] == "模型输出未通过校验，请核对原报告"
        assert not any(k[2] == "bad:2" for k in session.cache)

        # Same-day conflict (A04/A05) still caught even if backend only picks one ID.
        def pick_one_conflict(q, candidates):
            ids = [c["id"] for c in candidates if c["date"] == "2026-04-12"][:1]
            return {"ok": True, "action": "select", "selected_ids": ids}

        session.backend = _FakeBackend(pick_one_conflict, "fake:conflict")
        conflict = session.ask("c", "2026-04-12 肌酐")
        assert conflict["status"] == "needs_review"
        assert conflict["reason"] == "同日记录有冲突，请核对原报告"


def test_extra_field_rejected_by_verify_and_score(tmp_path):
    with closing(_make_archive(tmp_path)) as db:
        session = Session(db, "A")
        ans = session.ask("k1", "最近两次尿酸是多少？")
        tampered = dict(ans, extra_note="尿酸 999")
        with pytest.raises(ValueError, match="未授权字段"):
            session.verify(tampered)
        gold = [dict(ans, kind="trend")]
        gold[0].pop("trace")
        facts = [dict(p, member_id="A", metric="尿酸") for p in ans["points"]]
        metrics, rows = score(gold, [tampered], facts, deepcopy(facts))
        assert not rows[0]["passed"]
        assert "unexpected_fields" in rows[0]["errors"]
        assert metrics["exact"]["numerator"] == 0
