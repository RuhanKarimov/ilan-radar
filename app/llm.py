"""Minimal Ollama client (local Qwen)."""
import json
import logging
import threading

import httpx

log = logging.getLogger("llm")
GPU_LOCK = threading.Lock()  # scan scoring, CV building and mail checks take turns on the GPU


class LLMUnavailable(Exception):
    pass


def available(settings: dict) -> bool:
    try:
        r = httpx.get(settings["llm"]["base_url"] + "/api/tags", timeout=5)
        names = [m.get("name", "") for m in r.json().get("models", [])]
        return any(n == settings["llm"]["model"] or n.startswith(settings["llm"]["model"] + ":") for n in names)
    except Exception:
        return False


def chat_json(settings: dict, system: str, user: str, schema: dict, temperature: float = 0.2) -> dict:
    cfg = settings["llm"]
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "think": False,
        "format": schema,
        "keep_alive": "15m",
        "options": {"temperature": temperature, "num_ctx": int(cfg.get("num_ctx", 8192))},
    }
    try:
        with GPU_LOCK:
            r = httpx.post(cfg["base_url"] + "/api/chat", json=payload, timeout=float(cfg.get("timeout_seconds", 180)))
    except httpx.HTTPError as e:
        raise LLMUnavailable(str(e)) from e
    if r.status_code != 200:
        raise LLMUnavailable(f"HTTP {r.status_code}: {r.text[:200]}")
    content = r.json().get("message", {}).get("content", "")
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start >= 0 and end > start:
            return json.loads(content[start:end + 1])
        raise
