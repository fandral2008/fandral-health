"""Offline coordinator. Only this layer sees both independent truth and predictions."""

from collections import Counter
from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
from time import perf_counter

from .archive import connect, ingest
from .benchmark_2b import CATEGORIES, build_2b
from .export import export
from .keyword_backend import KeywordFallbackBackend
from .ollama_backend import OllamaBackend
from .query import Session, point
from .scoring import score
from .synthetic import generate

DATASET = "zh-text-1"
CODE = Path(__file__).parent
RULE_FILES = ("archive.py", "query.py")


def digest(paths, root):
    result = sha256()
    for p in sorted(paths):
        result.update(p.relative_to(root).as_posix().encode())
        result.update(sha256(p.read_bytes()).digest())
    return result.hexdigest()


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_lines(path, rows):
    with path.open("w", encoding="utf-8") as fp:
        for row in rows:
            fp.write(json.dumps(row, ensure_ascii=False) + "\n")


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def prepare(root, seed, split, *, backend="rules", model=None):
    """Reject unrelated directories, symlinks and changing an existing experiment in place."""
    marker = root / "experiment.json"
    identity = {"dataset": DATASET, "seed": seed, "split": split}
    if backend != "rules":
        identity.update(backend=backend, model=model)
    root.mkdir(exist_ok=True, parents=True)
    if root.is_symlink() or any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("请使用无符号链接的独立实验目录")
    if any(root.iterdir()) and (not marker.is_file() or json.loads(marker.read_text()) != identity):
        raise ValueError("请为本次实验选择新目录，已有文件或种子、分组不匹配")
    if not marker.exists():
        dump(marker, identity)
        generate(root, seed)
    paths = [root / "inputs" / m / f"{m}{n:02d}.pdf" for m in "ABCDE" for n in range(1, 11)]
    corpus = paths + [
        root / "questions.jsonl",
        root / "gold/answers.jsonl",
        root / "gold/facts.jsonl",
    ]
    if any(not p.is_file() for p in corpus):
        raise ValueError("合成资料不完整，请使用新目录重建")
    freeze = {
        "rules_sha256": digest([CODE / f for f in RULE_FILES], CODE),
        "source_sha256": digest([*CODE.glob("*.py"), CODE / "report.css"], CODE),
        "dataset_sha256": digest(corpus, root),
        "questions_sha256": digest(corpus[-3:], root),
    }
    lock = root / "freeze.json"
    if lock.exists() and json.loads(lock.read_text()) != freeze:
        raise ValueError("实验版本已变化，请使用新的输出目录")
    if not lock.exists():
        dump(lock, freeze)
    return paths, freeze


def predict(db, questions, *, backend_obj=None):
    session = None
    predictions, elapsed = [], []
    for q in questions:
        if session is None:
            session = Session(db, q["member_id"], backend=backend_obj)
        elif session.member != q["member_id"]:
            session.switch(q["member_id"])
        start = perf_counter()
        answer = session.ask(q["case_id"], q["question"])
        elapsed.append((perf_counter() - start) * 1000)
        predictions.append(answer)
    return predictions, elapsed


def evaluate(
    root,
    members,
    reports,
    observations,
    questions,
    predictions,
    performance,
    freeze,
    links,
    *,
    model_info=None,
):
    def subset(data, chosen):
        return [r for r in data if r["member_id"] in chosen]

    answers = load(root / "gold/answers.jsonl")
    facts = load(root / "gold/facts.jsonl")
    gold = subset(answers, members)
    if Counter(q["case_id"] for q in questions) != Counter(g["case_id"] for g in gold):
        raise ValueError("题目与标准答案编号不一致")
    metrics, rows = score(gold, predictions, subset(facts, members), observations)
    failures = [r for r in rows if not r["passed"]]
    save_lines(root / "scores.jsonl", rows)
    save_lines(root / "failures.jsonl", failures)
    summary = {
        "dataset": DATASET,
        **freeze,
        "performance": performance,
        "reports": dict(Counter(r["status"] for r in reports)),
        "observations": len(observations),
        "scores": metrics,
        "export": links,
        "model": model_info,
        "vector": None,
        "gold_context_generation": None,
    }
    for name, group in (("development", "ABCD"), ("holdout", "E")):
        if group in members:
            ids = {q["case_id"] for q in subset(questions, group)}
            per_group, _ = score(
                subset(answers, group),
                [p for p in predictions if p["case_id"] in ids],
                subset(facts, group),
                subset(observations, group),
            )
            summary[name] = per_group
    isolation = {i for k, v in metrics.items() if k.startswith("isolation_") for i in v["failures"]}
    summary["isolation_failures"] = sorted(isolation)
    ownership = {r["report_id"]: r["member_id"] for r in reports}
    wrong = [rid for rid in links["reports"] if ownership.get(rid) != links["member_id"]]
    metrics["isolation_export"] = dict(
        numerator=len(links["reports"]) - len(wrong),
        denominator=len(links["reports"]),
        failures=wrong,
        rate=1 - len(wrong) / len(links["reports"]) if links["reports"] else None,
    )
    summary["isolation_failures"].extend(wrong)
    dump(root / "metrics.json", summary)
    return summary


def demo(
    root: Path,
    seed: int,
    member: str,
    split: str,
    *,
    backend: str = "rules",
    ollama_url: str = "http://127.0.0.1:11434",
    model: str = "qwen3.5:9b",
):
    members = "ABCD" if split == "dev" else "ABCDE"
    if member not in tuple(members):
        raise ValueError("所选成员不在本次实验中")
    backend_obj = None
    model_info = None
    if backend == "ollama":
        backend_obj = OllamaBackend(base_url=ollama_url, model=model)
        model_info = backend_obj.metadata()
    elif backend != "rules":
        raise ValueError("不支持的后端")
    paths, freeze = prepare(root, seed, split, backend=backend, model=model if backend_obj else None)
    paths = [p for p in paths if p.parent.name in members]
    random.Random(seed).shuffle(paths)
    order = ["A02", "B01", "A01"]
    paths.sort(key=lambda p: order.index(p.stem) if p.stem in order else len(order))
    questions = [q for q in load(root / "questions.jsonl") if q["member_id"] in members]
    start = perf_counter()
    with closing(connect(root / "archive.sqlite")) as db:
        for path in paths:
            ingest(db, path.parent.name, path)
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("归档关联校验失败")
        # Read final states: later imports can put earlier reports into review.
        catalog = {r["report_id"]: dict(r) for r in db.execute("SELECT * FROM reports")}
        if set(catalog) != {p.stem for p in paths}:
            raise ValueError("导入报告不完整或混入额外文件")
        reports = [catalog[p.stem] for p in paths]
        observations = [
            dict(point(r), member_id=r["member_id"], metric=r["metric"])
            for r in db.execute("""SELECT o.*, r.exam_date AS date FROM observations o
                            JOIN reports r USING(member_id,report_id)
                            ORDER BY o.member_id,o.report_id,o.page,o.ordinal""")
        ]
        save_lines(root / "imports.jsonl", reports)
        save_lines(root / "observations.jsonl", observations)
        save_lines(
            root / "review.jsonl", (dict(r) for r in db.execute("SELECT * FROM review_queue"))
        )
        archive_ms = (perf_counter() - start) * 1000
        predictions, times = predict(db, questions, backend_obj=backend_obj)
        save_lines(root / "predictions.jsonl", predictions)
        items = [
            (q["question"], p)
            for q, p in zip(questions, predictions, strict=True)
            if q["member_id"] == member
        ]
        linked = export(Session(db, member), items, root)
        links = {"member_id": member, "reports": linked}
    performance = dict(
        device=platform.machine(),
        os=platform.system(),
        os_release=platform.release(),
        python=platform.python_version(),
        sqlite=sqlite3.sqlite_version,
        packages={k: version(k) for k in ("reportlab", "pypdf")},
        backend=backend,
        ollama_url=ollama_url if backend_obj else None,
        model_file=model_info["digest"] if model_info else None,
        model=model_info["model"] if model_info else None,
        quantization=model_info["quantization_level"] if model_info else None,
        context_length=model_info["context_length"] if model_info else None,
        cold_start_ms=None,
        archive_ms=archive_ms,
        samples=len(times),
        median_ms=median(times),
        p95_ms=sorted(times)[math.ceil(len(times) * 0.95) - 1],
        first_query_ms=times[0],
        latencies_ms=times,
    )
    return evaluate(
        root,
        members,
        reports,
        observations,
        questions,
        predictions,
        performance,
        freeze,
        links,
        model_info=model_info,
    )


def benchmark_2b_run(
    root: Path,
    seed: int,
    split: str,
    *,
    backend: str = "rules",
    ollama_url: str = "http://127.0.0.1:11434",
    model: str = "qwen3.5:9b",
):
    """Run the 2B Chinese benchmark (dev30 / holdout30 / all60) in a clean experiment directory."""
    if split not in ("dev30", "holdout30", "all60"):
        raise ValueError("不支持的 2B 分组")
    backend_obj = None
    model_info = None
    if backend == "keywords":
        backend_obj = KeywordFallbackBackend()
    elif backend == "ollama":
        backend_obj = OllamaBackend(base_url=ollama_url, model=model)
        model_info = backend_obj.metadata()
    elif backend != "rules":
        raise ValueError("不支持的后端")

    marker = root / "experiment_2b.json"
    identity = {
        "benchmark": "2B-zh-60",
        "dataset": DATASET,
        "seed": seed,
        "split": split,
        "backend": backend,
        "model": model if backend == "ollama" else None,
    }
    root.mkdir(exist_ok=True, parents=True)
    if root.is_symlink() or any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("请使用无符号链接的独立实验目录")
    if any(root.iterdir()) and (not marker.is_file() or json.loads(marker.read_text()) != identity):
        raise ValueError("请为本次 2B 实验选择新目录")
    if not marker.exists():
        dump(marker, identity)
        generate(root, seed)

    all_q, all_a = build_2b(seed)
    save_lines(root / "questions_2b.jsonl", all_q)
    (root / "gold_2b").mkdir(exist_ok=True)
    save_lines(root / "gold_2b/answers.jsonl", all_a)
    dev_ids = {q["case_id"] for q in all_q if q["split"] == "dev30"}
    holdout_ids = {q["case_id"] for q in all_q if q["split"] == "holdout30"}
    chosen_ids = dev_ids if split == "dev30" else holdout_ids if split == "holdout30" else (dev_ids | holdout_ids)
    questions = [q for q in all_q if q["case_id"] in chosen_ids]
    gold = [a for a in all_a if a["case_id"] in chosen_ids]

    paths = [root / "inputs" / m / f"{m}{n:02d}.pdf" for m in "ABCDE" for n in range(1, 11)]
    freeze = {
        "rules_sha256": digest([CODE / f for f in RULE_FILES], CODE),
        "source_sha256": digest([*CODE.glob("*.py"), CODE / "report.css"], CODE),
        "corpus_sha256": digest(paths + [root / "gold/facts.jsonl"], root),
        "dev30_sha256": sha256(
            json.dumps([q for q in all_q if q["split"] == "dev30"], ensure_ascii=False).encode()
        ).hexdigest(),
        "holdout30_sha256": sha256(
            json.dumps([q for q in all_q if q["split"] == "holdout30"], ensure_ascii=False).encode()
        ).hexdigest(),
    }
    lock = root / "freeze_2b.json"
    if lock.exists() and json.loads(lock.read_text()) != freeze:
        raise ValueError("2B 冻结版本已变化，请使用新的输出目录")
    if not lock.exists():
        dump(lock, freeze)

    random.Random(seed).shuffle(paths)
    start = perf_counter()
    with closing(connect(root / "archive.sqlite")) as db:
        for path in paths:
            ingest(db, path.parent.name, path)
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("归档关联校验失败")
        observations = [
            dict(point(r), member_id=r["member_id"], metric=r["metric"])
            for r in db.execute("""SELECT o.*, r.exam_date AS date FROM observations o
                            JOIN reports r USING(member_id,report_id)
                            ORDER BY o.member_id,o.report_id,o.page,o.ordinal""")
        ]
        archive_ms = (perf_counter() - start) * 1000
        predictions, times = predict(db, questions, backend_obj=backend_obj)
    save_lines(root / "predictions.jsonl", predictions)
    facts = load(root / "gold/facts.jsonl")
    metrics, rows = score(gold, predictions, facts, observations)
    failures = [r for r in rows if not r["passed"]]
    save_lines(root / "scores.jsonl", rows)
    save_lines(root / "failures.jsonl", failures)
    row_by_id = {r["case_id"]: r for r in rows}
    by_category = {}
    for cat in CATEGORIES:
        cids = [q["case_id"] for q in questions if q["category"] == cat]
        if not cids:
            continue
        passed = [cid for cid in cids if row_by_id[cid]["passed"]]
        failed = [cid for cid in cids if not row_by_id[cid]["passed"]]
        by_category[cat] = dict(
            numerator=len(passed), denominator=len(cids), rate=len(passed) / len(cids), failures=failed
        )
    isolation = sorted(
        {i for k, v in metrics.items() if k.startswith("isolation_") for i in v["failures"]}
    )
    summary = {
        "benchmark": "2B-zh-60",
        "split": split,
        "backend": backend,
        **freeze,
        "model": model_info,
        "performance": dict(
            device=platform.machine(),
            os=platform.system(),
            os_release=platform.release(),
            python=platform.python_version(),
            sqlite=sqlite3.sqlite_version,
            backend=backend,
            ollama_url=ollama_url if backend == "ollama" else None,
            model=model_info["model"] if model_info else None,
            model_file=model_info["digest"] if model_info else None,
            quantization=model_info["quantization_level"] if model_info else None,
            context_length=model_info["context_length"] if model_info else None,
            archive_ms=archive_ms,
            samples=len(times),
            median_ms=median(times),
            p95_ms=sorted(times)[math.ceil(len(times) * 0.95) - 1],
            first_query_ms=times[0],
        ),
        "scores": metrics,
        "by_category": by_category,
        "isolation_failures": isolation,
    }
    dump(root / "metrics.json", summary)
    return summary
