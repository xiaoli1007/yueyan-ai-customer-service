"""HTTP 接口层：标准库 ThreadingHTTPServer + 静态资源 + JSON API。"""
from __future__ import annotations

import json
import logging
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import chat, config, douyin, store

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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "YueyanAI/1.1"

    # ---------- 基础 ----------
    def log_message(self, fmt, *args):  # noqa: A003 - BaseHTTPRequestHandler 约定
        if self.command != "GET":
            _log.info("%s %s", self.command, urlsplit(self.path).path)

    def _send(self, status: int, body: bytes | str = b"", content_type: str = "application/json; charset=utf-8") -> None:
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
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False, default=str))

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 64 * 1024:
            raise ValueError("请求体过大")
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
        data = candidate.read_bytes()
        ctype = _MIME.get(candidate.suffix.lower()) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        self._send(200, data, ctype)

    # ---------- GET ----------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                return self._serve_file(config.STATIC_DIR / "index.html")
            if path in ("/agent", "/agent/"):
                return self._serve_file(config.STATIC_DIR / "agent.html")
            if path in ("/dashboard", "/dashboard/"):
                return self._serve_file(config.STATIC_DIR / "dashboard.html")
            if path in ("/douyin-sim", "/douyin-sim/", "/douyin"):
                return self._serve_file(config.STATIC_DIR / "douyin.html")
            if path == "/favicon.ico":
                return self._serve_file(config.STATIC_DIR / "assets" / "favicon.svg")
            if path.startswith("/assets/"):
                return self._serve_asset(path[len("/assets/"):])

            if path == "/api/meta":
                return self._json(200, chat.get_meta())
            if path == "/api/agent/conversations":
                return self._json(200, {"conversations": store.list_conversations(limit=100)})
            m = re.fullmatch(r"/api/conversations/([A-Za-z0-9_]+)", path)
            if m:
                return self._json(200, chat.get_state(m.group(1)))
            if path == "/api/dashboard":
                rng = (query.get("range") or ["today"])[0]
                return self._json(200, store.compute_dashboard(rng))
            if path == "/api/dashboard/leads":
                return self._json(200, {"leads": store.list_leads(limit=100)})
            if path == "/api/douyin/status":
                return self._json(200, douyin.get_status(include_recent=True))
            if path == "/api/douyin/simulate/session":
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
                return self._handle_douyin_webhook()
            data = self._read_json()

            if path == "/api/conversations":
                return self._json(200, chat.create_conversation(data.get("channel")))
            m = re.fullmatch(r"/api/conversations/([A-Za-z0-9_]+)/(messages|leads|csat|end)", path)
            if m:
                cid, action = m.group(1), m.group(2)
                if action == "messages":
                    return self._json(200, chat.handle_message(cid, data.get("content", "")))
                if action == "leads":
                    return self._json(200, chat.submit_lead(cid, data))
                if action == "csat":
                    return self._json(200, chat.submit_csat(cid, data.get("score")))
                return self._json(200, chat.end_conversation(cid))

            m = re.fullmatch(r"/api/agent/conversations/([A-Za-z0-9_]+)/(takeover|reply|release|close|learn)", path)
            if m:
                cid, action = m.group(1), m.group(2)
                if action == "takeover":
                    return self._json(200, chat.takeover(cid))
                if action == "reply":
                    return self._json(200, chat.agent_reply(cid, data.get("content", "")))
                if action == "release":
                    return self._json(200, chat.release(cid))
                if action == "close":
                    return self._json(200, chat.agent_close(cid))
                return self._json(200, chat.learn_knowledge(data.get("question", ""), data.get("answer", ""), cid))

            if path == "/api/agent/suggest":
                return self._json(200, chat.suggest_reply(data.get("message", ""), data.get("channel") or "微信私信"))
            if path == "/api/settings":
                if "ai_enabled" not in data:
                    raise ValueError("缺少 ai_enabled 参数")
                value = data.get("ai_enabled")
                if isinstance(value, str):
                    value = value.strip().lower() in ("1", "true", "yes", "on")
                return self._json(200, chat.set_ai_enabled(bool(value)))
            if path == "/api/notifications/test":
                return self._json(200, chat.send_test_notification())
            if path == "/api/douyin/simulate":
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

    def _handle_douyin_webhook(self) -> None:
        """抖音 Webhook：需要原始请求体做 SHA1 验签，不能先按普通 JSON 读取。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 256 * 1024:
            return self._error(413, "Webhook 请求体过大")
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            status, body = douyin.handle_webhook(raw, self.headers, async_process=True)
            return self._json(status, body)
        except Exception:  # noqa: BLE001
            _log.exception("douyin webhook handling failed")
            return self._error(500, "Webhook 处理失败")


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
