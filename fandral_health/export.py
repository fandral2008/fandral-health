"""Static, single-member reading copy. It does not implement access control."""

from decimal import Decimal
from hashlib import sha256
from html import escape
from pathlib import Path
import re

from .query import Session

LABELS = {"denied": "访问受限", "needs_review": "需核对原文", "incomparable": "不可直接比较"}


def _summary(answer):
    points, delta = answer["points"], answer["delta"]
    if not points:
        return LABELS.get(answer["status"], "未找到记录")
    if answer["status"] == "incomparable":
        return LABELS["incomparable"]
    if points[-1]["site"]:
        return points[-1]["quote"]
    if delta is None:
        return f"{points[-1]['value']} {points[-1]['unit']}"
    return f"{points[0]['value']} → {points[1]['value']} {points[1]['unit']}"


def _change(answer):
    delta = Decimal(answer["delta"])
    if not delta:
        return "两次相同"
    direction = "减少" if delta < 0 else "增加"
    return f"{direction} {abs(delta):f} {answer['points'][-1]['unit']}"


def _headline(answer):
    points = answer["points"]
    if answer["delta"] is None:
        return escape(_summary(answer))
    unit = escape(points[1]["unit"])
    change = _change(answer)
    return (
        f"{escape(points[0]['value'])} <i>→</i> {escape(points[1]['value'])} "
        f"<small>{unit}</small><b>{escape(change)}</b>"
    )


def _evidence(session, answer, root):
    rows = []
    for p in answer["points"]:
        rid = p["report_id"]
        if not re.fullmatch(r"[A-E][0-9]{2}", rid) or rid[0] != session.member:
            raise PermissionError("报告编号与成员不匹配")
        relative = f"inputs/{session.member}/{rid}.pdf"
        pdf = root / relative
        expected = session.db.execute(
            "SELECT sha256 FROM reports WHERE member_id=? AND report_id=?", (session.member, rid)
        ).fetchone()
        if (
            pdf.resolve() != root.resolve() / relative
            or not pdf.is_file()
            or not expected
            or (sha256(pdf.read_bytes()).hexdigest() != expected[0])
        ):
            raise ValueError("报告文件无法核实")
        rows.append(
            f'<div class="row"><time>{escape(p["date"])}</time><q>{escape(p["quote"])}</q>'
            f'<a href="{relative}#page={p["page"]}" target="_blank" rel="noopener">'
            f"{rid} · 第 {p['page']} 页 ↗</a></div>"
        )
    return "".join(rows)


def export(session: Session, items: list[tuple[str, dict]], root: Path):
    """Only render verified answers from the selected member. Fail closed on invalid evidence."""
    if not items or session.member not in tuple("ABCDE"):
        raise ValueError("未选择有效成员或没有记录")
    title = f"虚拟成员 {session.member}"
    css = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    html = [
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{title} · 报告核对</title><style>{css}</style></head><body>
<main><header><div class="brand">Fandral Health</div><span>{title} · 合成资料</span></header>"""
    ]
    linked = []
    for i, (question, answer) in enumerate(items):
        try:
            session.verify(answer)
            evidence = _evidence(session, answer, root)
        except ValueError:
            answer = dict(
                answer,
                status="needs_review",
                points=[],
                delta=None,
                reason="无法核实原始报告，已隐藏结果",
            )
            evidence = ""
        linked.extend(p["report_id"] for p in answer["points"])
        heading = escape(question) if answer["status"] != "denied" else "跨成员查询"
        reason = f"<p>{escape(answer['reason'])}</p>" if answer["reason"] else ""
        if not i:
            metric = escape(answer["metric"] or "报告核对")
            sub = " · 两次检查" if len(answer["points"]) == 2 else ""
            html.append(f"""<section><div class="lead"><div class="eyebrow">{metric}{sub}</div>
<h1>{heading}</h1><div class="stats">{_headline(answer)}</div>{reason}</div>
<div class="evidence">{evidence}</div></section>""")
            if len(items) > 1:
                html.append("<h2>其他核对记录</h2>")
        else:
            if answer["delta"] is not None:
                reason = f"<p>{escape(_change(answer))}</p>"
            html.append(
                f"<details><summary>{heading}<span>{escape(_summary(answer))}</span></summary>"
                f"{reason}{evidence}</details>"
            )
    html.append(
        "<footer>仅用于合成资料核对。若未自动跳页，请按页码查找对应原句。</footer></main></body></html>"
    )
    (root / "index.html").write_text("\n".join(html), encoding="utf-8")
    return linked
