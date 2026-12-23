"""Deterministic keyword/synonym fallback selector (rules + keywords baseline).

Zero network access. Only inspects the current member's candidate list passed by Session.
Used only when the strict rule parser cannot identify a metric (fallback_only=True).
"""

from __future__ import annotations

import re

_METRIC_TERMS = {
    "糖化血红蛋白": ("糖化血红蛋白", "糖化", "hba1c"),
    "空腹血糖": ("空腹血糖", "空腹葡萄糖", "空腹糖", "血糖", "glu"),
    "血红蛋白": ("血红蛋白", "血色素", "hb"),
    "总胆固醇": ("总胆固醇", "胆固醇", "tc"),
    "尿酸": ("尿酸", "血尿酸", "ua", "痛风"),
    "肌酐": ("肌酐", "血肌酐", "cr", "肾功能"),
    "碱剩余": ("碱剩余", "be"),
    "结节": ("结节", "小点"),
    "囊肿": ("囊肿", "水泡"),
}
_SITE_TERMS = {
    "甲状腺": ("甲状腺",),
    "肺": ("肺",),
    "肾": ("肾", "腰"),
}
_TREND_RE = re.compile(
    r"[两2][次回]|对比|变化|变了|趋势|相差|差值|差多少|上回和这回|上次和这次|前后两回|走势"
)


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s，。？！、：；,.?!:;0-9A-Za-zμ/~\-+]+", "", text)
    if len(clean) < 2:
        return set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _term_in(term: str, text_lower: str) -> bool:
    if term.isascii():
        return bool(re.search(rf"(?<![a-zA-Z]){re.escape(term)}(?![a-zA-Z])", text_lower))
    return term in text_lower


def _match_metrics(text_lower: str) -> set[str]:
    matched = set()
    # Longer aliases win so 血红蛋白 is not matched inside 糖化血红蛋白.
    remaining = text_lower
    items = sorted(
        ((term, metric) for metric, terms in _METRIC_TERMS.items() for term in terms),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    for term, metric in items:
        if _term_in(term, remaining):
            matched.add(metric)
            remaining = remaining.replace(term, " ")
    return matched


def _match_sites(text_lower: str) -> set[str]:
    return {site for site, terms in _SITE_TERMS.items() if any(t in text_lower for t in terms)}


class KeywordFallbackBackend:
    """Offline lexical/colloquial fallback returning up to 3 verified candidate IDs."""

    fallback_only = True
    signature = "keywords:v1"

    def __init__(self, threshold: float = 2.0, top_k: int = 3):
        self.threshold = threshold
        self.top_k = top_k

    def select(self, question: str, candidates: list[dict]) -> dict:
        if not candidates:
            return {"ok": True, "action": "insufficient", "selected_ids": []}
        q_lower = re.sub(r"\s+", "", question).lower()
        q_metrics = _match_metrics(q_lower)
        q_sites = _match_sites(q_lower)
        q_sides = {s for s in ("左", "右") if s in q_lower}
        is_trend = bool(_TREND_RE.search(q_lower))

        if len(q_sides) > 1 or len(q_sites) > 1 or len(q_metrics) > 1:
            return {"ok": True, "action": "clarify", "selected_ids": []}

        q_bi = _bigrams(q_lower)
        scored = []
        for item in candidates:
            cid = item.get("id")
            if type(cid) is not int:
                return {"ok": False, "error": "invalid_output"}
            quote_lower = re.sub(r"\s+", "", str(item.get("quote", ""))).lower()
            c_metrics = _match_metrics(quote_lower)
            c_sites = _match_sites(quote_lower)
            c_sides = {s for s in ("左", "右") if s in quote_lower}

            score = 0.0
            metric_hit = bool(q_metrics and (q_metrics & c_metrics))
            if metric_hit:
                score += 4.0
            if q_sites and (q_sites & c_sites):
                score += 2.0
            if q_sides and (q_sides & c_sides):
                score += 2.0
            if q_bi:
                overlap = len(q_bi & _bigrams(quote_lower))
                score += min(2.0, overlap * 0.5)

            if q_metrics and not metric_hit:
                continue
            if q_sites and not (q_sites & c_sites):
                continue
            if q_sides and not (q_sides & c_sides):
                continue
            if score >= self.threshold:
                scored.append((score, cid, c_metrics))

        if not scored:
            if q_metrics:
                return {"ok": True, "action": "insufficient", "selected_ids": []}
            return {"ok": True, "action": "clarify", "selected_ids": []}

        scored.sort(key=lambda x: (-x[0], x[1]))
        top_score = scored[0][0]
        top_metrics = {m for sc, _, ms in scored if sc == top_score for m in ms}
        if len(top_metrics) != 1:
            return {"ok": True, "action": "clarify", "selected_ids": []}

        target_metric = next(iter(top_metrics))
        picked = [cid for _, cid, ms in scored if target_metric in ms][: self.top_k]
        return {"ok": True, "action": "trend" if is_trend else "select", "selected_ids": picked}
