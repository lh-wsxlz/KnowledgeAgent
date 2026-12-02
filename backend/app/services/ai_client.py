import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.config import settings


_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.AI_REQUEST_TIMEOUT, connect=15),
            limits=httpx.Limits(
                max_connections=10,
                max_keepalive_connections=5,
            ),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def _endpoint(path: str, base_url: str | None = None) -> str:
    return f"{(base_url or settings.OPENAI_BASE_URL).rstrip('/')}/{path.lstrip('/')}"


def _headers(api_key: str | None = None) -> dict[str, str]:
    key = api_key or settings.OPENAI_API_KEY
    if not key:
        raise RuntimeError("未配置模型 API Key")
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def parse_json_object(content: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("模型没有返回 JSON 对象")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("模型返回的 JSON 不是对象")
    return value


class AIJSONError(ValueError):
    def __init__(self, message: str, raw_content: str) -> None:
        super().__init__(message)
        self.raw_content = raw_content


def _message_content(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
             str(part.get("text", ""))
            for part in content
            if isinstance(part, dict)
        )
    return ""


def _first_choice(payload: dict[str, Any]) -> dict[str, Any]:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        error = payload.get("error")
        raise RuntimeError(
            f"模型响应缺少 choices：{error or payload}"
        )
    return choices[0]


def _stream_delta(payload: dict[str, Any]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) else ""


def empty_usage() -> dict[str, int]:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "calls": 0,
    }


def _record_usage(
    usage: dict[str, int] | None,
    payload: dict[str, Any],
) -> None:
    if usage is None:
        return
    source = payload.get("usage") or {}
    prompt_tokens = int(source.get("prompt_tokens", source.get("input_tokens", 0)) or 0)
    completion_tokens = int(
        source.get("completion_tokens", source.get("output_tokens", 0)) or 0
    )
    total_tokens = int(source.get("total_tokens", prompt_tokens + completion_tokens) or 0)
    usage["prompt_tokens"] += prompt_tokens
    usage["completion_tokens"] += completion_tokens
    usage["total_tokens"] += total_tokens
    usage["calls"] += 1


async def _chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float,
    usage: dict[str, int] | None = None,
    max_tokens: int | None = None,
) -> tuple[str, str | None]:
    response = await get_client().post(
        _endpoint("chat/completions"),
        headers=_headers(),
        json={
            "model": settings.OPENAI_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens or settings.AI_REVIEW_MAX_TOKENS,
        },
    )
    response.raise_for_status()
    payload = response.json()
    _record_usage(usage, payload)
    choice = _first_choice(payload)
    return _message_content(choice.get("message") or {}), choice.get("finish_reason")


async def chat_json(
    system: str,
    user: str,
    *,
    usage: dict[str, int] | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    content, finish_reason = await _chat_completion(
        messages,
        temperature=0.2,
        usage=usage,
        max_tokens=max_tokens,
    )
    try:
        return parse_json_object(content)
    except (ValueError, json.JSONDecodeError) as first_error:
        if finish_reason == "length":
            raise AIJSONError(
                "模型输出达到 max_tokens 上限，JSON 被截断",
                content,
            ) from first_error
        repair_messages = [
            {
                "role": "system",
                "content": (
                    f"{system}\n"
                    "即使输入是一道问题，也不要回答问题。你的唯一任务是审核并输出 JSON。"
                    "必须严格输出一个 JSON 对象，不能输出解释、Markdown 或任何前后缀。"
                ),
            },
            {"role": "user", "content": user},
        ]
        if content.strip():
            repair_messages.extend(
                [
                    {"role": "assistant", "content": content[:6000]},
                    {
                        "role": "user",
                        "content": (
                            "上面的响应不符合格式或可能被截断。请重新完成原任务，"
                            "严格按照原系统提示要求的完整 JSON 字段输出。"
                        ),
                    },
                ]
            )
        repaired, repaired_finish = await _chat_completion(
            repair_messages,
            temperature=0,
            usage=usage,
            max_tokens=max_tokens,
        )
        try:
            return parse_json_object(repaired)
        except (ValueError, json.JSONDecodeError) as second_error:
            raw = repaired or content
            preview = raw.strip().replace("\n", " ")[:300]
            raise AIJSONError(
                (
                    f"模型连续两次未返回有效 JSON；"
                    f"finish_reason={repaired_finish or finish_reason or 'unknown'}；"
                    f"模型内容开头：{preview or '<empty>'}"
                ),
                raw,
            ) from second_error


async def chat_text(messages: list[dict[str, str]], temperature: float = 0.3) -> str:
    response = await get_client().post(
        _endpoint("chat/completions"),
        headers=_headers(),
        json={
            "model": settings.OPENAI_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": settings.AI_REVIEW_MAX_TOKENS,
        },
    )
    response.raise_for_status()
    choice = _first_choice(response.json())
    return _message_content(choice.get("message") or {})


async def stream_chat(
    messages: list[dict[str, str]],
) -> AsyncIterator[str]:
    async with get_client().stream(
        "POST",
        _endpoint("chat/completions"),
        headers=_headers(),
        json={
            "model": settings.OPENAI_MODEL,
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": settings.AI_REVIEW_MAX_TOKENS,
            "stream": True,
        },
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            payload = json.loads(data)
            delta = _stream_delta(payload)
            if delta:
                yield delta


async def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    response = await get_client().post(
        _endpoint("embeddings", settings.embedding_base_url),
        headers=_headers(settings.embedding_api_key),
        json={
            "model": settings.OPENAI_EMBEDDING_MODEL,
            "input": texts,
        },
    )
    response.raise_for_status()

    data = response.json().get("data")
    if not isinstance(data, list) or not data:
        raise RuntimeError("Embedding 接口没有返回向量")
    data = sorted(data, key=lambda item: item["index"])
    return [item["embedding"] for item in data]
