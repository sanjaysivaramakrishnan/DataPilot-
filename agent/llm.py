"""Thin, config-driven LLM client for local Ollama and OpenAI-compatible endpoints.

No API keys or credentials are used; all endpoints are expected to be local
or self-hosted open-weight servers (Ollama, llama.cpp, vLLM).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import time
from typing import Any

import requests

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OPENAI_URL = "http://127.0.0.1:8000/v1"


class LLMError(RuntimeError):
    """Raised when the LLM endpoint fails or returns an invalid payload."""


@dataclass
class LLMConfig:
    model: str = os.environ.get("DATAPILOT_MODEL", "qwen2.5-coder:7b")
    provider: str = os.environ.get("DATAPILOT_PROVIDER", "ollama")
    base_url: str | None = os.environ.get("DATAPILOT_BASE_URL")
    temperature: float = float(os.environ.get("DATAPILOT_TEMPERATURE", "0.0"))
    timeout: int = 300
    max_tokens: int = 2048
    num_ctx: int = 8192

    def resolved_base_url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.provider == "ollama":
            return DEFAULT_OLLAMA_URL
        if self.provider == "openai":
            return DEFAULT_OPENAI_URL
        raise ValueError(f"Unsupported provider: {self.provider!r}")


@dataclass
class LLMResponse:
    text: str
    model: str
    model_tag: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_s: float


class LLMClient:
    """Uniform chat wrapper over Ollama (/api/chat) and OpenAI-compatible (/chat/completions)."""

    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or LLMConfig()
        self._cached_model_tag: str | None = None

    def resolve_model_tag(self) -> str:
        """Query Ollama metadata for exact parameter/quantization info when available."""
        if self._cached_model_tag is not None:
            return self._cached_model_tag

        tag = self.config.model
        if self.config.provider == "ollama":
            url = f"{self.config.resolved_base_url()}/api/show"
            try:
                resp = requests.post(url, json={"model": self.config.model}, timeout=5)
                if resp.ok:
                    details = resp.json().get("details") or {}
                    param_size = details.get("parameter_size")
                    quant = details.get("quantization_level")
                    extra = " ".join(x for x in (param_size, quant) if x)
                    if extra:
                        tag = f"{self.config.model} [{extra}]"
            except requests.RequestException:
                pass

        self._cached_model_tag = tag
        return tag

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
    ) -> LLMResponse:
        temp = self.config.temperature if temperature is None else temperature
        start = time.perf_counter()

        if self.config.provider == "ollama":
            payload, text, p_tok, c_tok = self._call_ollama(messages, temp)
        elif self.config.provider == "openai":
            payload, text, p_tok, c_tok = self._call_openai(messages, temp)
        else:
            raise ValueError(f"Unsupported provider: {self.config.provider!r}")

        latency = time.perf_counter() - start
        _ = payload
        return LLMResponse(
            text=text,
            model=self.config.model,
            model_tag=self.resolve_model_tag(),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=p_tok + c_tok,
            latency_s=round(latency, 3),
        )

    def _call_ollama(
        self, messages: list[dict[str, str]], temperature: float
    ) -> tuple[dict[str, Any], str, int, int]:
        url = f"{self.config.resolved_base_url()}/api/chat"
        body = {
            "model": self.config.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": self.config.max_tokens,
                "num_ctx": self.config.num_ctx,
            },
        }
        try:
            resp = requests.post(url, json=body, timeout=self.config.timeout)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise LLMError(f"Ollama request failed ({url}): {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Invalid JSON from Ollama ({url}): {exc}") from exc

        message = data.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str):
            raise LLMError(f"Unexpected Ollama response payload: {data}")

        prompt_tokens = int(data.get("prompt_eval_count") or 0)
        completion_tokens = int(data.get("eval_count") or 0)
        return data, content, prompt_tokens, completion_tokens

    def _call_openai(
        self, messages: list[dict[str, str]], temperature: float
    ) -> tuple[dict[str, Any], str, int, int]:
        base = self.config.resolved_base_url()
        url = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
        body = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": self.config.max_tokens,
        }
        try:
            resp = requests.post(url, json=body, timeout=self.config.timeout)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise LLMError(f"OpenAI-compatible request failed ({url}): {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Invalid JSON from endpoint ({url}): {exc}") from exc

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise LLMError(f"Unexpected OpenAI-compatible payload: {data}")
        content = (choices[0].get("message") or {}).get("content")
        if not isinstance(content, str):
            raise LLMError(f"Missing message content in payload: {data}")

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        return data, content, prompt_tokens, completion_tokens


if __name__ == "__main__":
    import sys

    prompt = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Reply with: OK"
    client = LLMClient()
    reply = client.chat([{"role": "user", "content": prompt}])
    print(f"Model tag: {reply.model_tag}")
    print(f"Latency: {reply.latency_s}s | Tokens: {reply.total_tokens}")
    print(f"Reply: {reply.text}")
