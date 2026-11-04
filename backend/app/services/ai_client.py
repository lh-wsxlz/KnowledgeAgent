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


def _endpoint(path: str) -> str:
    return f"{settings.OPENAI_BASE_URL.rstrip('/')}/{path.lstrip('/')}"


def _headers() -> dict[str, str]:
    if not settings.OPENAI_API_KEY:
        raise RuntimeError("未配置 OPENAI_API_KEY")
    return {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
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


async def chat_json(system: str, user: str) -> dict[str, Any]:
    response = await get_client().post(
        _endpoint("chat/completions"),
        headers=_headers(),
        json={
            "model": settings.OPENAI_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": settings.AI_REVIEW_MAX_TOKENS,
        },
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return parse_json_object(content)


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
    return response.json()["choices"][0]["message"]["content"]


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
            delta = payload["choices"][0].get("delta", {}).get("content")
            if delta:
                yield delta


async def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    response = await get_client().post(
        _endpoint("embeddings"),
        headers=_headers(),
        json={
            "model": settings.OPENAI_EMBEDDING_MODEL,
            "input": texts,
        },
    )
    response.raise_for_status()

    data = sorted(response.json()["data"], key=lambda item: item["index"])
    return [item["embedding"] for item in data]
