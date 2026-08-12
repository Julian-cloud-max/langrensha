"""OpenAI 兼容接口的 LLM 客户端。

支持所有提供 OpenAI 兼容 /chat/completions 的服务：
DeepSeek、Kimi、通义千问、豆包、OpenAI、OpenRouter、Ollama 等。
会尽量提取模型的思考内容（reasoning_content / thinking），
供前端"独立思考区"展示。
"""

import asyncio
import json
import logging

import aiohttp

logger = logging.getLogger(__name__)


class LLMError(Exception):
    pass


def normalize_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise LLMError("API 地址不能为空")
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


async def chat_completion(
    provider: dict,
    messages: list,
    temperature: float = 0.8,
    max_tokens: int = 1200,
    timeout: float = 90.0,
) -> dict:
    """调用模型，返回 {"content": str, "reasoning": str}。"""
    api_key = (provider.get("api_key") or "").strip()
    url = normalize_url(provider.get("api_url") or provider.get("base_url") or "")
    model = (provider.get("model") or provider.get("model_name") or "").strip()
    if not model:
        raise LLMError("模型名称不能为空")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }

    last_error = None
    for attempt in range(3):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=timeout)
                ) as resp:
                    text = await resp.text()
                    if resp.status >= 400:
                        raise LLMError(f"HTTP {resp.status}: {text[:300]}")
                    data = json.loads(text)
            return _extract(data)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning("LLM 调用失败（第 %d 次）: %s", attempt + 1, exc)
            await asyncio.sleep(2 * (attempt + 1))
    raise LLMError(f"模型调用失败: {last_error}")


def _extract(data: dict) -> dict:
    reasoning = ""
    content = ""
    try:
        choice = data["choices"][0]
        message = choice.get("message", {})
        content = (message.get("content") or "").strip()
        # DeepSeek / 部分国产模型返回思考内容
        reasoning = (
            message.get("reasoning_content")
            or message.get("thinking")
            or choice.get("reasoning_content")
            or ""
        )
        if isinstance(reasoning, str):
            reasoning = reasoning.strip()
        else:
            reasoning = ""
    except (KeyError, IndexError, TypeError):
        # 兼容部分返回 {"result": ...} 的接口
        content = str(data.get("result") or data.get("output") or data)
    return {"content": content, "reasoning": reasoning}

