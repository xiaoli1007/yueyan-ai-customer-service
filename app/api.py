"""HTTP 接口层：标准库 ThreadingHTTPServer + 静态资源 + JSON API。

安全边界：
- 管理端（坐席台/看板/线索/设置/知识重载/数据导出）按角色鉴权；
- 客户对话 API 为公开入口，做 Origin 校验与限流；
- 抖音 Webhook 独立放行（不要求登录 Cookie），但强制验签；
- 有会话的写请求需 CSRF 头；无会话的客户公开接口靠 SameSite/Origin/限流降低滥用。
"""
from __future__ import annotations

import json
import logging
import mimetypes
import re
import socket
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import __version__, auth, chat, config, douyin, guardrails, llm, store
from .utils import now_str

_log = logging.getLogger("yueyan.api")

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}
_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

# ---------- 进程内限流（滑动窗口，有界内存） ----------
# 仅对单进程有效：多 worker / 多副本部署时各算各的，需要在反向代理或共享存储层再做一次限流。
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_RATE_MAX_BUCKETS = 4096
_RATE_SWEEP_SECONDS = 60.0
_rate_last_sweep = 0.0
_READ_JSON_MAX = 64 * 1024
_WEBHOOK_MAX = 256 * 1024


def _parse_content_length(value: str | None, max_bytes: int) -> int:
    """解析 Content-Length；负数/非法/超限一律抛 ValueError，避免 rfile.read(-1) 挂起线程。"""
    if value in (None, ""):
        return 0
    try:
        length = int(value)
    except (TypeError, ValueError):
        raise ValueError("Content-Length 不是合法整数")
    if length < 0:
        raise ValueError("Content-Length 不能为负数")
    if length > max_bytes:
        raise ValueError("请求体过大")
    return length


def _session_cookie_headers(token: str, csrf: str) -> list[str]:
    """会话 Cookie 头；Secure 只由部署侧 config.COOKIE_SECURE 决定，不信任 X-Forwarded-Proto。"""
    max_age = int(config.SESSION_TTL_SECONDS)
    secure = "; Secure" if config.COOKIE_SECURE else ""
    return [
        f"yueyan_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{secure}",
        f"yueyan_csrf={csrf}; Path=/; SameSite=Strict; Max-Age={max_age}{secure}",
    ]


def _rate_sweep(now: float) -> None:
    """清掉窗口内已无记录的桶；仍超上限时淘汰最久未活跃的桶。"""
    global _rate_last_sweep
    if now - _rate_last_sweep >= _RATE_SWEEP_SECONDS:
        _rate_last_sweep = now
        stale = [k for k, q in _RATE_BUCKETS.items() if not q or now - q[-1] >= 60.0]
        for k in stale:
            _RATE_BUCKETS.pop(k, None)


def _rate_cap() -> None:
    """硬上限：防止扫描/伪造 IP 把字典撑大（每次写入后都生效）。"""
    while len(_RATE_BUCKETS) > _RATE_MAX_BUCKETS:
        oldest = min(_RATE_BUCKETS, key=lambda k: _RATE_BUCKETS[k][-1] if _RATE_BUCKETS[k] else 0.0)
        _RATE_BUCKETS.pop(oldest, None)


def _rate_allow(key: str, limit: int) -> bool:
    if limit <= 0:
        return True
    now = time.monotonic()
    with _RATE_LOCK:
        _rate_sweep(now)
        q = _RATE_BUCKETS[key]
        while q and now - q[0] >= 60.0:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        _rate_cap()
        return True


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"YueyanAI/{__version__}"

    # ---------- 基础响应 ----------
    def log_message(self, fmt, *args):  # noqa: A003 - BaseHTTPRequestHandler 约定
        if self.command != "GET":
            _log.info("%s %s", self.command, urlsplit(self.path).path)

    def _send(self, status: int, body: bytes | str = b"", content_type: str = "application/json; charset=utf-8",
              extra_headers: list[tuple[str, str]] | None = None) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", _CSP)
        for k, v in extra_headers or []:
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, status: int, obj, extra_headers: list[tuple[str, str]] | None = None) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False, default=str), extra_headers=extra_headers)

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    # ---------- 鉴权 / CSRF / Origin ----------
    def _client_ip(self) -> str:
        try:
            return str(self.client_address[0])
        except Exception:  # noqa: BLE001
            return "unknown"

    def _session(self) -> dict | None:
        cookies = auth.parse_cookie(self.headers.get("Cookie"))
        return auth.verify_session(cookies.get("yueyan_session"))

    def _auth_role(self) -> tuple[str | None, dict | None]:
        if not config.AUTH_ENABLED:
            return "admin", {"role": "admin", "username": "demo", "csrf": "", "bypass": True}
        sess = self._session()
        if not sess:
            return None, None
        return sess.get("role"), sess

    def _require(self, roles: tuple[str, ...] = ("admin", "agent")) -> dict | None:
        role, sess = self._auth_role()
        if role is None:
            self._error(401, "请先登录")
            return None
        if role not in roles:
            self._error(403, "权限不足")
            return None
        return sess

    def _reauth_admin(self, sess: dict | None) -> bool:
        """敏感操作二次确认：启用鉴权时必须输入当前管理员密码。"""
        if not config.AUTH_ENABLED:
            return True  # 本地演示模式；仍写审计
        if not sess:
            return False
        return auth.verify_user_password(
            sess.get("role", ""), sess.get("username", ""), self.headers.get("X-Reauth-Password") or ""
        )

    def _audit_event(self, actor: str, role: str, action: str, target: str = "", detail: str = "") -> None:
        try:
            store.add_audit_log(
                action=action, actor=actor, role=role, target=target, detail=detail, ip=self._client_ip(),
            )
        except Exception:  # noqa: BLE001
            _log.exception("audit log write failed action=%s", action)

    def _audit(self, sess: dict | None, action: str, target: str = "", detail: str = "") -> None:
        self._audit_event(
            (sess or {}).get("username", ""), (sess or {}).get("role", ""),
            action, target=target, detail=detail,
        )

    def _origin_ok(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip().rstrip("/")
        if not origin:
            return True  # 非浏览器/同源请求；浏览器跨站请求会带 Origin
        host = (self.headers.get("Host") or "").strip()
        try:
            o = urlsplit(origin)
        except Exception:  # noqa: BLE001
            return False
        if host and o.scheme in ("http", "https") and o.netloc == host:
            return True
        return origin in config.ALLOWED_ORIGINS

    def _csrf_ok(self) -> bool:
        """

        未启用鉴权时跳过；匿名客户的公开 API 没有会话 Cookie，交给 SameSite + Origin + 限流。
        只要请求带了有效会话 Cookie，所有非 GET 请求都必须带匹配的 X-CSRF-Token。
        """
        if not config.AUTH_ENABLED:
            return True
        sess = self._session()
        if not sess:
            return True
        return auth.verify_csrf(sess, self.headers.get("X-CSRF-Token"))

    def _set_session_cookie(self, token: str, csrf: str) -> None:
        for c in _session_cookie_headers(token, csrf):
            self.send_header("Set-Cookie", c)

    def _clear_session_cookie(self) -> None:
        for name in ("yueyan_session", "yueyan_csrf"):
            self.send_header("Set-Cookie", f"{name}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")

    def _read_json(self) -> dict:
        length = _parse_content_length(self.headers.get("Content-Length"), _READ_JSON_MAX)
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("请求体不是合法的 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体应为 JSON 对象")
        return data

    # ---------- 静态文件 ----------
    def _serve_file(self, path: Path) -> None:
        try:
            resolved = path.resolve()
            static_root = config.STATIC_DIR.resolve()
            if not resolved.is_relative_to(static_root) or not resolved.is_file():
                return self._error(404, "Not Found")
            data = resolved.read_bytes()
        except OSError:
            return self._error(404, "Not Found")
        ctype = _MIME.get(resolved.suffix.lower()) or mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
        self._send(200, data, ctype)

    def _serve_asset(self, rel: str) -> None:
        rel = rel.lstrip("/")
        assets_root = (config.STATIC_DIR / "assets").resolve()
        candidate = (assets_root / rel).resolve()
        if not candidate.is_relative_to(assets_root) or not candidate.is_file():
            return self._error(404, "Not Found")
        try:
            data = candidate.read_bytes()
        except OSError:
            return self._error(404, "Not Found")
        ctype = _MIME.get(candidate.suffix.lower()) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        self._send(200, data, ctype)

    def _serve_protected_page(self, roles: tuple[str, ...], next_path: str, file_name: str) -> None:
        role, _sess = self._auth_role()
        if role is None:
            return self._redirect("/login?next=" + quote(next_path))
        if role not in roles:
            return self._redirect("/agent" if role == "agent" else "/login")
        self._serve_file(config.STATIC_DIR / file_name)

    # ---------- GET ----------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if path.startswith("/api/") and not _rate_allow(f"get:{self._client_ip()}", config.RATE_LIMIT_PER_MINUTE):
            return self._error(429, "请求过于频繁，请稍后再试")
        try:
            if path in ("/", "/index.html"):
                return self._serve_file(config.STATIC_DIR / "index.html")
            if path in ("/login", "/login.html"):
                return self._serve_file(config.STATIC_DIR / "login.html")
            if path in ("/agent", "/agent/"):
                return self._serve_protected_page(("admin", "agent"), "/agent", "agent.html")
            if path in ("/dashboard", "/dashboard/"):
                return self._serve_protected_page(("admin",), "/dashboard", "dashboard.html")
            if path in ("/douyin-sim", "/douyin-sim/", "/douyin"):
                return self._serve_protected_page(("admin", "agent"), "/douyin-sim", "douyin.html")
            if path == "/favicon.ico":
                return self._serve_file(config.STATIC_DIR / "assets" / "favicon.svg")
            if path.startswith("/assets/"):
                return self._serve_asset(path[len("/assets/"):])

            if path == "/api/health":
                try:
                    store.get_ai_enabled()
                    db_ok = True
                except Exception:  # noqa: BLE001
                    db_ok = False
                return self._json(200 if db_ok else 503, {
                    "ok": db_ok, "status": "ok" if db_ok else "degraded",
                    "version": __version__, "time": now_str(),
                    "llm_mode": llm.get_mode(), "auth_enabled": bool(config.AUTH_ENABLED), "db": db_ok,
                })
            if path == "/api/auth/me":
                role, sess = self._auth_role()
                return self._json(200, {
                    "auth_enabled": bool(config.AUTH_ENABLED), "authenticated": role is not None,
                    "role": role, "username": (sess or {}).get("username", "") if sess else "",
                    "csrf": (sess or {}).get("csrf") if sess else None,
                })
            if path == "/api/meta":
                return self._json(200, chat.get_meta())
            if path == "/api/llm/usage":
                if self._require(("admin",)) is None:
                    return None
                return self._json(200, llm.usage_snapshot())
            if path == "/api/agent/conversations":
                if self._require(("admin", "agent")) is None:
                    return None
                return self._json(200, {"conversations": store.list_conversations(limit=100)})
            m = re.fullmatch(r"/api/agent/conversations/([A-Za-z0-9_]+)", path)
            if m:
                if self._require(("admin", "agent")) is None:
                    return None
                return self._json(200, chat.get_state(m.group(1)))
            m = re.fullmatch(r"/api/conversations/([A-Za-z0-9_]+)", path)
            if m:
                # 公开客户接口：cid 是 bearer 凭证，返回的消息/线索必须再次脱敏。
                return self._json(200, chat.get_public_state(m.group(1)))
            if path == "/api/dashboard":
                if self._require(("admin",)) is None:
                    return None
                rng = (query.get("range") or ["today"])[0]
                include_demo = (query.get("include_demo") or ["1"])[0].strip().lower() not in ("0", "false", "no", "off")
                return self._json(200, store.compute_dashboard(rng, include_demo=include_demo))
            if path == "/api/dashboard/leads":
                if self._require(("admin",)) is None:
                    return None
                leads = store.list_leads(limit=100)
                for lead in leads:
                    lead["contact"] = guardrails.mask_contact(lead.get("contact_type", ""), lead.get("contact", ""))
                return self._json(200, {"leads": leads})
            if path == "/api/data/export":
                sess = self._require(("admin",))
                if sess is None:
                    return None
                if not self._reauth_admin(sess):
                    return self._error(403, "导出需要管理员密码二次确认（X-Reauth-Password）")
                self._audit(sess, "data.export", target="all", detail="export all business tables")
                return self._json(200, store.export_all_data())
            if path == "/api/audit/logs":
                if self._require(("admin",)) is None:
                    return None
                return self._json(200, {"logs": store.list_audit_logs(limit=100)})
            if path == "/api/douyin/status":
                if self._require(("admin", "agent")) is None:
                    return None
                return self._json(200, douyin.get_status(include_recent=True))
            if path == "/api/douyin/simulate/session":
                if self._require(("admin", "agent")) is None:
                    return None
                user_id = (query.get("user_id") or [""])[0].strip()
                if not user_id:
                    return self._error(400, "缺少 user_id")
                return self._json(200, {"user_id": user_id, "state": douyin.get_session_state(user_id)})
            return self._error(404, "接口不存在")
        except chat.ChatError as exc:
            return self._error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception:  # noqa: BLE001
            _log.exception("GET %s failed", path)
            return self._error(500, "服务器内部错误，请查看后台日志")

    # ---------- POST ----------
    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            if path in douyin.WEBHOOK_PATHS:
                # 独立放行：不要求登录 Cookie；强制验签在 douyin.handle_webhook 内完成
                if not _rate_allow(f"webhook:{self._client_ip()}", max(600, config.RATE_LIMIT_PER_MINUTE * 2)):
                    return self._error(429, "请求过于频繁，请稍后再试")
                return self._handle_douyin_webhook()

            if not self._origin_ok():
                return self._error(403, "Origin 校验失败")
            if path != "/api/auth/login" and not _rate_allow(f"post:{self._client_ip()}", config.RATE_LIMIT_PER_MINUTE):
                return self._error(429, "请求过于频繁，请稍后再试")
            if path == "/api/auth/login":
                if not _rate_allow(f"login:{self._client_ip()}", config.LOGIN_RATE_LIMIT_PER_MINUTE):
                    return self._error(429, "登录尝试过于频繁，请稍后再试")
                data = self._read_json()
                username = str(data.get("username", "") or "").strip()[:80]
                role = auth.login(username, data.get("password", ""))
                if role is None:
                    return self._error(401, "用户名或密码错误")
                self._audit_event(username, role, "auth.login", detail="登录成功")
                token, csrf = auth.create_session(role, username=username)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                body = json.dumps({"ok": True, "role": role, "csrf": csrf}, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._set_session_cookie(token, csrf)
                self.end_headers()
                self.wfile.write(body)
                return None
            if path == "/api/auth/logout":
                if not self._csrf_ok():
                    return self._error(403, "CSRF 校验失败")
                sess = self._session()
                if sess:
                    auth.revoke_session(sess.get("jti"))
                    self._audit(sess, "auth.logout", detail="会话吊销")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                body = b'{"ok": true}'
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._clear_session_cookie()
                self.end_headers()
                self.wfile.write(body)
                return None
            if not self._csrf_ok():
                return self._error(403, "CSRF 校验失败")
            data = self._read_json()

            # ----- 公开客户对话 API -----
            if path == "/api/conversations":
                return self._json(200, chat.public_response(chat.create_conversation(data.get("channel"))))
            m = re.fullmatch(r"/api/conversations/([A-Za-z0-9_]+)/(messages|leads|csat|end)", path)
            if m:
                cid, action = m.group(1), m.group(2)
                if action == "messages":
                    return self._json(200, chat.public_response(chat.handle_message(cid, data.get("content", ""))))
                if action == "leads":
                    return self._json(200, chat.public_response(chat.submit_lead(cid, data)))
                if action == "csat":
                    return self._json(200, chat.public_response(chat.submit_csat(cid, data.get("score"))))
                return self._json(200, chat.public_response(chat.end_conversation(cid)))

            # ----- 坐席/管理端 API -----
            m = re.fullmatch(r"/api/agent/conversations/([A-Za-z0-9_]+)/(takeover|reply|release|close|learn)", path)
            if m:
                cid, action = m.group(1), m.group(2)
                if action == "learn":
                    if self._require(("admin",)) is None:
                        return None
                    return self._json(200, chat.learn_knowledge(data.get("question", ""), data.get("answer", ""), cid))
                if self._require(("admin", "agent")) is None:
                    return None
                if action == "takeover":
                    return self._json(200, chat.takeover(cid))
                if action == "reply":
                    return self._json(200, chat.agent_reply(cid, data.get("content", "")))
                if action == "release":
                    return self._json(200, chat.release(cid))
                return self._json(200, chat.agent_close(cid))

            if path == "/api/agent/suggest":
                if self._require(("admin", "agent")) is None:
                    return None
                return self._json(200, chat.suggest_reply(data.get("message", ""), data.get("channel") or "微信私信"))
            if path == "/api/settings":
                if self._require(("admin",)) is None:
                    return None
                if "ai_enabled" not in data:
                    raise ValueError("缺少 ai_enabled 参数")
                value = data.get("ai_enabled")
                if isinstance(value, str):
                    value = value.strip().lower() in ("1", "true", "yes", "on")
                return self._json(200, chat.set_ai_enabled(bool(value)))
            if path == "/api/notifications/test":
                if self._require(("admin",)) is None:
                    return None
                return self._json(200, chat.send_test_notification())
            if path == "/api/knowledge/reload":
                if self._require(("admin",)) is None:
                    return None
                return self._json(200, chat.reload_kb())
            if path == "/api/douyin/simulate":
                if self._require(("admin", "agent")) is None:
                    return None
                return self._json(200, douyin.simulate_inbound(
                    data.get("user_id", ""), data.get("text", ""),
                    conversation_id=data.get("conversation_id") or None,
                    nickname=data.get("nickname") or "",
                    message_id=data.get("message_id") or None,
                ))
            return self._error(404, "接口不存在")
        except chat.ChatError as exc:
            return self._error(exc.status, exc.message)
        except douyin.DouyinError as exc:
            return self._error(exc.status, exc.message)
        except ValueError as exc:
            return self._error(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception:  # noqa: BLE001
            _log.exception("POST %s failed", path)
            try:
                return self._error(500, "服务器内部错误，请查看后台日志")
            except (BrokenPipeError, ConnectionResetError):
                return None

    # ---------- DELETE（PIPL 删除） ----------
    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            if not self._origin_ok():
                return self._error(403, "Origin 校验失败")
            if not _rate_allow(f"delete:{self._client_ip()}", config.RATE_LIMIT_PER_MINUTE):
                return self._error(429, "请求过于频繁，请稍后再试")
            if not self._csrf_ok():
                return self._error(403, "CSRF 校验失败")
            sess = self._require(("admin",))
            if sess is None:
                return None
            m = re.fullmatch(r"/api/conversations/([A-Za-z0-9_]+)", path)
            if not m:
                return self._error(404, "接口不存在")
            if not self._reauth_admin(sess):
                return self._error(403, "删除需要管理员密码二次确认（X-Reauth-Password）")
            result = store.delete_conversation(m.group(1))
            if not result:
                return self._error(404, "会话不存在")
            self._audit(sess, "conversation.delete", target=m.group(1), detail=json.dumps(result, ensure_ascii=False))
            return self._json(200, {"ok": True, "deleted": result})
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception:  # noqa: BLE001
            _log.exception("DELETE %s failed", path)
            return self._error(500, "服务器内部错误，请查看后台日志")

    def _handle_douyin_webhook(self) -> None:
        """抖音 Webhook：需要原始请求体做 SHA1 验签，不能先按普通 JSON 读取。"""
        try:
            length = _parse_content_length(self.headers.get("Content-Length"), _WEBHOOK_MAX)
        except ValueError as exc:
            return self._error(400, str(exc))
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            status, body = douyin.handle_webhook(raw, self.headers, async_process=True)
            return self._json(status, body)
        except Exception:  # noqa: BLE001
            _log.exception("douyin webhook handling failed")
            return self._error(500, "Webhook 处理失败")


class _LimitedThreadingHTTPServer(ThreadingHTTPServer):
    """对每请求一线程的 ThreadingHTTPServer 加上并发上限：超限直接拒绝连接。"""
    daemon_threads = True

    def __init__(self, server_address, request_handler_class, max_workers: int):
        super().__init__(server_address, request_handler_class)
        self._worker_slots = threading.BoundedSemaphore(max(1, int(max_workers)))

    def process_request(self, request, client_address):
        if not self._worker_slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                request.shutdown(socket.SHUT_RDWR)
            except Exception:  # noqa: BLE001
                pass
            try:
                request.close()
            except Exception:  # noqa: BLE001
                pass
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._worker_slots.release()


def make_server(host: str, port: int) -> _LimitedThreadingHTTPServer:
    return _LimitedThreadingHTTPServer((host, port), Handler, config.API_MAX_WORKERS)
