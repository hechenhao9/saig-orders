"""Optional large-model hook for the community orders (#30-#34).

Every order works fully offline with its own rule/retrieval engine. If the operator sets
an OpenAI-compatible endpoint, the apps may use it to polish wording only; facts still come
from the order's own data, and any call failure silently falls back to the offline engine.

    SAIG_LLM_BASE_URL   e.g. https://api.deepseek.com/v1  or  http://127.0.0.1:11434/v1 (Ollama)
    SAIG_LLM_API_KEY    key (empty for local Ollama)
    SAIG_LLM_MODEL      e.g. deepseek-chat / qwen2.5:7b
"""
from __future__ import annotations

import json
import os
import urllib.request


def enabled() -> bool:
    return bool(os.environ.get("SAIG_LLM_BASE_URL") and os.environ.get("SAIG_LLM_MODEL"))


def status() -> dict:
    return {"enabled": enabled(), "model": os.environ.get("SAIG_LLM_MODEL") if enabled() else None}


def chat(messages: list[dict], temperature: float = 0.3, max_tokens: int = 600, timeout: float = 20) -> str | None:
    """Return the model's reply text, or None when disabled or on any error."""
    if not enabled():
        return None
    url = os.environ["SAIG_LLM_BASE_URL"].rstrip("/") + "/chat/completions"
    body = json.dumps({"model": os.environ["SAIG_LLM_MODEL"], "messages": messages,
                       "temperature": temperature, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + os.environ.get("SAIG_LLM_API_KEY", ""),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
