from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI

from backend.config import settings


def _encode_image_data_url(image_path: Path) -> str:
    b64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON from LLM output (handles fences, reasoning tags, and LaTeX escapes)."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        repaired = re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", cleaned)
        return json.loads(repaired, strict=False)


class LLMClient:
    def __init__(self) -> None:
        self._shared_client: AsyncOpenAI | None = None
        self._shared_client_key: tuple[str, str] | None = None

    def _client(self, session_id: str = "paper-wiki-default") -> tuple[AsyncOpenAI, dict[str, str]]:
        if not settings.openai_api_key or settings.openai_api_key.startswith("sk-replace"):
            raise RuntimeError(
                "尚未配置 OPENAI_API_KEY。请检查 .env 并填入你的 OpenAI 兼容接口地址与密钥。"
            )
        safe_session = re.sub(r"[^a-zA-Z0-9._-]+", "-", session_id).strip("-") or "paper-wiki-session"
        key = (settings.openai_api_key, settings.openai_base_url)
        if self._shared_client is None or self._shared_client_key != key:
            self._shared_client = AsyncOpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                timeout=180.0,
                max_retries=2,
                default_headers={"User-Agent": "PaperWikiMVP/1.0"},
            )
            self._shared_client_key = key
        return self._shared_client, {"x-opencode-session": safe_session}

    async def _stream_completion(
        self,
        client: AsyncOpenAI,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        reasoning_effort: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> str:
        """Use SSE streaming internally with model fallback chain and exponential backoff retry."""
        candidates = list(dict.fromkeys([m for m in [model, settings.feed_model, "beam-contributor"] if m]))
        last_exc: Exception | None = None
        for idx, cand_model in enumerate(candidates):
            for attempt in range(2 if idx == 0 else 1):
                kwargs: dict[str, Any] = {
                    "model": cand_model,
                    "messages": messages,
                    "temperature": temperature,
                    "stream": True,
                }
                if extra_headers:
                    kwargs["extra_headers"] = extra_headers
                if reasoning_effort:
                    kwargs["reasoning_effort"] = reasoning_effort
                try:
                    try:
                        stream = await client.chat.completions.create(**kwargs)
                    except Exception:
                        if reasoning_effort:
                            kwargs.pop("reasoning_effort", None)
                            stream = await client.chat.completions.create(**kwargs)
                        else:
                            raise
                    chunks: list[str] = []
                    async for chunk in stream:
                        delta = chunk.choices[0].delta.content if chunk.choices else None
                        if delta:
                            chunks.append(delta)
                    result = "".join(chunks).strip()
                    if result:
                        return result
                    raise RuntimeError("Empty LLM stream response")
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc).lower()
                    if any(k in msg for k in ("400", "404", "not included", "not found", "unsupported")):
                        print(f"[llm_client] model={cand_model} unavailable, falling back...")
                        break
                    if attempt == 0:
                        await asyncio.sleep(1.5)
        if last_exc:
            raise last_exc
        raise RuntimeError("LLM completion failed")

    async def chat(
        self,
        system_prompt: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        temperature: float = 0.2,
        session_id: str = "paper-wiki-default",
        reasoning_effort: str | None = None,
        model_override: str | None = None,
    ) -> str:
        client, extra_headers = self._client(session_id=session_id)
        target_model = model_override or settings.openai_model
        use_vision = bool(settings.enable_vision and image_paths and not model_override)

        if use_vision:
            content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
            for img in image_paths[:4]:
                if img.exists():
                    data_url = await asyncio.to_thread(_encode_image_data_url, img)
                    content.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": data_url},
                        }
                    )
            try:
                return await self._stream_completion(
                    client=client,
                    model=settings.vision_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": content},
                    ],
                    temperature=temperature,
                    reasoning_effort=reasoning_effort,
                    extra_headers=extra_headers,
                )
            except Exception as exc:
                err_msg = str(exc).lower()
                if any(
                    k in err_msg
                    for k in ("image", "vision", "multimodal", "content", "400", "connection", "timeout", "payload", "413", "disconnected")
                ):
                    pass
                else:
                    raise

        try:
            return await self._stream_completion(
                client=client,
                model=target_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_text},
                ],
                temperature=temperature,
                reasoning_effort=reasoning_effort,
                extra_headers=extra_headers,
            )
        except Exception:
            # If fast feed model fails or is unavailable, gracefully fall back to primary model
            if model_override and model_override != settings.openai_model:
                return await self._stream_completion(
                    client=client,
                    model=settings.openai_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_text},
                    ],
                    temperature=temperature,
                    reasoning_effort=reasoning_effort,
                    extra_headers=extra_headers,
                )
            raise

    async def embed_text(self, text: str) -> list[float]:
        """Generate dense embedding vector for semantic cross-paper retrieval (best-effort)."""
        if not text.strip():
            return []
        try:
            client, extra_headers = self._client(session_id="paper-wiki-embed")
            resp = await client.embeddings.create(
                model=settings.embedding_model,
                input=text[:6000],
                extra_headers=extra_headers,
            )
            return list(resp.data[0].embedding)
        except Exception:
            return []


llm_client = LLMClient()
