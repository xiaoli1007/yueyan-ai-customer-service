"""DeepSeek（OpenAI 兼容）客户端：流式接收、usage/成本统计、重试、熔断、上下文裁剪。

仅使用 Python 标准库；无 Key / DEMO_MODE 时 get_mode() 返回 demo，上层走本地兜底。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from . import config
from .utils import now_str

_health_lock = threading.Lock()
_health = {"last_error": "", "last_ok_at": "", "last_error_at": ""}

_usage_lock = threading.Lock()
_started_at = now_str()
_usage = {
    "calls": 0,
    "successes": 0,
    "failures": 0,
    "retries": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "total_tokens": 0,
    "estimated_cost": 0.0,
    "last_used_at": "",
    "trimmed_messages": 0,
    "trimmed_tokens": 0,
}
_breaker = {"consecutive_failures": 0, "open_until": 0.0, "last_trip_at": ""}


class NonRetryableError(RuntimeError):
    """4xx 客户端错误：不重试、不累加熔断计数，直接上抛给上层降级。"""


def get_mode() -> str:
    if config.DEMO_MODE or not config.DEEPSEEK_API_KEY:
        return "demo"
    return "deepseek"


def health() -> dict:
    with _health_lock:
        out = dict(_health)
    with _usage_lock:
        out["breaker"] = dict(_breaker)
    return out


def usage_snapshot() -> dict:
    """返回累计调用/Token/估算成本，供 /api/llm/usage 与评测报告使用。"""
    with _usage_lock:
        out = dict(_usage)
        out["breaker"] = dict(_breaker)
    out.update({
        "started_at": _started_at,
        "model": config.DEEPSEEK_MODEL,
        "prices": {
            "input_per_1m": config.LLM_INPUT_COST_PER_1M,
            "output_per_1m": config.LLM_OUTPUT_COST_PER_1M,
            "unit": "由 LLM_INPUT_COST_PER_1M / LLM_OUTPUT_COST_PER_1M 配置的计价单位",
        },
        "note": "prompt/completion tokens 优先取 API usage；接口未返回时按字符数估算。",
    })
    return out


def _reset_breaker_locked() -> None:
    _breaker["consecutive_failures"] = 0
    _breaker["open_until"] = 0.0


def _mark_ok() -> None:
    with _health_lock:
        _health["last_ok_at"] = now_str()
        _health["last_error"] = ""
    with _usage_lock:
        _reset_breaker_locked()


def _mark_err(message: str) -> None:
    with _health_lock:
        _health["last_error"] = message[:300]
        _health["last_error_at"] = now_str()


def _begin_attempt() -> None:
    with _usage_lock:
        _usage["calls"] += 1


def _finish_success(prompt_tokens: int, completion_tokens: int, total_tokens: int | None = None) -> None:
    prompt_tokens = int(prompt_tokens or 0)
    completion_tokens = int(completion_tokens or 0)
    total_tokens = int(total_tokens or (prompt_tokens + completion_tokens))
    cost = (
        prompt_tokens / 1_000_000 * float(config.LLM_INPUT_COST_PER_1M or 0)
        + completion_tokens / 1_000_000 * float(config.LLM_OUTPUT_COST_PER_1M or 0)
    )
    with _usage_lock:
        _usage["successes"] += 1
        _usage["prompt_tokens"] += prompt_tokens
        _usage["completion_tokens"] += completion_tokens
        _usage["total_tokens"] += total_tokens
        _usage["estimated_cost"] = round(_usage["estimated_cost"] + cost, 8)
        _usage["last_used_at"] = now_str()
        _reset_breaker_locked()


def _finish_failure(nonretryable: bool = False) -> None:
    with _usage_lock:
        _usage["failures"] += 1
        if not nonretryable:
            _breaker["consecutive_failures"] += 1
            if _breaker["consecutive_failures"] >= int(config.LLM_BREAKER_FAILURES or 0):
                _breaker["open_until"] = time.time() + max(1, int(config.LLM_BREAKER_COOLDOWN_SECONDS or 60))
                _breaker["last_trip_at"] = now_str()


def _breaker_open() -> bool:
    with _usage_lock:
        return bool(_breaker["open_until"]) and time.time() < _breaker["open_until"]


def _estimate_tokens(text: str) -> int:
    text = text or ""
    cjk = sum(1 for ch in text if ord(ch) > 127)
    ascii_chars = len(text) - cjk
    return max(1, int(cjk * 1.1 + ascii_chars / 4) + 1)


def _truncate_to_tokens(text: str, budget: int) -> str:
    if budget <= 0:
        return ""
    if _estimate_tokens(text) <= budget:
        return text
    # 二分找到不超预算的最大前缀。
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _estimate_tokens(text[:mid]) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…" if lo < len(text) else text[:lo]


def _trim_messages(messages: list[dict], budget: int) -> tuple[list[dict], int]:
    """超长上下文裁剪：保留 system 与最近消息；返回 (messages, 估算丢弃 token)。"""
    msgs = [dict(m) for m in (messages or []) if isinstance(m, dict)]
    if not msgs or budget <= 0:
        return msgs, 0
    total = sum(_estimate_tokens(str(m.get("content", ""))) + 8 for m in msgs)
    if total <= budget:
        return msgs, 0
    system = msgs[0] if msgs[0].get("role") == "system" else None
    rest = msgs[1:] if system else msgs
    system_budget = 0
    kept_system = None
    if system:
        sys_text = str(system.get("content", ""))
        system_budget = min(_estimate_tokens(sys_text), max(120, budget // 2))
        kept_system = dict(system)
        kept_system["content"] = _truncate_to_tokens(sys_text, system_budget)
        system_budget = _estimate_tokens(kept_system["content"]) + 8
    remaining = max(80, budget - system_budget)
    kept: list[dict] = []
    used = 0
    for m in reversed(rest):
        content = str(m.get("content", ""))
        cost = _estimate_tokens(content) + 8
        if kept and used + cost > remaining:
            break
        if not kept and cost > remaining:
            m = dict(m)
            m["content"] = _truncate_to_tokens(content, max(24, remaining - 8))
            cost = _estimate_tokens(m["content"]) + 8
        kept.append(m)
        used += cost
    kept.reverse()
    out = ([kept_system] if kept_system else []) + kept
    new_total = sum(_estimate_tokens(str(m.get("content", ""))) + 8 for m in out)
    return out, max(0, total - new_total)


def _endpoint() -> str:
    base = config.DEEPSEEK_BASE_URL.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def stream_chat(messages: list[dict], temperature: float = 0.4, max_tokens: int = 700, timeout: int = 60):
    """单次流式调用（完整重试由 complete() 负责）；出错时抛 RuntimeError。"""
    if get_mode() != "deepseek":
        raise RuntimeError("DeepSeek 未启用")
    if _breaker_open():
        raise RuntimeError("LLM 熔断中：连续失败过多，冷却后再试")
    _begin_attempt()
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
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
    usage_obj: dict | None = None
    produced: list[str] = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                try:
                    line = raw.decode("utf-8").strip()
                except UnicodeDecodeError:
                    continue
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
                    usage_obj = obj["usage"]
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    produced.append(content)
                    yield content
        prompt_tokens = int((usage_obj or {}).get("prompt_tokens") or 0)
        completion_tokens = int((usage_obj or {}).get("completion_tokens") or 0)
        if not usage_obj:
            prompt_tokens = sum(_estimate_tokens(str(m.get("content", ""))) + 8 for m in messages)
            completion_tokens = _estimate_tokens("".join(produced))
        _finish_success(prompt_tokens, completion_tokens, (usage_obj or {}).get("total_tokens"))
        _mark_ok()
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        msg = f"HTTP {exc.code}: {body}"
        nonretryable = exc.code is not None and 400 <= int(exc.code) < 500
        _finish_failure(nonretryable=nonretryable)
        _mark_err(msg)
        if nonretryable:
            raise NonRetryableError(msg) from exc
        raise RuntimeError(msg) from exc
    except Exception as exc:  # noqa: BLE001 - 统一包装给上层降级演示模式
        msg = f"{type(exc).__name__}: {exc}"
        _finish_failure()
        _mark_err(msg)
        raise RuntimeError(msg) from exc


def complete(
    messages: list[dict], temperature: float = 0.4, max_tokens: int | None = None,
    timeout: int | None = None,
) -> str:
    """完整调用：上下文裁剪 + 超时/失败重试 + 熔断。"""
    if get_mode() != "deepseek":
        raise RuntimeError("DeepSeek 未启用")
    max_tokens = int(max_tokens or config.LLM_MAX_TOKENS)
    timeout = int(timeout or config.LLM_TIMEOUT_SECONDS)
    trimmed, dropped = _trim_messages(messages, int(config.CONTEXT_TOKEN_BUDGET or 0))
    if dropped:
        with _usage_lock:
            _usage["trimmed_messages"] = int(_usage.get("trimmed_messages", 0)) + 1
            _usage["trimmed_tokens"] = int(_usage.get("trimmed_tokens", 0)) + dropped
    retries = max(0, int(getattr(config, "LLM_MAX_RETRIES", 2) or 0))
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        if attempt > 0:
            with _usage_lock:
                _usage["retries"] += 1
        try:
            return "".join(stream_chat(trimmed, temperature=temperature, max_tokens=max_tokens, timeout=timeout))
        except NonRetryableError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _breaker_open() or "熔断中" in str(exc):
                break
            if attempt < retries:
                time.sleep(min(2.0, 0.5 * (attempt + 1)))
    raise last_exc or RuntimeError("DeepSeek 调用失败")
