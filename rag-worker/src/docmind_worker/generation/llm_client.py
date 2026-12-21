"""Async streaming LLM client supporting Groq, OpenAI, Gemini, and local Ollama."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from docmind_worker.config import Settings


async def _raise_for_llm_status(resp: httpx.Response, label: str) -> None:
    if resp.status_code >= 400:
        body = (await resp.aread()).decode("utf-8", errors="replace")
        raise RuntimeError(f"{label} HTTP {resp.status_code}: {body[:400]}")


def _extract_openai_delta(data_str: str) -> str:
    chunk = json.loads(data_str)
    choices = chunk.get("choices") or []
    delta = choices[0].get("delta", {}).get("content") if choices else None
    return str(delta) if delta else ""


def _extract_gemini_parts(data_str: str) -> list[str]:
    chunk = json.loads(data_str)
    candidates = chunk.get("candidates") or []
    parts = candidates[0].get("content", {}).get("parts") if candidates else None
    return [str(p["text"]) for p in (parts or []) if p.get("text")]


def _parse_sse_data_line(line: str) -> str | None:
    if not line or not line.startswith("data:"):
        return None
    val = line[5:].strip()
    return None if val == "[DONE]" else val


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

    def _provider_config(self) -> tuple[str, str]:
        if self._provider == "groq":
            return "https://api.groq.com/openai/v1/chat/completions", self._settings.groq_api_key
        if self._provider == "openai":
            return "https://api.openai.com/v1/chat/completions", self._settings.openai_api_key
        raise ValueError(f"Unsupported LLM_PROVIDER '{self._settings.llm_provider}'.")

    async def stream_completion(self, *, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        if self._provider in {"groq", "openai"}:
            url, api_key = self._provider_config()
            if not api_key:
                raise RuntimeError(f"API key is not set for LLM_PROVIDER={self._provider}.")
            async for delta in self._stream_openai_compat(url=url, api_key=api_key, system_prompt=system_prompt, user_prompt=user_prompt):
                yield delta
            return
        if self._provider == "gemini":
            if not self._settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not set for LLM_PROVIDER=gemini.")
            async for delta in self._stream_gemini(system_prompt=system_prompt, user_prompt=user_prompt):
                yield delta
            return
        if self._provider == "ollama":
            async for delta in self._stream_ollama(system_prompt=system_prompt, user_prompt=user_prompt):
                yield delta
            return
        raise ValueError(f"Unsupported LLM_PROVIDER '{self._settings.llm_provider}'.")

    async def _stream_openai_compat(self, *, url: str, api_key: str, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": self._settings.llm_temperature,
            "max_tokens": self._settings.llm_max_tokens,
            "stream": True,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        }
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client, client.stream("POST", url, headers=headers, json=payload) as resp:
            await _raise_for_llm_status(resp, self._provider)
            async for line in resp.aiter_lines():
                data_str = _parse_sse_data_line(line)
                if data_str and (delta := _extract_openai_delta(data_str)):
                    yield delta

    async def _stream_gemini(self, *, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:streamGenerateContent"
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": self._settings.llm_temperature, "maxOutputTokens": self._settings.llm_max_tokens},
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client, client.stream("POST", url, params={"key": self._settings.gemini_api_key, "alt": "sse"}, json=payload) as resp:
            await _raise_for_llm_status(resp, "Gemini")
            async for line in resp.aiter_lines():
                if (data_str := _parse_sse_data_line(line)):
                    for text in _extract_gemini_parts(data_str):
                        yield text

    async def _stream_ollama(self, *, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": self._model,
            "stream": True,
            "options": {"temperature": self._settings.llm_temperature, "num_predict": self._settings.llm_max_tokens},
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client, client.stream("POST", url, json=payload) as resp:
            await _raise_for_llm_status(resp, "Ollama")
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                content = (chunk.get("message") or {}).get("content")
                if content:
                    yield str(content)
                if chunk.get("done") is True:
                    break
