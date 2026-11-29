from __future__ import annotations

import json
import os
import shutil
import subprocess
from time import perf_counter
from typing import Any

from .llm import (
    LLMResponseError,
    OpenAICompatiblePlanner,
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderNotConfiguredError,
    ProviderTimeoutError,
)
from .models import ProviderConfig
from .semantic_planner import SemanticAgentPlanner
from .service import DocumentService
from .symbols import SymbolRegistry


def _completion(provider: ProviderConfig, prompt: str) -> str:
    executable = shutil.which("kimi")
    if executable is None:
        raise ProviderNotConfiguredError("Kimi CLI is not installed", provider=provider)
    model = provider.model or ""
    alias = model if model.startswith("kimi-code/") else f"kimi-code/{model}"
    env = os.environ.copy()
    if provider.thinking_level:
        env["KIMI_MODEL_THINKING_EFFORT"] = provider.thinking_level
    command = [
        executable,
        "--model", alias,
        "--output-format", "stream-json",
        "--prompt", "Do not call tools, read files, or edit files. Answer only with the requested content.\n\n" + prompt,
    ]
    timeout = provider.timeout_seconds or 600
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProviderTimeoutError(
            f"Kimi CLI did not finish within {timeout:g} seconds",
            provider=provider,
            timeout_seconds=timeout,
        ) from exc
    except OSError as exc:
        raise ProviderConnectionError("could not start Kimi CLI", provider=provider) from exc
    if result.returncode:
        detail = (result.stderr or "").casefold()
        if "unauthorized" in detail or "authentication" in detail or "401" in detail:
            raise ProviderAuthenticationError("Kimi CLI authentication failed", provider=provider)
        if "not configured" in detail:
            raise ProviderNotConfiguredError("Kimi CLI model is not configured", provider=provider)
        raise ProviderConnectionError("Kimi CLI could not complete the request", provider=provider)

    parts: list[str] = []
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("role") != "assistant":
            continue
        content = event.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, (dict, list)):
            parts.append(json.dumps(content, ensure_ascii=False))
    text = "".join(parts).strip()
    if not text:
        raise LLMResponseError("Kimi CLI returned no assistant completion", provider=provider)
    return text


class KimiCliPlanner(OpenAICompatiblePlanner):
    def test_provider(self, override: ProviderConfig | None) -> dict[str, Any]:
        provider = self._resolve_provider(override, self.provider_policy, self.max_timeout_seconds)
        started = perf_counter()
        content = _completion(provider, "Reply with OK.")
        return {
            "ok": bool(content.strip()),
            "base_url": provider.base_url,
            "model": provider.model,
            "method": "chat_completion",
            "model_available": True,
            "available_model_count": None,
            "latency_ms": round((perf_counter() - started) * 1000),
            "message": "Kimi CLI managed login completed a real completion",
        }


class KimiCliSemanticPlanner(SemanticAgentPlanner):
    def __init__(self, service: DocumentService, symbols: SymbolRegistry, **kwargs: Any):
        super().__init__(service, symbols, **kwargs)
        transport_kwargs = {
            key: kwargs[key]
            for key in ("provider_policy", "max_response_bytes", "max_timeout_seconds")
            if key in kwargs
        }
        self.provider_transport = KimiCliPlanner(service, symbols, **transport_kwargs)

    def _request_model_json(
        self,
        provider: ProviderConfig,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        repair: bool = False,
    ) -> dict[str, Any]:
        content = _completion(
            provider,
            f"System instructions:\n{system_prompt}\n\nUser request:\n{user_prompt}",
        )
        return self.provider_transport._parse_json(content, provider)


__all__ = ["KimiCliPlanner", "KimiCliSemanticPlanner"]
