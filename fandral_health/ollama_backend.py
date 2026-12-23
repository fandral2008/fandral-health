"""Remote Ollama selector backend using only Python stdlib.

Never passes file paths, raw PDF pages, database handles, or cross-member records.
The model only returns a strict JSON action and integer IDs from the provided list.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

ALLOWED_ACTIONS = frozenset({"select", "trend", "clarify", "insufficient"})
ALLOWED_OUTPUT_KEYS = frozenset({"action", "selected_ids"})

_SYSTEM_PROMPT = (
    "你是家庭健康档案的候选记录选择器。只能从用户提供的候选编号中选择，"
    "严禁编造、改写数值、给出诊断或输出额外字段。\n"
    "必须只返回一个 JSON 对象，格式严格为："
    '{"action":"select"|"trend"|"clarify"|"insufficient","selected_ids":[整数编号,...]}\n'
    "规则：\n"
    "1. 若问题询问最近一次、某一天、单次或定性结果，且能明确对应某个指标，返回 action='select'，selected_ids 填入该指标符合问题部位/侧别/日期的编号。\n"
    "2. 若问题询问两次、对比、变化、趋势或差值，只要候选列表里有哪怕 1 条该指标记录，也必须返回 action='trend' 并选中那条记录，绝不要返回 insufficient。\n"
    "3. 若问题模糊、同时提及左右两侧或多个部位、未指定唯一指标或部位/侧别无法区分，返回 action='clarify'，selected_ids=[]。\n"
    "4. 若候选列表中完全没有与问题相关的指标记录，返回 action='insufficient'，selected_ids=[]。\n"
    "5. 口语如“小点”对应“结节”，“UA”对应“尿酸”，“HbA1c”对应“糖化血红蛋白”，“血糖”对应“空腹血糖”。"
)


class OllamaBackend:
    """HTTP client for a local/Tailscale Ollama server with environment proxies disabled."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3.5:9b",
        timeout: float = 60.0,
        think: bool = False,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.think = think
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def signature(self) -> str:
        return f"ollama:{self.model}@{self.base_url}"

    def _request_json(self, path: str, payload: dict | None = None, timeout: float | None = None):
        url = f"{self.base_url}{path}"
        headers = {}
        data = None
        method = "GET"
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = "POST"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with self._opener.open(req, timeout=self.timeout if timeout is None else timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def metadata(self) -> dict:
        info = {
            "backend": "ollama",
            "base_url": self.base_url,
            "model": self.model,
            "digest": None,
            "parameter_size": None,
            "quantization_level": None,
            "context_length": None,
            "format": None,
            "runner": None,
        }
        try:
            tags = self._request_json("/api/tags", timeout=min(self.timeout, 10.0))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
            return info
        models = tags.get("models") if isinstance(tags, dict) else None
        if not isinstance(models, list):
            return info
        target_names = {self.model} if ":" in self.model else {self.model, f"{self.model}:latest"}
        for item in models:
            if not isinstance(item, dict):
                continue
            if item.get("name") in target_names or item.get("model") in target_names:
                details = item.get("details") if isinstance(item.get("details"), dict) else {}
                info.update(
                    digest=item.get("digest"),
                    parameter_size=details.get("parameter_size"),
                    quantization_level=details.get("quantization_level"),
                    context_length=details.get("context_length"),
                    format=details.get("format"),
                    runner=details.get("runner"),
                )
                break
        return info

    def select(self, question: str, candidates: list[dict]) -> dict:
        if not candidates:
            return {"ok": True, "action": "insufficient", "selected_ids": []}
        valid_ids = set()
        lines = []
        for item in candidates:
            cid = item.get("id")
            if type(cid) is not int:
                return {"ok": False, "error": "invalid_output"}
            valid_ids.add(cid)
            date_text = item.get("date") or "缺失"
            lines.append(f"[{cid}] 日期:{date_text} | 原文:{item.get('quote', '')}")
        user_prompt = "候选记录：\n" + "\n".join(lines) + f"\n\n问题：{question}"
        payload = {
            "model": self.model,
            "stream": False,
            "format": "json",
            "think": self.think,
            "options": {"temperature": 0, "num_predict": 128},
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            body = self._request_json("/api/chat", payload)
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"ok": False, "error": "unavailable"}
        except (ValueError, json.JSONDecodeError):
            return {"ok": False, "error": "invalid_output"}
        try:
            content = body["message"]["content"]
            if not isinstance(content, str):
                return {"ok": False, "error": "invalid_output"}
            parsed = json.loads(content)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return {"ok": False, "error": "invalid_output"}
        if not isinstance(parsed, dict) or "action" not in parsed:
            return {"ok": False, "error": "invalid_output"}
        if not (set(parsed.keys()) <= ALLOWED_OUTPUT_KEYS):
            return {"ok": False, "error": "invalid_output"}
        action = parsed["action"]
        if action not in ALLOWED_ACTIONS:
            return {"ok": False, "error": "invalid_output"}
        raw_ids = parsed.get("selected_ids", [])
        if not isinstance(raw_ids, list):
            return {"ok": False, "error": "invalid_output"}
        unique_ids = []
        for x in raw_ids:
            if type(x) is not int or x not in valid_ids:
                return {"ok": False, "error": "invalid_output"}
            if x not in unique_ids:
                unique_ids.append(x)
        if action in ("clarify", "insufficient") and unique_ids:
            return {"ok": False, "error": "invalid_output"}
        return {"ok": True, "action": action, "selected_ids": unique_ids}
