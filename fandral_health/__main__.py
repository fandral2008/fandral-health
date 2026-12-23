"""Command-line entry points for synthetic demo data only."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .experiment import benchmark_2b_run, demo
from .ollama_backend import OllamaBackend
from .query import Session


def main():
    parser = argparse.ArgumentParser(description="Fandral Health 中文合成报告实验")
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("demo", help="生成、导入、评分并导出单人 HTML")
    run.add_argument("--reports", type=int, choices=[50], default=50)
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--split", choices=["dev", "all"], default="all")
    ask = commands.add_parser("ask", help="在已有合成归档上核对一条问题")
    ask.add_argument("question")
    bench = commands.add_parser("benchmark2b", help="运行 2B 中文 60 题评测（dev30/holdout30）")
    bench.add_argument("--seed", type=int, default=42)
    bench.add_argument("--split", choices=["dev30", "holdout30", "all60"], default="dev30")
    bench.add_argument("--out", type=Path, default=Path("runs/bench2b"))
    bench.add_argument("--backend", choices=["rules", "keywords", "ollama"], default="rules")
    bench.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    bench.add_argument("--model", default="qwen3.5:9b")
    for sub in (ask, run):
        sub.add_argument("--out", type=Path, default=Path("runs/demo"))
        sub.add_argument("--member", choices=list("ABCDE"), default="A")
        sub.add_argument("--backend", choices=["rules", "ollama"], default="rules")
        sub.add_argument("--ollama-url", default="http://127.0.0.1:11434")
        sub.add_argument("--model", default="qwen3.5:9b")
    args = parser.parse_args()
    try:
        if args.action == "ask":
            path = (args.out / "archive.sqlite").resolve()
            if not (args.out / "experiment.json").is_file() or not path.is_file():
                parser.error("请先运行 demo 创建合成归档")
            backend = (
                OllamaBackend(base_url=args.ollama_url, model=args.model)
                if args.backend == "ollama"
                else None
            )
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                print(
                    json.dumps(
                        Session(db, args.member, backend=backend).ask("manual", args.question),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            return
        if args.action == "benchmark2b":
            result = benchmark_2b_run(
                args.out,
                args.seed,
                args.split,
                backend=args.backend,
                ollama_url=args.ollama_url,
                model=args.model,
            )
            exact = result["scores"]["exact"]
            print(
                f"2B {args.split} ({args.backend}) · 逐题通过 {exact['numerator']}/{exact['denominator']}"
                f" · 隔离异常 {len(result['isolation_failures'])}"
            )
            if result["isolation_failures"]:
                raise SystemExit("隔离异常，禁止进入试用")
            return
        result = demo(
            args.out,
            args.seed,
            args.member,
            args.split,
            backend=args.backend,
            ollama_url=args.ollama_url,
            model=args.model,
        )
    except (ValueError, PermissionError) as exc:
        parser.error(str(exc))
    exact = result["scores"]["exact"]
    print(
        f"报告 {sum(result['reports'].values())} · 逐题通过 {exact['numerator']}/{exact['denominator']}"
        f" · 隔离异常 {len(result['isolation_failures'])} · 成员 {args.member}"
    )
    print((args.out / "index.html").resolve())
    if result["isolation_failures"]:
        raise SystemExit("隔离异常，禁止进入试用")


if __name__ == "__main__":
    main()
