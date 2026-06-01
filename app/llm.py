import json
import re
from typing import Any

import httpx

from app.config import settings
from app.models import ItemSummary, JudgeResult


class LLMConfigError(RuntimeError):
    pass


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("empty model response")

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fenced:
        cleaned = fenced.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start : end + 1]

    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("model JSON response is not an object")
    return parsed


def _coerce_judge(payload: dict[str, Any], raw_response: str) -> JudgeResult:
    confidence = payload.get("confidence", 0)
    try:
        confidence_int = max(0, min(100, int(confidence)))
    except (TypeError, ValueError):
        confidence_int = 0

    signals = payload.get("matched_signals", [])
    if not isinstance(signals, list):
        signals = [str(signals)]

    return JudgeResult(
        is_match=bool(payload.get("is_match", False)),
        confidence=confidence_int,
        reason=str(payload.get("reason", ""))[:1000],
        matched_signals=[str(item)[:120] for item in signals[:10]],
        raw_response=raw_response,
    )


class OpenAICompatibleJudge:
    def __init__(self) -> None:
        if settings.llm_provider != "openai_compatible":
            raise LLMConfigError("Only openai_compatible provider is supported in v1.")
        if not settings.llm_base_url or not settings.llm_model:
            raise LLMConfigError("LLM_BASE_URL and LLM_MODEL are required.")
        if not settings.llm_api_key:
            raise LLMConfigError("LLM_API_KEY is required.")

    async def judge(self, item: ItemSummary, requirement: str) -> JudgeResult:
        url = f"{settings.llm_base_url}/v1/chat/completions"
        payload = {
            "model": settings.llm_model,
            "temperature": settings.llm_temperature,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是一个二手商品筛选助手。只根据给定商品信息判断是否符合用户需求。"
                        "必须输出严格 JSON，不要输出 Markdown。"
                    ),
                },
                {
                    "role": "user",
                    "content": self._build_prompt(item, requirement),
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        content = data["choices"][0]["message"]["content"]
        parsed = _extract_json_object(content)
        return _coerce_judge(parsed, content)

    def _build_prompt(self, item: ItemSummary, requirement: str) -> str:
        return (
            "用户需求：\n"
            f"{requirement}\n\n"
            "商品信息：\n"
            f"标题：{item.title}\n"
            f"价格：{item.price}\n"
            f"地区：{item.area}\n"
            f"卖家：{item.seller}\n"
            f"发布时间：{item.publish_time}\n"
            f"详情：{item.description}\n"
            f"链接：{item.url}\n\n"
            "请判断该商品是否符合用户需求。输出 JSON，字段固定为：\n"
            '{"is_match": boolean, "confidence": 0-100, "reason": "简短原因", '
            '"matched_signals": ["命中的关键信号"]}\n'
            "如果只是泛泛相关、信息不足、普通商品出售、或不能确认符合需求，则 is_match=false。"
        )
