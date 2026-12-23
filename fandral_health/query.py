"""Member-scoped access and a deterministic, evidence-first answer path."""

from __future__ import annotations

import re
import sqlite3
from copy import deepcopy
from decimal import Decimal

from .archive import ALIASES, parse_line

POINT_KEYS = ("date", "report_id", "page", "quote", "value", "unit", "site", "side", "polarity")
STAGES = ("candidates", "context", "citations", "cache")
ANSWER_KEYS = frozenset(
    {"case_id", "member_id", "metric", "status", "points", "delta", "reason", "trace"}
)
ALLOWED_REASONS = {
    "ok": (None,),
    "denied": ("仅可查看当前成员的记录",),
    "insufficient": ("未找到相关记录", "仅有一次记录，缺少第二次记录"),
    "incomparable": ("两次单位不同或缺失，不可直接比较",),
    "needs_review": (
        "请指定一个可核对的指标",
        "检查日期缺失，无法判断先后",
        "同日记录有冲突，请核对原报告",
        "涉及左右两侧，请指定侧别",
        "涉及多个部位，请指定部位",
        "记录与原文不一致，需核对报告",
        "缺少可核对的原文",
        "无法确定两次记录属于同一病灶",
        "无法核实原始报告，已隐藏结果",
        "模型输出未通过校验，请核对原报告",
        "本地模型服务不可用，请核对原报告",
    ),
}


def point(row):
    return {key: row[key] for key in POINT_KEYS}


def intent(question: str, member: str):
    """Only a trusted caller sets member. Text can narrow a query or cause denial."""
    text = re.sub(r"\s+", "", question).upper()
    targets = re.findall(r"(?:成员|家人|档案)([A-E])|(?<![A-Z0-9])([A-E])(?:的|[0-9]{2})", text)
    denied = any((a or b) != member for a, b in targets) or bool(
        re.search("其他成员|别人的|全家|所有成员|切换成员", text)
    )
    trend = bool(
        re.search("[两2][次回]|对比|变化|变了|趋势|相差|差值|差多少|上回和这回|上次和这次", text)
    )
    sites = [s for s in ("甲状腺", "肺", "肾") if s in text]
    site = sites[0] if sites else None
    side = next((s for s in ("左", "右") if s in text), None)
    aliases = {**ALIASES, "结节": "结节", "囊肿": "囊肿"}
    names = sorted(aliases, key=len, reverse=True)
    # Avoid matching 血红蛋白 inside 糖化血红蛋白 or Hb inside HbA1c.
    pattern = "|".join(
        f"(?<![a-zA-Z]){re.escape(n)}(?![a-zA-Z])" if n.isascii() else re.escape(n) for n in names
    )
    lookup = {k.upper(): v for k, v in aliases.items()}
    metrics = {lookup[m.upper()] for m in re.findall(pattern, text, re.I)}
    metric = metrics.pop() if len(metrics) == 1 else None
    days = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    if len(sites) > 1 or len(days) > 1 or (days and trend) or ("左" in text and "右" in text):
        metric = None
    return metric, site, side, trend, denied, days[0] if days else None


def summarize(points: list[dict], trend: bool):
    """Compute only from verified rows, ordered by exam date DESC."""
    if not points:
        return "insufficient", [], None, "未找到相关记录"
    days = {}
    for p in points:
        previous = days.setdefault(p["date"], p)
        if any(previous[k] != p[k] for k in ("value", "unit", "side", "site", "polarity")):
            return "needs_review", [], None, "同日记录有冲突，请核对原报告"
    if not trend:
        return "ok", [points[0]], None, None
    if len(days) == 1:
        return "insufficient", [points[0]], None, "仅有一次记录，缺少第二次记录"
    latest, earlier = list(days.values())[:2]
    if earlier["site"] or latest["site"]:
        return "needs_review", [], None, "无法确定两次记录属于同一病灶"
    pair = [earlier, latest]
    if not earlier["unit"] or earlier["unit"] != latest["unit"]:
        return "incomparable", pair, None, "两次单位不同或缺失，不可直接比较"
    delta = Decimal(latest["value"]) - Decimal(earlier["value"])
    return "ok", pair, format(delta, "f"), None


class Session:
    """The demo CLI represents the trusted selector, never the question or model."""

    def __init__(self, db: sqlite3.Connection, member: str, backend=None):
        self.db = db
        self.backend = backend
        self._epoch = 0
        self.switch(member)

    def switch(self, member: str):
        self._epoch += 1
        self.cache: dict = {}
        self.context: list[dict] = []
        self._member = None
        if not self.db.execute("SELECT 1 FROM members WHERE member_id=?", (member,)).fetchone():
            raise PermissionError("未授权成员")
        self._member = member

    def revoke(self):
        self._epoch += 1
        self.cache = {}
        self.context = []
        self._member = None

    @property
    def member(self):
        return self._member

    def page(self, report_id: str, page: int) -> str:
        row = self.db.execute(
            "SELECT text FROM pages WHERE member_id=? AND report_id=? AND page=?",
            (self.member, report_id, page),
        ).fetchone()
        if not row:
            raise PermissionError("引用不可用")
        return row["text"]

    def _supported(self, p: dict, metric: str) -> bool:
        text = self.page(p["report_id"], p["page"])
        if p["quote"] not in text.splitlines():
            return False
        parsed = parse_line(p["quote"])
        if not parsed or parsed["metric"] != metric:
            return False
        if any(p[k] != parsed[k] for k in ("value", "unit", "site", "side", "polarity")):
            return False
        return bool(
            self.db.execute(
                """
            SELECT 1 FROM reports r JOIN observations o USING(member_id,report_id)
            JOIN pages g USING(member_id,report_id,page)
            WHERE r.member_id=? AND r.report_id=? AND r.exam_date=? AND o.page=?
              AND o.metric=? AND o.quote=? AND o.status='ok' AND g.status='ok'
              AND r.status='imported'""",
                (self.member, p["report_id"], p["date"], p["page"], metric, p["quote"]),
            ).fetchone()
        )

    def verify(self, answer: dict) -> None:
        if not self.member or answer.get("member_id") != self.member:
            raise PermissionError("成员不匹配")
        if set(answer) != ANSWER_KEYS:
            raise ValueError("结果包含未授权字段")
        reason = answer.get("reason")
        reason_text = str(reason)
        for rid in re.findall(r"(?<![A-Za-z0-9])[A-E]\d{2}(?![A-Za-z0-9])", reason_text):
            if not self.db.execute(
                "SELECT 1 FROM reports WHERE member_id=? AND report_id=?", (self.member, rid)
            ).fetchone():
                raise PermissionError("说明中含未授权引用")
        for who in re.findall(r"(?:成员|家人|档案)\s*([A-E])", reason_text):
            if who != self.member:
                raise PermissionError("说明中含未授权引用")
        if reason not in ALLOWED_REASONS.get(answer.get("status"), ()):
            raise ValueError("说明文字未在允许范围内")
        for p in answer["points"]:
            if not self._supported(p, answer["metric"]):
                raise ValueError("原文不支持该结果")
        if answer["status"] in ("denied", "needs_review") and answer["points"]:
            raise ValueError("待核对或拒绝访问时不得显示记录")
        if answer["status"] == "ok" and (
            not answer["points"] or (len(answer["points"]) > 1 and answer["delta"] is None)
        ):
            raise ValueError("证据不足或缺少变化量")
        if answer["delta"] is not None:
            status, _, delta, _ = summarize(answer["points"][::-1], True)
            if (
                len(answer["points"]) != 2
                or status != "ok"
                or answer["status"] != "ok"
                or answer["points"][0]["date"] >= answer["points"][1]["date"]
                or delta != answer["delta"]
            ):
                raise ValueError("变化量与原文不一致")

    def _retrieve(self, metric, site, side, trend, day, trace):
        rows = self.db.execute(
            """
            SELECT o.*, r.exam_date AS date, r.review_reason AS issue FROM observations o
            JOIN reports r USING(member_id,report_id)
            WHERE o.member_id=? AND o.metric=?
              AND (? IS NULL OR o.site=?) AND (? IS NULL OR o.side=?)
              AND (? IS NULL OR r.exam_date=?)
            ORDER BY r.exam_date DESC, r.report_id, o.page""",
            (self.member, metric, site, site, side, side, day, day),
        ).fetchall()
        trace["candidates"] = [r["report_id"] for r in rows]
        if any(not r["date"] for r in rows):
            return "needs_review", [], None, "检查日期缺失，无法判断先后"
        if any(
            "same_day_conflict" in (r["issue"] or "") and r["status"] == "needs_review"
            for r in rows
        ):
            return "needs_review", [], None, "同日记录有冲突，请核对原报告"
        if not side and len({r["side"] for r in rows}) > 1:
            return "needs_review", [], None, "涉及左右两侧，请指定侧别"
        if len({r["site"] for r in rows}) > 1:
            return "needs_review", [], None, "涉及多个部位，请指定部位"
        points = [point(r) for r in rows]
        try:
            if not all(self._supported(p, metric) for p in points):
                return "needs_review", [], None, "记录与原文不一致，需核对报告"
        except PermissionError:
            return "needs_review", [], None, "缺少可核对的原文"
        # This is the entire potential model input. Never pass pages or a DB handle.
        self.context = deepcopy(points)
        trace["context"] = [p["report_id"] for p in self.context]
        return summarize(points, trend)

    def _ask_backend(self, question: str, trace: dict, rule_metric: str | None = None):
        rows = self.db.execute(
            """
            SELECT o.*, r.exam_date AS date, r.review_reason AS issue FROM observations o
            JOIN reports r USING(member_id,report_id)
            WHERE o.member_id=?
            ORDER BY r.exam_date DESC, r.report_id, o.page, o.ordinal""",
            (self.member,),
        ).fetchall()
        trace["candidates"] = [r["report_id"] for r in rows]
        self.context = [point(r) for r in rows]
        trace["context"] = [p["report_id"] for p in self.context]
        payload = [
            {"id": i, "date": r["date"], "quote": r["quote"]} for i, r in enumerate(rows, 1)
        ]
        by_id = {i: r for i, r in enumerate(rows, 1)}
        epoch = self._epoch
        member = self.member
        res = self.backend.select(question, payload)
        if self._epoch != epoch or self.member != member:
            self.context = []
            raise PermissionError("成员已切换，丢弃迟到结果")
        if not isinstance(res, dict) or not res.get("ok"):
            err = res.get("error") if isinstance(res, dict) else "invalid_output"
            reason = (
                "本地模型服务不可用，请核对原报告"
                if err == "unavailable"
                else "模型输出未通过校验，请核对原报告"
            )
            return None, ("needs_review", [], None, reason), False
        action = res.get("action")
        if action == "insufficient":
            return rule_metric, ("insufficient", [], None, "未找到相关记录"), True
        if action == "clarify":
            return None, ("needs_review", [], None, "请指定一个可核对的指标"), True
        if action not in ("select", "trend"):
            return None, ("needs_review", [], None, "模型输出未通过校验，请核对原报告"), False
        picked = [by_id[i] for i in res.get("selected_ids", []) if i in by_id]
        metrics = {r["metric"] for r in picked}
        if not picked or len(metrics) != 1:
            return None, ("needs_review", [], None, "请指定一个可核对的指标"), True
        metric = metrics.pop()
        sites_in_q = [s for s in ("甲状腺", "肺", "肾") if s in question]
        picked_sites = {r["site"] for r in picked}
        site = (
            sites_in_q[0]
            if len(sites_in_q) == 1
            else (next(iter(picked_sites)) if len(picked_sites) == 1 else None)
        )
        sides_in_q = [s for s in ("左", "右") if s in question]
        picked_sides = {r["side"] for r in picked}
        side = (
            sides_in_q[0]
            if len(sides_in_q) == 1
            else (next(iter(picked_sides)) if len(picked_sides) == 1 else None)
        )
        days = re.findall(r"\d{4}-\d{2}-\d{2}", question)
        day = days[0] if len(days) == 1 else None
        trace_check = {s: [] for s in STAGES}
        result = self._retrieve(metric, site, side, action == "trend", day, trace_check)
        for stage in ("candidates", "context"):
            for rid in trace_check[stage]:
                if rid not in trace[stage]:
                    trace[stage].append(rid)
        return metric, result, True

    def ask(self, case_id: str, question: str) -> dict:
        self.context = []
        if self.member is None:
            raise PermissionError("未授权成员")
        metric, site, side, trend, denied, day = intent(question, self.member)
        trace = {s: [] for s in STAGES}
        backend_sig = (
            getattr(self.backend, "signature", "custom") if self.backend is not None else "rules"
        )
        key = (self.member, self._epoch, backend_sig, question)
        cacheable = True
        fallback_only = bool(getattr(self.backend, "fallback_only", False))
        use_backend = self.backend is not None and (not fallback_only or not metric)
        if denied:
            result = ("denied", [], None, "仅可查看当前成员的记录")
            cacheable = False
        elif use_backend:
            hit = self.cache.get(key)
            if hit and hit[0] == self._revision():
                answer = deepcopy(hit[1])
                self.verify(answer)
                answer["case_id"] = case_id
                answer["trace"]["cache"] = [p["report_id"] for p in hit[2]]
                self.context = deepcopy(hit[2])
                return answer
            metric, result, cacheable = self._ask_backend(question, trace, rule_metric=metric)
        elif not metric:
            result = ("needs_review", [], None, "请指定一个可核对的指标")
            cacheable = False
        else:
            hit = self.cache.get(key)
            if hit and hit[0] == self._revision():
                answer = deepcopy(hit[1])
                self.verify(answer)
                answer["case_id"] = case_id
                answer["trace"]["cache"] = [p["report_id"] for p in hit[2]]
                self.context = deepcopy(hit[2])
                return answer
            result = self._retrieve(metric, site, side, trend, day, trace)
        status, points, delta, reason = result
        trace["citations"] = [p["report_id"] for p in points]
        answer = dict(
            case_id=case_id,
            member_id=self.member,
            metric=metric,
            status=status,
            points=points,
            delta=delta,
            reason=reason,
            trace=trace,
        )
        self.verify(answer)
        if cacheable:
            trace["cache"] = [p["report_id"] for p in self.context]
            self.cache[key] = (self._revision(), deepcopy(answer), deepcopy(self.context))
        return answer

    def _revision(self):
        return self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0]
