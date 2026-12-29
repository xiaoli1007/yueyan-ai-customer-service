"""抖音开放平台 · 经营私信（官方 Webhook 入站 + /im/send/msg/ 场景一回复）适配层。

- 入站：POST /api/channels/douyin/webhook（别名 /webhook/douyin）
  * Webhook 配置校验：event=verify_webhook + content.challenge → 返回 {"challenge": "..."}
  * 日常验签：X-Douyin-Signature = sha1(DOUYIN_CLIENT_SECRET + rawBody) 十六进制
  * 事件：im_receive_msg（接收私信）、im_send_msg（发送私信，做方向过滤后兼容）；文本消息
  * 以 server_message_id 去重；conversation_short_id / server_message_id 存入 channel_sessions 供回复
- 出站：POST {DOUYIN_API_BASE}{DOUYIN_SEND_PATH}（默认 https://open.douyin.com/im/send/msg/）
  * Header access-token: DOUYIN_ACCESS_TOKEN；查询参数 open_id=DOUYIN_OPEN_ID
  * 场景一 im_reply_msg；to_user_id / conversation_id / msg_id 来自入站事件
  * 仅文本、≤1000 字、不发链接/二维码/微信号（_prepare_outbound_text 做清洗与兜底）
- 模式：DOUYIN_MODE=simulator（默认，本地模拟器走完整通道并记录 outbox，不调用真实抖音）
        DOUYIN_MODE=live（真实 Webhook + 真实发送；需企业号授权、im.direct_message 权限、公网 HTTPS 回调）
        DOUYIN_MODE=off（彻底停用）
- 注意：真实接口字段以抖音开放平台当前权限文档与沙箱为准；如 content 需字符串，可用
  DOUYIN_SEND_CONTENT_MODE=string 切换。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import config, store, utils

_log = logging.getLogger("yueyan.douyin")
CHANNEL = config.DOUYIN_CHANNEL
WEBHOOK_PATHS = ("/api/channels/douyin/webhook", "/webhook/douyin")
_CHALLENGE_LOCK = threading.Lock()
_CHALLENGE_SEEN: dict[str, float] = {}


class DouyinError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# =====================================================================
# 配置状态
# =====================================================================
def _mode() -> str:
    mode = (config.DOUYIN_MODE or "simulator").lower()
    return mode if mode in ("simulator", "live", "off") else "simulator"


def simulator_enabled() -> bool:
    return bool(config.DOUYIN_SIMULATOR_ENABLED) and _mode() != "off"


def _configured_flags() -> dict:
    return {
        "client_key": bool(config.DOUYIN_CLIENT_KEY),
        "client_secret": bool(config.DOUYIN_CLIENT_SECRET),
        "access_token": bool(config.DOUYIN_ACCESS_TOKEN),
        "open_id": bool(config.DOUYIN_OPEN_ID),
    }


def get_status(include_recent: bool = True) -> dict:
    flags = _configured_flags()
    missing = [k for k in ("client_key", "client_secret", "access_token", "open_id") if not flags[k]]
    mode = _mode()
    status = {
        "channel": CHANNEL,
        "mode": mode,
        "simulator_enabled": simulator_enabled(),
        "webhook_paths": list(WEBHOOK_PATHS),
        "signature_required": True,
        "configured": flags,
        "ready_for_live": len(missing) == 0,
        "missing_for_live": missing,
        "send_endpoint": config.DOUYIN_API_BASE + config.DOUYIN_SEND_PATH,
        "reply_scene": config.DOUYIN_REPLY_SCENE,
        "notes": (
            "真实抖音私信需要：认证企业号/经营者账号授权、开放平台应用开通 im.direct_message 权限、"
            "公网 HTTPS 回调地址（配置为 /api/channels/douyin/webhook）、OAuth 取得 access_token 与 open_id，"
            "再把 DOUYIN_MODE 改为 live。simulator 模式走同一套通道适配但不会调用真实抖音接口。"
            "无论 simulator/live，Webhook 都要求配置 DOUYIN_CLIENT_SECRET 并通过签名校验；"
            "模拟器页面请使用独立的 /api/douyin/simulate 入口。"
        ),
    }
    if include_recent:
        status["recent_outbox"] = [
            {k: row.get(k) for k in ("id", "conversation_id", "to_user_id", "text", "status", "error", "created_at", "sent_at")}
            for row in store.list_outbox(limit=8)
        ]
        status["recent_events"] = store.list_channel_events(limit=8)
    return status


# =====================================================================
# 验签 / 解析
# =====================================================================
def verify_signature(raw_body: bytes, headers) -> tuple[bool, str]:
    secret = config.DOUYIN_CLIENT_SECRET
    if not secret:
        # 即使是 simulator，Webhook 也是公网入口：必须验签；本地测试请用 /api/douyin/simulate。
        return False, "未配置 DOUYIN_CLIENT_SECRET，拒绝未验签回调"
    sig = ""
    if headers is not None:
        try:
            sig = headers.get("X-Douyin-Signature") or headers.get("x-douyin-signature") or ""
        except Exception:  # noqa: BLE001
            sig = ""
    if not sig:
        return False, "缺少 X-Douyin-Signature"
    expected = hashlib.sha1(secret.encode("utf-8") + raw_body).hexdigest()
    ok = hmac.compare_digest(expected, str(sig).strip().lower())
    return ok, "" if ok else "签名校验失败"


def _challenge_replay(challenge: str) -> bool:
    """challenge 成功响应防重放：同一 challenge 在 TTL 内只能成功一次。"""
    key = hashlib.sha256(challenge.encode("utf-8")).hexdigest()
    now = time.monotonic()
    ttl = max(1, int(getattr(config, "DOUYIN_CHALLENGE_TTL_SECONDS", 600) or 600))
    with _CHALLENGE_LOCK:
        for old_key, ts in list(_CHALLENGE_SEEN.items()):
            if now - ts >= ttl:
                _CHALLENGE_SEEN.pop(old_key, None)
        if key in _CHALLENGE_SEEN:
            return True
        _CHALLENGE_SEEN[key] = now
        return False


def _extract_text(node) -> str:
    if not isinstance(node, dict):
        return ""
    for key in ("text", "message_text"):
        v = node.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            t = _extract_text(v)
            if t:
                return t
    for key in ("content", "msg_content", "message_content"):
        v = node.get(key)
        if isinstance(v, str):
            s = v.strip()
            if not s:
                continue
            if s.startswith("{") or s.startswith("["):
                try:
                    parsed = json.loads(s)
                except Exception:  # noqa: BLE001
                    parsed = None
                if isinstance(parsed, (dict, list)):
                    t = _extract_text(parsed) if isinstance(parsed, dict) else ""
                    if not t and isinstance(parsed, list):
                        for item in parsed:
                            if isinstance(item, dict):
                                t = _extract_text(item)
                                if t:
                                    break
                    if t:
                        return t
                    continue
            return s
        if isinstance(v, dict):
            t = _extract_text(v)
            if t:
                return t
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    t = _extract_text(item)
                    if t:
                        return t
    return ""


def _extract_user_name(content: dict, from_user: str) -> str:
    for key in ("user_name", "nickname", "nick_name"):
        v = content.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()[:60]
    infos = content.get("user_infos") or content.get("user_info")
    if isinstance(infos, dict):
        if from_user and isinstance(infos.get(from_user), dict):
            infos = infos.get(from_user)
        if isinstance(infos, dict):
            for key in ("nickname", "nick_name", "user_name", "name"):
                v = infos.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()[:60]
    if isinstance(infos, list):
        for item in infos:
            if not isinstance(item, dict):
                continue
            uid = item.get("open_id") or item.get("user_id") or item.get("from_user_id")
            if (not from_user) or uid == from_user:
                for key in ("nickname", "nick_name", "user_name", "name"):
                    v = item.get(key)
                    if isinstance(v, str) and v.strip():
                        return v.strip()[:60]
    return ""


def parse_event(payload: dict) -> dict:
    """把抖音 webhook JSON 归一化为 challenge 或 message 结构（兼容字段差异）。"""
    if not isinstance(payload, dict):
        return {"kind": "unknown", "event": ""}
    event = str(payload.get("event") or payload.get("event_type") or "").strip()
    content = payload.get("content")
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:  # noqa: BLE001
            content = {}
    if not isinstance(content, dict):
        content = {}

    challenge = content.get("challenge")
    if challenge is None:
        challenge = payload.get("challenge")
    if event == "verify_webhook" or (challenge is not None and not event):
        return {"kind": "challenge", "event": "verify_webhook", "challenge": "" if challenge is None else str(challenge)}

    from_user = str(content.get("from_user_id") or payload.get("from_user_id") or content.get("from_user_open_id") or content.get("open_id") or "")
    to_user = str(content.get("to_user_id") or payload.get("to_user_id") or "")
    conv_short = str(
        content.get("conversation_short_id") or content.get("conversation_id")
        or payload.get("conversation_short_id") or payload.get("conversation_id") or ""
    )
    server_mid = str(
        content.get("server_message_id") or content.get("msg_id")
        or payload.get("server_message_id") or payload.get("msg_id") or ""
    )
    msg_type = content.get("message_type")
    if msg_type is None:
        msg_type = content.get("msg_type")
    if msg_type is None:
        msg_type = payload.get("message_type")
    user_name = _extract_user_name(content, from_user) or _extract_user_name(payload, from_user)
    return {
        "kind": "message",
        "event": event,
        "from_user_id": from_user,
        "to_user_id": to_user,
        "conversation_short_id": conv_short,
        "server_message_id": server_mid,
        "message_type": "" if msg_type is None else str(msg_type),
        "text": _extract_text(content),
        "create_time": str(content.get("create_time") or payload.get("create_time") or ""),
        "user_name": user_name,
        "raw": payload,
    }


def _event_key(ev: dict) -> str:
    if ev.get("server_message_id"):
        return "douyin:" + str(ev["server_message_id"])
    raw = "|".join(str(ev.get(k, "")) for k in ("event", "from_user_id", "to_user_id", "conversation_short_id", "create_time", "text"))
    return "douyin:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _ignore_reason(ev: dict) -> str | None:
    event = (ev.get("event") or "").strip()
    if event not in ("im_receive_msg", "im_send_msg"):
        return f"暂不处理事件类型：{event or '未知'}"
    from_user = ev.get("from_user_id") or ""
    if not from_user:
        return "缺少 from_user_id"
    operator = config.DOUYIN_OPEN_ID
    if operator and from_user == operator:
        return "忽略经营者账号自身发出/回声消息"
    if event == "im_send_msg":
        if not operator:
            return "未配置 DOUYIN_OPEN_ID，无法判断 im_send_msg 方向，已忽略（请订阅 im_receive_msg）"
        to_user = ev.get("to_user_id") or ""
        if to_user and to_user != operator:
            return "im_send_msg 不是发给当前经营者账号，已忽略"
    msg_type = (ev.get("message_type") or "").strip().lower()
    if msg_type and msg_type not in ("text", "txt", "1"):
        return f"暂仅支持文本私信（message_type={msg_type}）"
    if not (ev.get("text") or "").strip():
        return "非文本消息或文本为空（暂时只处理文本私信）"
    return None


# =====================================================================
# 入站处理
# =====================================================================
def _public_result(result: dict) -> dict:
    kind = result.get("kind")
    if kind == "processed":
        return {
            "ok": True, "kind": "processed",
            "conversation_id": result.get("conversation_id", ""),
            "reply": result.get("reply"),
            "lead": result.get("lead"),
            "actions": result.get("actions", []),
            "outbox": result.get("outbox", []),
            "state": result.get("state"),
        }
    if kind == "ignored":
        return {"ok": True, "kind": "ignored", "note": result.get("note", "")}
    if kind == "challenge":
        return {"ok": True, "kind": "challenge", "challenge": result.get("challenge", "")}
    return {"ok": False, "kind": kind or "failed", "error": result.get("error", "处理失败")}


def _process_recorded_event(event_id: int, payload: dict) -> dict:
    ev = parse_event(payload)
    try:
        if ev.get("kind") == "challenge":
            return {"kind": "challenge", "challenge": ev.get("challenge", "")}
        if ev.get("kind") != "message":
            store.update_channel_event(event_id, "ignored", "不是消息事件")
            return {"kind": "ignored", "note": "不是消息事件"}
        reason = _ignore_reason(ev)
        if reason:
            store.update_channel_event(event_id, "ignored", reason)
            return {"kind": "ignored", "note": reason}
        from . import chat  # 延迟导入避免循环
        res = chat.ingest_channel_message(
            CHANNEL, ev["from_user_id"], ev.get("conversation_short_id", ""), ev["text"],
            ev.get("server_message_id", ""), external_user_name=ev.get("user_name", ""),
        )
        cid = res.get("conversation_id", "")
        store.update_channel_event(event_id, "processed", "", cid)
        outbox = list(reversed(store.list_outbox_for_conversation(cid, limit=4))) if cid else []
        return {
            "kind": "processed",
            "conversation_id": cid,
            "reply": res.get("reply"),
            "lead": res.get("lead"),
            "actions": res.get("actions", []),
            "outbox": outbox,
            "state": res.get("state"),
        }
    except Exception as exc:  # noqa: BLE001
        _log.exception("process douyin event failed eid=%s", event_id)
        try:
            store.update_channel_event(event_id, "failed", f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass
        return {"kind": "failed", "error": f"{type(exc).__name__}: {exc}"}


def _process_with_retry(event_id: int, payload: dict) -> dict:
    """异步任务重试：失败后按配置退避重试，最终仍失败则保留 failed 事件供排查/补偿。"""
    retries = max(0, int(getattr(config, "DOUYIN_RETRY_MAX", 2) or 0))
    backoff = max(0.0, float(getattr(config, "DOUYIN_RETRY_BACKOFF_SECONDS", 0.5) or 0))
    result: dict = {"kind": "failed", "error": "未执行"}
    for attempt in range(retries + 1):
        result = _process_recorded_event(event_id, payload)
        if result.get("kind") != "failed":
            return result
        if attempt < retries and backoff > 0:
            time.sleep(backoff * (attempt + 1))
    return result


def handle_webhook(raw_body: bytes, headers, async_process: bool = True) -> tuple[int, dict]:
    """处理抖音 Webhook 原始请求。返回 (HTTP 状态码, JSON 可序列化 dict)。"""
    ok, err = verify_signature(raw_body, headers)
    if not ok:
        return 401, {"error": err}
    try:
        payload = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception:  # noqa: BLE001
        return 400, {"error": "请求体不是合法 JSON"}
    if not isinstance(payload, dict):
        return 400, {"error": "请求体应为 JSON 对象"}
    ev = parse_event(payload)
    if ev.get("kind") == "challenge":
        if not ev.get("challenge"):
            return 400, {"error": "缺少 challenge"}
        if _challenge_replay(ev["challenge"]):
            return 409, {"error": "challenge 已处理（防重放），请勿重复使用同一 challenge"}
        return 200, {"challenge": ev["challenge"]}

    raw_text = raw_body.decode("utf-8", "replace")
    event_key = _event_key(ev)
    if ev.get("kind") == "message":
        event_type = ev.get("event", "")
        from_user = ev.get("from_user_id", "")
        message_id = ev.get("server_message_id", "")
        conv_short = ev.get("conversation_short_id", "")
    else:
        event_type, from_user, message_id, conv_short = str(payload.get("event") or ""), "", "", ""
    event_id, is_new = store.record_channel_event(CHANNEL, event_key, event_type, from_user, message_id, conv_short, raw_text)
    if not is_new:
        return 200, {"ok": True, "duplicate": True}
    if async_process:
        threading.Thread(target=_process_with_retry, args=(event_id, payload), daemon=True).start()
        return 200, {"ok": True}
    result = _process_recorded_event(event_id, payload)
    pub = _public_result(result)
    pub["ok"] = True
    return 200, pub


def simulate_inbound(
    user_id: str, text: str, conversation_id: str | None = None, nickname: str = "",
    message_id: str | None = None, event: str = "im_receive_msg",
) -> dict:
    """本地模拟器：构造一条抖音私信入站事件，走与真实 Webhook 相同的解析/去重/编排/出箱流程（同步返回）。"""
    if not simulator_enabled():
        raise DouyinError(403, "抖音模拟器未启用（DOUYIN_MODE=live 或 DOUYIN_SIMULATOR_ENABLED=0）")
    user_id = (user_id or "").strip()[:80]
    text = (text or "").strip()
    if not user_id:
        raise DouyinError(400, "缺少模拟抖音用户 ID")
    if not text:
        raise DouyinError(400, "消息不能为空")
    if len(text) > 1000:
        raise DouyinError(400, "消息不能超过 1000 字")
    msg_id = (message_id or "").strip() or ("sim_" + uuid.uuid4().hex[:20])
    conv_id = (conversation_id or "").strip() or f"sim_conv_{user_id}"
    payload = {
        "event": event if event in ("im_receive_msg", "im_send_msg") else "im_receive_msg",
        "from_user_id": user_id,
        "to_user_id": config.DOUYIN_OPEN_ID or "store_account",
        "content": {
            "conversation_short_id": conv_id,
            "server_message_id": msg_id,
            "message_type": "text",
            "text": text,
            "create_time": int(time.time()),
            "user_name": (nickname or "").strip()[:60],
        },
    }
    ev = parse_event(payload)
    event_key = _event_key(ev)
    event_id, is_new = store.record_channel_event(
        CHANNEL, event_key, ev.get("event", ""), ev.get("from_user_id", ""), ev.get("server_message_id", ""),
        ev.get("conversation_short_id", ""), json.dumps(payload, ensure_ascii=False),
    )
    if not is_new:
        return {"ok": True, "duplicate": True}
    result = _process_recorded_event(event_id, payload)
    return _public_result(result)


# =====================================================================
# 出站：清洗、发件箱、发送
# =====================================================================
def _truncate_sentences(text: str, limit: int = 1000) -> str:
    """按句边界截断到 limit 字；没有可用句边界时才硬截断并加省略号。"""
    s = text or ""
    if len(s) <= limit:
        return s
    window = s[:limit]
    idx = max(window.rfind(ch) for ch in "。！？!?；;\n")
    if idx >= int(limit * 0.4):
        return window[: idx + 1].rstrip()
    return s[: max(0, limit - 1)].rstrip() + "…"


def prepare_outbound_text(text: str) -> str:
    """抖音私信出站清洗：去 markdown/内部标记/链接/私域导流口令，≤1000 字按句边界截断。"""
    s = (text or "").strip()
    s = re.sub(r"\[\[[^\]]{1,80}\]\]", "", s)
    s = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    # URL（含裸域名 www.）不发送
    s = re.sub(r"(?:https?://|www\.)\S+", "", s, flags=re.I)
    # markdown 加粗保留脱敏掩码里的星号
    s = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", s).replace("`", "")
    s = re.sub(r"(?m)^#{1,6}\s*", "", s)
    s = re.sub(r"(?m)^\s*[-*]\s+", "• ", s)

    # 私域/站外交易口令：先处理“手机号或微信号”二选一话术，再删除具体账号与引导语。
    s = s.replace("手机号或微信号（二选一即可）", "手机号")
    s = s.replace("手机号或微信号（二选一）", "手机号")
    s = s.replace("手机号/微信号", "手机号")
    s = s.replace("微信号或手机号", "手机号")
    s = s.replace("手机号或微信号", "手机号")
    s = re.sub(
        r"(?i)[，,、]?\s*(?:或|/)?\s*(?:微信号?|vx号?|v信|wx号?|weixin|wechat)\s*(?:号|是|为|[:：])?\s*[A-Za-z][-_A-Za-z0-9]{4,19}",
        "", s,
    )
    s = re.sub(
        r"(?i)(?:可以|欢迎|请)?\s*(?:加|添加|搜索?|关注)\s*(?:我|一下|下)?\s*(?:微信号?|vx号?|v信|wx号?|weixin|wechat)[^。！？!?\n]*",
        "联系门店同事", s,
    )
    s = re.sub(r"(?i)(?:可以|欢迎|请)?\s*加我(?:微信号?|vx号?|v信|wx)?[^。！？!?\n]*", "联系门店同事", s)
    # 二维码/扫码/扫一扫：整句删除，避免把顾客引到站外或图片。
    s = re.sub(r"[^。！？!?\n]*(?:二维码|扫码|扫一扫|扫一下)[^。！？!?\n]*[。！？!?]?", "", s)
    # 仍残留的私域词与 vx/V信 等口令统一去掉。
    s = re.sub(r"(?i)(?:微信号?|vx号?|v信|wx号?|weixin|wechat)", "", s)
    # 移除后可能留下空括号/孤立标点
    s = re.sub(r"[（(]\s*[）)]", "", s)
    s = re.sub(r"[，,]{2,}", "，", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip(" ，,、;；")
    return _truncate_sentences(s, 1000)


def build_send_payload(entry: dict) -> dict:
    """构造 /im/send/msg/ 场景一回复请求体。content 可为对象（默认）或 JSON 字符串（配置切换）。"""
    content_obj = {"text": entry.get("text", "")[:1000]}
    content = json.dumps(content_obj, ensure_ascii=False) if config.DOUYIN_SEND_CONTENT_MODE == "string" else content_obj
    return {
        "to_user_id": entry.get("to_user_id", ""),
        "conversation_id": entry.get("conversation_ref", ""),
        "msg_id": entry.get("reply_msg_id", ""),
        "scene": config.DOUYIN_REPLY_SCENE,
        "message_type": "text",
        "content": content,
    }


def dispatch_messages(cid: str, messages: list[dict]) -> list[int]:
    """为外部渠道会话的新消息创建 outbox 记录：simulator → 标 simulated；live → 后台线程调用抖音接口。"""
    session = store.get_channel_session_by_conversation(cid)
    if not session:
        return []
    oids: list[int] = []
    for m in messages or []:
        role = m.get("role")
        if role not in ("assistant", "human"):
            continue
        text = prepare_outbound_text(m.get("content", ""))
        if not text:
            continue
        oid = store.create_outbox_entry(
            CHANNEL, cid, session.get("external_user_id", ""), session.get("external_conversation_id", ""),
            session.get("last_inbound_message_id", ""), text,
        )
        oids.append(oid)
    if not oids:
        return []
    mode = _mode()
    if mode == "simulator":
        for oid in oids:
            store.update_outbox_entry(oid, "simulated", error="", external_message_id="sim_" + uuid.uuid4().hex[:12])
    elif mode == "off":
        for oid in oids:
            store.update_outbox_entry(oid, "failed", error="抖音通道已关闭（DOUYIN_MODE=off）")
    else:
        threading.Thread(target=_send_entries, args=(oids,), daemon=True).start()
    return oids


def _send_entries(oids: list[int]) -> None:
    for oid in oids:
        try:
            send_outbox_entry(oid)
        except Exception:  # noqa: BLE001
            _log.exception("send outbox entry failed oid=%s", oid)


def _mark_failed(oid: int, error: str) -> None:
    try:
        store.update_outbox_entry(oid, "failed", error=error[:450])
    except Exception:  # noqa: BLE001
        pass


def send_outbox_entry(oid: int) -> None:
    """真实发送一条 outbox 消息（仅在 live 模式由后台线程调用）。"""
    entry = store.get_outbox_entry(oid)
    if not entry or entry.get("status") != "pending":
        return
    missing = []
    if not config.DOUYIN_ACCESS_TOKEN:
        missing.append("DOUYIN_ACCESS_TOKEN")
    if not config.DOUYIN_OPEN_ID:
        missing.append("DOUYIN_OPEN_ID")
    if missing:
        _mark_failed(oid, "live 模式缺少配置：" + "、".join(missing))
        return
    if not entry.get("conversation_ref") or not entry.get("reply_msg_id"):
        _mark_failed(oid, "缺少会话上下文（conversation_id/msg_id），需用户先发一条私信")
        return
    url = config.DOUYIN_API_BASE.rstrip("/") + "/" + config.DOUYIN_SEND_PATH.lstrip("/")
    sep = "&" if "?" in url else "?"
    url = url + sep + urllib.parse.urlencode({"open_id": config.DOUYIN_OPEN_ID})
    payload = build_send_payload(entry)
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "access-token": config.DOUYIN_ACCESS_TOKEN},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", "replace")
        data = json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:240]
        except Exception:  # noqa: BLE001
            pass
        _mark_failed(oid, f"HTTP {exc.code}: {detail}")
        return
    except Exception as exc:  # noqa: BLE001
        _mark_failed(oid, f"{type(exc).__name__}: {exc}")
        return

    err_code = None
    desc = ""
    ext_id = ""
    if isinstance(data, dict):
        d = data.get("data") if isinstance(data.get("data"), dict) else {}
        extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
        for obj in (d, extra, data):
            if isinstance(obj, dict) and "error_code" in obj:
                err_code = obj.get("error_code")
                desc = str(obj.get("description") or obj.get("message") or obj.get("errmsg") or "")
                break
        ext_id = str(d.get("msg_id") or d.get("server_message_id") or d.get("message_id") or "")
    if err_code is not None:
        try:
            if int(err_code) != 0:
                _mark_failed(oid, f"抖音接口错误 error_code={err_code} {desc}")
                return
        except (TypeError, ValueError):
            pass
    store.update_outbox_entry(oid, "sent", error="", external_message_id=ext_id)


def get_session_state(user_id: str) -> dict | None:
    """模拟器页面：按抖音用户 ID 取当前会话 state（含 messages/lead/status），无会话返回 None。"""
    session = store.get_channel_session(CHANNEL, (user_id or "").strip())
    if not session:
        return None
    from . import chat
    try:
        return chat.get_state(session["conversation_id"])
    except Exception:  # noqa: BLE001
        return None
