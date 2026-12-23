"""Local SQLite archive of evidence extracted from text PDFs (no OCR)."""

from datetime import date
import hashlib
from io import BytesIO
from pathlib import Path
import re
import sqlite3

from pypdf import PdfReader

PARSER_VERSION = "text-pdf-1"
ALIASES: dict[str, str] = {
    alias: canonical
    for canonical, aliases in {
        "尿酸": ("尿酸", "血尿酸", "UA"),
        "空腹血糖": ("空腹血糖", "空腹葡萄糖", "GLU"),
        "肌酐": ("肌酐", "血肌酐", "Cr"),
        "血红蛋白": ("血红蛋白", "Hb"),
        "总胆固醇": ("总胆固醇", "TC"),
        "糖化血红蛋白": ("糖化血红蛋白", "HbA1c"),
        "碱剩余": ("碱剩余", "BE"),
    }.items()
    for alias in aliases
}
_NUMBER = r"[+\-−]?(?:[0-9]+(?:\.[0-9]+)?)"
_NUMERIC = re.compile(
    rf"(?P<name>{'|'.join(map(re.escape, ALIASES))})[ \t]+"
    rf"(?P<value>{_NUMBER})[ \t]+"
    r"(?P<unit>μmol/L|µmol/L|mmol/L|mg/dL|g/L|g/dL|mEq/L|%)"
    rf"(?:[ \t]+参考区间[ \t]+(?P<reference>{_NUMBER}[~～]{_NUMBER}))?"
)
_IMAGING = re.compile(
    r"(?P<side>左|右)(?P<site>肺|肾|甲状腺)[ \t]+"
    r"(?P<name>结节|囊肿)[ \t]+(?P<polarity>未见|可见|不能除外|既往)"
)
_POLARITY = {"未见": "阴性", "可见": "阳性", "不能除外": "不确定", "既往": "既往"}


def parse_line(text: str) -> dict | None:
    """Accept only a complete contract result line; preserve its original quote."""
    match = _NUMERIC.fullmatch(text)
    if match:
        raw = match["value"]
        return {
            "metric": ALIASES[match["name"]],
            "quote": text,
            "value": raw.replace("−", "-"),
            "unit": match["unit"],
            "site": None,
            "side": None,
            "polarity": None,
            "raw_name": match["name"],
            "raw_value": raw,
            "reference_range": match["reference"],
        }
    match = _IMAGING.fullmatch(text)
    if match and (match["site"], match["name"]) in {
        ("肺", "结节"),
        ("肾", "囊肿"),
        ("甲状腺", "结节"),
    }:
        return {
            "metric": match["name"],
            "quote": text,
            "value": None,
            "unit": None,
            "site": match["site"],
            "side": match["side"],
            "polarity": _POLARITY[match["polarity"]],
            "raw_name": match["name"],
            "raw_value": match["polarity"],
            "reference_range": None,
        }
    return None


def connect(path: Path) -> sqlite3.Connection:
    """Open an archive and enforce member/report/page ownership in SQLite."""
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS members (
            member_id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(member_id)) > 0)
        );
        CREATE TABLE IF NOT EXISTS reports (
            member_id TEXT NOT NULL REFERENCES members(member_id),
            report_id TEXT NOT NULL UNIQUE CHECK(length(trim(report_id)) > 0),
            exam_date TEXT, report_date TEXT,
            sha256 TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('imported', 'needs_review')),
            parser_version TEXT NOT NULL,
            path TEXT NOT NULL, review_reason TEXT,
            PRIMARY KEY(member_id, report_id), UNIQUE(member_id, sha256)
        );
        CREATE TABLE IF NOT EXISTS pages (
            member_id TEXT NOT NULL, report_id TEXT NOT NULL,
            page INTEGER NOT NULL CHECK(page > 0), text TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('ok', 'needs_review')),
            review_reason TEXT,
            PRIMARY KEY(member_id, report_id, page),
            FOREIGN KEY(member_id, report_id) REFERENCES reports(member_id, report_id)
        );
        CREATE TABLE IF NOT EXISTS observations (
            member_id TEXT NOT NULL, report_id TEXT NOT NULL,
            page INTEGER NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal > 0),
            metric TEXT NOT NULL, quote TEXT NOT NULL,
            value TEXT, unit TEXT, site TEXT, side TEXT, polarity TEXT,
            raw_name TEXT NOT NULL, raw_value TEXT NOT NULL, reference_range TEXT,
            status TEXT NOT NULL CHECK(status IN ('ok', 'needs_review')),
            review_reason TEXT,
            PRIMARY KEY(member_id, report_id, page, ordinal),
            FOREIGN KEY(member_id, report_id, page)
                REFERENCES pages(member_id, report_id, page)
        );
        CREATE VIEW IF NOT EXISTS review_queue AS
            SELECT member_id, report_id, NULL AS page, 'report' AS kind,
                   review_reason AS reason FROM reports WHERE status = 'needs_review'
            UNION ALL
            SELECT member_id, report_id, page, 'page', review_reason
                FROM pages WHERE status = 'needs_review'
            UNION ALL
            SELECT member_id, report_id, page, 'observation', review_reason
                FROM observations WHERE status = 'needs_review';
    """)
    return db


def _date(value: str | None) -> str | None:
    if value is None or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def ingest(db: sqlite3.Connection, member_id: str, path: Path) -> dict:
    """Extract and atomically archive a PDF; reject identity/content collisions."""
    if not isinstance(member_id, str) or not member_id.strip():
        raise ValueError("成员编号不能为空")
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    existing = db.execute(
        "SELECT * FROM reports WHERE member_id=? AND sha256 = ?", (member_id, digest)
    ).fetchone()
    if existing:
        return dict(existing)

    reader = PdfReader(BytesIO(content))
    texts = [page.extract_text() or "" for page in reader.pages]
    fields: dict[str, str] = {}
    for text in texts:
        for line in text.splitlines():
            match = re.fullmatch(r"(报告编号|成员编号|检查日期|报告日期)：([^\r\n]+)", line)
            if match:
                key, value = match.groups()
                if key in fields and fields[key] != value:
                    raise ValueError(f"封面字段冲突：{key}")
                fields[key] = value
    if "成员编号" in fields and fields["成员编号"] != member_id:
        raise ValueError("PDF 成员编号与授权成员不一致")
    report_id = fields.get("报告编号", path.stem)
    if not report_id.strip():
        raise ValueError("报告编号不能为空")
    existing = db.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
    if existing:
        raise ValueError("报告编号已存在且成员或文件内容不同")
    exam_date, report_date = _date(fields.get("检查日期")), _date(fields.get("报告日期"))
    reasons = []
    if "报告编号" not in fields or "成员编号" not in fields:
        reasons.append("missing_identity")
    if exam_date is None or report_date is None:
        reasons.append("missing_or_invalid_date")
    parsed = []
    for number, text in enumerate(texts, 1):
        for ordinal, line in enumerate(text.splitlines(), 1):
            observation = parse_line(line)
            if observation:
                parsed.append((number, ordinal, observation))
    if not parsed:
        reasons.append("no_results")
    if not texts or any(not text.strip() for text in texts):
        reasons.append("empty_page")
    keys = [(o["metric"], o["site"], o["side"]) for _, _, o in parsed]
    duplicates = {key for key in keys if keys.count(key) > 1}
    if duplicates:
        reasons.append("duplicate_result")
    status = "needs_review" if reasons else "imported"
    with db:
        db.execute("INSERT OR IGNORE INTO members(member_id) VALUES (?)", (member_id,))
        db.execute(
            "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                report_id,
                exam_date,
                report_date,
                digest,
                status,
                PARSER_VERSION,
                str(path),
                ";".join(reasons) or None,
            ),
        )
        for number, text in enumerate(texts, 1):
            empty = not text.strip()
            db.execute(
                "INSERT INTO pages VALUES (?, ?, ?, ?, ?, ?)",
                (
                    member_id,
                    report_id,
                    number,
                    text,
                    "needs_review" if empty else "ok",
                    "empty_page" if empty else None,
                ),
            )
        columns = (
            "metric",
            "quote",
            "value",
            "unit",
            "site",
            "side",
            "polarity",
            "raw_name",
            "raw_value",
            "reference_range",
        )
        for number, ordinal, observation in parsed:
            key = (observation["metric"], observation["site"], observation["side"])
            reason = (
                "duplicate_result"
                if key in duplicates
                else (
                    "missing_or_invalid_date" if exam_date is None or report_date is None else None
                )
            )
            db.execute(
                "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    member_id,
                    report_id,
                    number,
                    ordinal,
                    *(observation[k] for k in columns),
                    "needs_review" if reason else "ok",
                    reason,
                ),
            )
        # Same-day disagreement is not safe to resolve by insertion order.
        if exam_date:
            for _, _, observation in parsed:
                conflicts = db.execute(
                    """
                    SELECT o.report_id, o.page, o.ordinal FROM observations o
                    JOIN reports r ON r.member_id=o.member_id AND r.report_id=o.report_id
                    WHERE o.member_id=? AND r.exam_date=? AND o.report_id<>?
                      AND o.metric=? AND o.site IS ? AND o.side IS ?
                      AND (o.value IS NOT ? OR o.unit IS NOT ? OR o.polarity IS NOT ?)
                """,
                    (
                        member_id,
                        exam_date,
                        report_id,
                        observation["metric"],
                        observation["site"],
                        observation["side"],
                        observation["value"],
                        observation["unit"],
                        observation["polarity"],
                    ),
                ).fetchall()
                if conflicts:
                    affected = {report_id, *(row["report_id"] for row in conflicts)}
                    for affected_id in affected:
                        db.execute(
                            """UPDATE reports SET status='needs_review',
                            review_reason=coalesce(review_reason || ';', '') || 'same_day_conflict'
                            WHERE member_id=? AND report_id=?""",
                            (member_id, affected_id),
                        )
                        db.execute(
                            """UPDATE observations SET status='needs_review',
                            review_reason='same_day_conflict' WHERE member_id=? AND report_id=?
                            AND metric=? AND site IS ? AND side IS ?""",
                            (
                                member_id,
                                affected_id,
                                observation["metric"],
                                observation["site"],
                                observation["side"],
                            ),
                        )
    return dict(
        db.execute(
            "SELECT * FROM reports WHERE member_id=? AND report_id=?", (member_id, report_id)
        ).fetchone()
    )
