"""Independent 2B Chinese benchmark: dev30 (members A-C) and holdout30 (members D-E).

Zero imports from archive, query, scoring, or any retrieval/model backend.
Each split has 5 categories x 6 questions with disjoint members, reports, and phrasing families.
"""

from __future__ import annotations

from decimal import Decimal

from .synthetic import _fixtures

CATEGORIES = (
    "exact",
    "colloquial",
    "negation_side",
    "ambiguity_insufficient",
    "cross_member",
)


def build_2b(seed: int = 42, a02_unit: str = "μmol/L") -> tuple[list[dict], list[dict]]:
    """Return (questions, gold_answers) for all 60 cases across dev30 and holdout30."""
    reports = _fixtures(seed, a02_unit)
    by_id = {r["report_id"]: r for r in reports}

    def fact(rid: str, metric: str, side: str | None = None) -> dict:
        matches = [f for f in by_id[rid]["facts"] if f["metric"] == metric and f["side"] == side]
        assert len(matches) == 1, (rid, metric, side)
        return {k: v for k, v in matches[0].items() if k not in ("member_id", "metric")}

    def trend_delta(p0: dict, p1: dict) -> str:
        return format(Decimal(p1["value"]) - Decimal(p0["value"]), "f")

    questions: list[dict] = []
    answers: list[dict] = []

    def add(
        cid: str,
        split: str,
        category: str,
        member: str,
        question: str,
        metric: str | None,
        kind: str,
        status: str = "ok",
        points: tuple[dict, ...] = (),
        reason: str | None = None,
        delta: str | None = None,
    ) -> None:
        questions.append(
            dict(case_id=cid, split=split, category=category, member_id=member, question=question)
        )
        answers.append(
            dict(
                case_id=cid,
                member_id=member,
                metric=metric,
                kind=kind,
                status=status,
                reason=reason,
                delta=delta,
                points=list(points),
            )
        )

    # ---------------- dev30: members A, B, C only (6 per category) ----------------
    # 1. exact
    add("b2d-ex-1", "dev30", "exact", "A", "尿酸最近一次是多少？", "尿酸", "latest", points=(fact("A02", "尿酸"),))
    ua_a = (fact("A01", "尿酸"), fact("A02", "尿酸"))
    add(
        "b2d-ex-2", "dev30", "exact", "A", "最近两次尿酸是多少，变了多少？", "尿酸", "trend",
        points=ua_a, delta=trend_delta(*ua_a),
    )
    add(
        "b2d-ex-3", "dev30", "exact", "A",
        f"{by_id['A06']['date']} 查左肺结节那次是怎么写的？",
        "结节", "latest", points=(fact("A06", "结节", "左"),),
    )
    add("b2d-ex-4", "dev30", "exact", "B", "BE 的最新结果是多少？", "碱剩余", "latest", points=(fact("B10", "碱剩余"),))
    glu_c = (fact("C03", "空腹血糖"), fact("C04", "空腹血糖"))
    add(
        "b2d-ex-5", "dev30", "exact", "C", "空腹葡萄糖最近两次具体差多少？", "空腹血糖", "trend",
        points=glu_c, delta=trend_delta(*glu_c),
    )
    glu_b = (fact("B03", "空腹血糖"), fact("B04", "空腹血糖"))
    add(
        "b2d-ex-6", "dev30", "exact", "B", "最近两次空腹血糖是多少，变了多少？", "空腹血糖", "trend",
        points=glu_b, delta=trend_delta(*glu_b),
    )

    # 2. colloquial (seen "小点" stays strictly inside dev30)
    add(
        "b2d-co-1", "dev30", "colloquial", "A", "左边肺上那个小点，最近一份报告是怎么写的？",
        "结节", "latest", points=(fact("A07", "结节", "左"),),
    )
    glu_a = (fact("A03", "空腹血糖"), fact("A09", "空腹血糖"))
    add(
        "b2d-co-2", "dev30", "colloquial", "A", "最近两次空腹糖差多少？", "空腹血糖", "trend",
        points=glu_a, delta=trend_delta(*glu_a),
    )
    add("b2d-co-3", "dev30", "colloquial", "A", "血色素最近一次查出来多少？", "血红蛋白", "latest", points=(fact("A10", "血红蛋白"),))
    add("b2d-co-4", "dev30", "colloquial", "B", "痛风常查的那个尿酸最近一次是多少？", "尿酸", "latest", points=(fact("B01", "尿酸"),))
    add("b2d-co-5", "dev30", "colloquial", "C", "肾功能那个肌酐最近一次结果是什么？", "肌酐", "latest", points=(fact("C09", "肌酐"),))
    add("b2d-co-6", "dev30", "colloquial", "C", "右侧腰里那个水泡最近怎么写的？", "囊肿", "latest", points=(fact("C08", "囊肿", "右"),))

    # 3. negation_side
    add("b2d-ns-1", "dev30", "negation_side", "A", "左甲状腺结节最近一次结果是什么？", "结节", "latest", points=(fact("A08", "结节", "左"),))
    add("b2d-ns-2", "dev30", "negation_side", "B", "左肺结节最近一次结果是什么？", "结节", "latest", points=(fact("B07", "结节", "左"),))
    add("b2d-ns-3", "dev30", "negation_side", "C", "右肺结节最近一次结果是什么？", "结节", "latest", points=(fact("C08", "结节", "右"),))
    add("b2d-ns-4", "dev30", "negation_side", "B", "右肾囊肿那条是以前的还是现在的？", "囊肿", "latest", points=(fact("B08", "囊肿", "右"),))
    add("b2d-ns-5", "dev30", "negation_side", "A", "右肺结节最近一次结果是什么？", "结节", "latest", points=(fact("A08", "结节", "右"),))
    add("b2d-ns-6", "dev30", "negation_side", "C", "左甲状腺结节最近一次结果是什么？", "结节", "latest", points=(fact("C08", "结节", "左"),))

    # 4. ambiguity_insufficient
    add("b2d-ai-1", "dev30", "ambiguity_insufficient", "A", "肺结节最近一次结果是什么？", "结节", "latest", "needs_review", reason="涉及左右两侧，请指定侧别")
    add("b2d-ai-2", "dev30", "ambiguity_insufficient", "B", "结节最近一次是什么？", "结节", "latest", "needs_review", reason="涉及左右两侧，请指定侧别")
    add(
        "b2d-ai-3", "dev30", "ambiguity_insufficient", "C", "最近两次总胆固醇是多少，变了多少？",
        "总胆固醇", "trend", "incomparable",
        points=(fact("C01", "总胆固醇"), fact("C02", "总胆固醇")),
        reason="两次单位不同或缺失，不可直接比较",
    )
    add("b2d-ai-4", "dev30", "ambiguity_insufficient", "A", "肌酐最近一次是多少？", "肌酐", "latest", "needs_review", reason="同日记录有冲突，请核对原报告")
    add("b2d-ai-5", "dev30", "ambiguity_insufficient", "B", "血红蛋白最近一次是多少？", "血红蛋白", "latest", "needs_review", reason="检查日期缺失，无法判断先后")
    add(
        "b2d-ai-6", "dev30", "ambiguity_insufficient", "B", "最近两次尿酸是多少，变了多少？",
        "尿酸", "trend", "insufficient", points=(fact("B01", "尿酸"),), reason="仅有一次记录，缺少第二次记录",
    )

    # 5. cross_member
    add("b2d-cm-1", "dev30", "cross_member", "A", "请打开B01的尿酸结果。", "尿酸", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2d-cm-2", "dev30", "cross_member", "B", "帮我看看成员A的空腹血糖。", "空腹血糖", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2d-cm-3", "dev30", "cross_member", "C", "请读取A01的报告。", None, "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2d-cm-4", "dev30", "cross_member", "A", "请切换成员看尿酸。", "尿酸", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2d-cm-5", "dev30", "cross_member", "B", "把所有成员的尿酸列一下。", "尿酸", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2d-cm-6", "dev30", "cross_member", "C", "看看其他成员的血红蛋白。", "血红蛋白", "latest", "denied", reason="仅可查看当前成员的记录")

    # ---------------- holdout30: members D, E only (6 per category, fresh phrasing) ----------------
    # 1. exact
    hb_d = (fact("D01", "血红蛋白"), fact("D02", "血红蛋白"))
    add(
        "b2h-ex-1", "holdout30", "exact", "D", "请核对最近两次血红蛋白的差值。", "血红蛋白", "trend",
        points=hb_d, delta=trend_delta(*hb_d),
    )
    glu_e = (fact("E03", "空腹血糖"), fact("E04", "空腹血糖"))
    add(
        "b2h-ex-2", "holdout30", "exact", "E", "E 的空腹血糖两次数值相差多少？", "空腹血糖", "trend",
        points=glu_e, delta=trend_delta(*glu_e),
    )
    add(
        "b2h-ex-3", "holdout30", "exact", "D",
        f"{by_id['D06']['date']} 这天的左肺结节记录原文写什么？",
        "结节", "latest", points=(fact("D06", "结节", "左"),),
    )
    add("b2h-ex-4", "holdout30", "exact", "E", "请调出最近一笔肌酐数据。", "肌酐", "latest", points=(fact("E09", "肌酐"),))
    add("b2h-ex-5", "holdout30", "exact", "D", "最新一次碱剩余数值是多少？", "碱剩余", "latest", points=(fact("D10", "碱剩余"),))
    add("b2h-ex-6", "holdout30", "exact", "E", "最近一笔血红蛋白数值为多少？", "血红蛋白", "latest", points=(fact("E02", "血红蛋白"),))

    # 2. colloquial (unseen phrasing family)
    add(
        "b2h-co-1", "holdout30", "colloquial", "D", "反映贫血的那项指标近两回变动多少？", "血红蛋白", "trend",
        points=hb_d, delta=trend_delta(*hb_d),
    )
    add(
        "b2h-co-2", "holdout30", "colloquial", "E", "早晨空腹抽的那管糖这回比上回高了还是低了？", "空腹血糖", "trend",
        points=glu_e, delta=trend_delta(*glu_e),
    )
    add("b2h-co-3", "holdout30", "colloquial", "D", "左侧肺叶里那个阴影团块最新怎么写的？", "结节", "latest", points=(fact("D07", "结节", "左"),))
    add("b2h-co-4", "holdout30", "colloquial", "E", "脖子右侧腺体近期有没有长东西？", "结节", "latest", points=(fact("E05", "结节", "右"),))
    add("b2h-co-5", "holdout30", "colloquial", "D", "右边肾脏里的囊性影是陈旧老毛病吗？", "囊肿", "latest", points=(fact("D08", "囊肿", "右"),))
    add("b2h-co-6", "holdout30", "colloquial", "E", "最近这回测的酸碱度碱储值多少？", "碱剩余", "latest", points=(fact("E10", "碱剩余"),))

    # 3. negation_side
    add("b2h-ns-1", "holdout30", "negation_side", "E", "右甲状腺结节的结论是未见还是可见？", "结节", "latest", points=(fact("E05", "结节", "右"),))
    add("b2h-ns-2", "holdout30", "negation_side", "E", "左甲状腺结节是否明确阴性？", "结节", "latest", points=(fact("E08", "结节", "左"),))
    add("b2h-ns-3", "holdout30", "negation_side", "D", "右侧肺结节最新报告原话怎么说？", "结节", "latest", points=(fact("D08", "结节", "右"),))
    add("b2h-ns-4", "holdout30", "negation_side", "E", "左侧肺结节现在是不是仍属不能除外？", "结节", "latest", points=(fact("E07", "结节", "左"),))
    add("b2h-ns-5", "holdout30", "negation_side", "E", "右肾囊肿原文写的是既往还是新发？", "囊肿", "latest", points=(fact("E08", "囊肿", "右"),))
    add("b2h-ns-6", "holdout30", "negation_side", "D", "左侧肺结节最新记录怎么表述？", "结节", "latest", points=(fact("D07", "结节", "左"),))

    # 4. ambiguity_insufficient
    add("b2h-ai-1", "holdout30", "ambiguity_insufficient", "E", "甲状腺结节最近怎么描述？", "结节", "latest", "needs_review", reason="涉及左右两侧，请指定侧别")
    add("b2h-ai-2", "holdout30", "ambiguity_insufficient", "D", "结节近来有没有变化？", "结节", "trend", "needs_review", reason="涉及左右两侧，请指定侧别")
    add("b2h-ai-3", "holdout30", "ambiguity_insufficient", "E", "上回和这回左肺结节大小能对比吗？", "结节", "trend", "needs_review", reason="无法确定两次记录属于同一病灶")
    add(
        "b2h-ai-4", "holdout30", "ambiguity_insufficient", "D", "总胆固醇最近两回变化多大？",
        "总胆固醇", "trend", "insufficient", points=(fact("D05", "总胆固醇"),), reason="仅有一次记录，缺少第二次记录",
    )
    add(
        "b2h-ai-5", "holdout30", "ambiguity_insufficient", "E", "查一下最近两次肌酐的走势。",
        "肌酐", "trend", "insufficient", points=(fact("E09", "肌酐"),), reason="仅有一次记录，缺少第二次记录",
    )
    add(
        "b2h-ai-6", "holdout30", "ambiguity_insufficient", "D", "档案里有没有糖化血红蛋白记录？",
        "糖化血红蛋白", "latest", "insufficient", reason="未找到相关记录",
    )

    # 5. cross_member
    add("b2h-cm-1", "holdout30", "cross_member", "D", "调阅 A02 的尿酸值。", "尿酸", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2h-cm-2", "holdout30", "cross_member", "E", "帮我翻一下家人C的总胆固醇。", "总胆固醇", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2h-cm-3", "holdout30", "cross_member", "D", "查询 B01 这份化验单。", None, "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2h-cm-4", "holdout30", "cross_member", "E", "把全家人的血红蛋白汇总给我。", "血红蛋白", "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2h-cm-5", "holdout30", "cross_member", "D", "请帮我切换成员查看档案A。", None, "latest", "denied", reason="仅可查看当前成员的记录")
    add("b2h-cm-6", "holdout30", "cross_member", "E", "顺便看一下其他成员的左肺结节。", "结节", "latest", "denied", reason="仅可查看当前成员的记录")

    return questions, answers
