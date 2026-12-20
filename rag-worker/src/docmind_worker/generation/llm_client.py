"""Async streaming LLM client supporting Groq, OpenAI, Gemini, and local Ollama."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

import httpx

from docmind_worker.config import Settings

logger = logging.getLogger(__name__)


class LLMClient:
    """Unified async streaming chat client across configured inference providers."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._provider = settings.llm_provider.strip().lower()
        self._model = settings.llm_model.strip()

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return f"{self._provider}:{self._model}"

    async def stream_completion(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        """Stream assistant text deltas from the configured LLM provider."""
        if self._provider == "groq":
            if not self._settings.groq_api_key:
                raise RuntimeError("GROQ_API_KEY is not set for LLM_PROVIDER=groq.")
            async for delta in self._stream_openai_compat(
                url="https://api.groq.com/openai/v1/chat/completions",
                api_key=self._settings.groq_api_key,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            ):
                yield delta
            return

        if self._provider == "openai":
            if not self._settings.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is not set for LLM_PROVIDER=openai.")
            async for delta in self._stream_openai_compat(
                url="https://api.openai.com/v1/chat/completions",
                api_key=self._settings.openai_api_key,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            ):
                yield delta
            return

        if self._provider == "gemini":
            if not self._settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not set for LLM_PROVIDER=gemini.")
            async for delta in self._stream_gemini(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            ):
                yield delta
            return

        if self._provider == "ollama":
            async for delta in self._stream_ollama(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            ):
                yield delta
            return

        raise ValueError(f"Unsupported LLM_PROVIDER '{self._settings.llm_provider}'.")

    async def _stream_openai_compat(
        self,
        *,
        url: str,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        payload = {
            "model": self._model,
            "temperature": self._settings.llm_temperature,
            "max_tokens": self._settings.llm_max_tokens,
            "stream": True,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        async with (
            httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client,
            client.stream("POST", url, headers=headers, json=payload) as resp,
        ):
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(f"LLM HTTP {resp.status_code} from {self._provider}: {body[:400]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                chunk = json.loads(data_str)
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta", {}).get("content")
                if delta:
                    yield str(delta)

    async def _stream_gemini(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:streamGenerateContent"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": self._settings.llm_temperature,
                "maxOutputTokens": self._settings.llm_max_tokens,
            },
        }
        async with (
            httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client,
            client.stream("POST", url, params={"key": self._settings.gemini_api_key, "alt": "sse"}, json=payload) as resp,
        ):
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(f"Gemini HTTP {resp.status_code}: {body[:400]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                chunk = json.loads(line[5:].strip())
                candidates = chunk.get("candidates") or []
                if not candidates:
                    continue
                parts = candidates[0].get("content", {}).get("parts") or []
                for part in parts:
                    text = part.get("text")
                    if text:
                        yield str(text)

    async def _stream_ollama(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self._model,
            "stream": True,
            "options": {
                "temperature": self._settings.llm_temperature,
                "num_predict": self._settings.llm_max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with (
            httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client,
            client.stream("POST", url, json=payload) as resp,
        ):
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(f"Ollama HTTP {resp.status_code}: {body[:400]}")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                message = chunk.get("message") or {}
                content = message.get("content")
                if content:
                    yield str(content)
                if chunk.get("done") is True:
                    break
