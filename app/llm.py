"""DeepSeek（OpenAI 兼容）客户端：服务端流式接收、异常记录、无 Key 降级标志。"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from . import config
from .utils import now_str

_health_lock = threading.Lock()
_health = {"last_error": "", "last_ok_at": "", "last_error_at": ""}


def get_mode() -> str:
    if config.DEMO_MODE or not config.DEEPSEEK_API_KEY:
        return "demo"
    return "deepseek"


def health() -> dict:
    with _health_lock:
        return dict(_health)


def _mark_ok() -> None:
    with _health_lock:
        _health["last_ok_at"] = now_str()
        _health["last_error"] = ""


def _mark_err(message: str) -> None:
    with _health_lock:
        _health["last_error"] = message[:300]
        _health["last_error_at"] = now_str()


def _endpoint() -> str:
    base = config.DEEPSEEK_BASE_URL.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def stream_chat(messages: list[dict], temperature: float = 0.4, max_tokens: int = 700, timeout: int = 60):
    """调用 DeepSeek 并以生成器返回增量文本；出错时抛 RuntimeError。"""
    if get_mode() != "deepseek":
        raise RuntimeError("DeepSeek 未启用")
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        _endpoint(),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": "Bearer " + config.DEEPSEEK_API_KEY,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                try:
                    line = raw.decode("utf-8").strip()
                except UnicodeDecodeError:
                    continue
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield content
        _mark_ok()
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        msg = f"HTTP {exc.code}: {body}"
        _mark_err(msg)
        raise RuntimeError(msg) from exc
    except Exception as exc:  # noqa: BLE001 - 统一包装给上层降级演示模式
        msg = f"{type(exc).__name__}: {exc}"
        _mark_err(msg)
        raise RuntimeError(msg) from exc


def complete(messages: list[dict], temperature: float = 0.4, max_tokens: int = 700, timeout: int = 60) -> str:
    return "".join(stream_chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=timeout))
