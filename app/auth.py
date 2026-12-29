"""轻量会话鉴权：HMAC 签名 Cookie + CSRF token（仅标准库）。

角色：admin（老板/店长）与 agent（坐席）。
本地演示可关闭 AUTH_ENABLED；上线/公网部署必须启用并配置强密码与 AUTH_SECRET。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from . import config


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(payload_b64: str) -> str:
    return hmac.new(config.AUTH_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()


def _credentials() -> dict[str, tuple[str, str]]:
    """返回 {角色: (用户名, 密码)}。空密码不构成可登录账号。"""
    out: dict[str, tuple[str, str]] = {}
    if config.ADMIN_PASSWORD:
        out["admin"] = (config.ADMIN_USERNAME, config.ADMIN_PASSWORD)
    if config.AGENT_PASSWORD:
        out["agent"] = (config.AGENT_USERNAME, config.AGENT_PASSWORD)
    return out


def login(username: str, password: str) -> str | None:
    """校验用户名/密码；成功返回角色，失败返回 None。"""
    username = (username or "").strip()
    password = password or ""
    for role, (u, p) in _credentials().items():
        # 即使用户名不匹配也执行一次比较，避免简单的时序差异
        u_ok = hmac.compare_digest(username, u)
        p_ok = hmac.compare_digest(password, p)
        if u_ok and p_ok:
            return role
    return None


def create_session(role: str, username: str = "") -> tuple[str, str]:
    """创建 HMAC 签名会话，返回 (cookie_token, csrf_token)。"""
    csrf = secrets.token_urlsafe(24)
    payload = {
        "role": role, "username": (username or "")[:80],
        "exp": int(time.time()) + int(config.SESSION_TTL_SECONDS), "csrf": csrf, "iat": int(time.time()),
    }
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    token = f"{payload_b64}.{_sign(payload_b64)}"
    return token, csrf


def verify_session(token: str | None) -> dict | None:
    """验证签名、格式、角色与过期时间；失败返回 None。"""
    if not token or "." not in token:
        return None
    payload_b64, sig = token.rsplit(".", 1)
    if not payload_b64 or not sig:
        return None
    expected = _sign(payload_b64)
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(_b64d(payload_b64).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    role = payload.get("role")
    exp = payload.get("exp")
    if role not in ("admin", "agent") or not isinstance(exp, (int, float)) or exp < time.time():
        return None
    if not config.AUTH_SECRET:
        return None
    return payload


def parse_cookie(header: str | None) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in (header or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            cookies[k] = v.strip()
    return cookies


def verify_csrf(session_payload: dict | None, provided: str | None) -> bool:
    expected = (session_payload or {}).get("csrf") or ""
    return bool(expected) and bool(provided) and hmac.compare_digest(expected, str(provided))
