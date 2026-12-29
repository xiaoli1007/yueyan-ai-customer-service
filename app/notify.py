"""通知通道：企业微信群机器人首选，PushPlus / Server酱次选，始终写本地日志兜底。"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

from . import config, guardrails
from .utils import now_str


def configured_channels() -> list[str]:
    channels: list[str] = []
    if config.WECOM_WEBHOOK_URL:
        channels.append("wecom")
    if config.PUSHPLUS_TOKEN:
        channels.append("pushplus")
    if config.SERVERCHAN_SENDKEY:
        channels.append("serverchan")
    return channels


def _post_json(url: str, payload: dict, timeout: int = 8) -> str:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _send_wecom(title: str, text: str) -> str:
    body = _post_json(config.WECOM_WEBHOOK_URL, {"msgtype": "text", "text": {"content": f"{title}\n{text}"}})
    data = json.loads(body)
    if data.get("errcode") != 0:
        raise RuntimeError(f"wecom errcode={data.get('errcode')} {data.get('errmsg', '')}")
    return "ok"


def _send_pushplus(title: str, text: str) -> str:
    body = _post_json(
        "https://www.pushplus.plus/send",
        {"token": config.PUSHPLUS_TOKEN, "title": title, "content": text, "template": "txt"},
    )
    data = json.loads(body)
    if data.get("code") != 200:
        raise RuntimeError(f"pushplus code={data.get('code')} {data.get('msg', '')}")
    return "ok"


def _send_serverchan(title: str, text: str) -> str:
    url = f"https://sctapi.ftqq.com/{config.SERVERCHAN_SENDKEY}.send"
    data = urllib.parse.urlencode({"title": title, "desp": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=8) as resp:
        body = resp.read().decode("utf-8", "replace")
    payload = json.loads(body)
    if payload.get("code") != 0:
        raise RuntimeError(f"serverchan code={payload.get('code')} {payload.get('message', '')}")
    return "ok"


def _log(channel: str, ok: bool, detail: str, title: str, text: str) -> None:
    # 日志是长期留存副本，必须先脱敏；外部通道消息本身仍保留业务所需信息。
    safe_title = guardrails.mask_pii(title)
    safe_text = guardrails.mask_pii(text)
    safe_detail = guardrails.mask_pii(detail)
    config.NOTIFY_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(config.NOTIFY_LOG, "a", encoding="utf-8") as f:
        f.write(f"\n===== {now_str()} [{channel}] {'OK' if ok else 'FAIL'} =====\n{safe_title}\n{safe_text}\n")
        if safe_detail:
            f.write(f"detail: {safe_detail}\n")


def send_notification(title: str, text: str) -> dict:
    """尝试所有已配置的外部通道，并始终写 data/notify.log。返回 {ok, channels, external, detail}。"""
    try:
        _log("日志", True, "", title, text)
    except Exception:  # noqa: BLE001
        pass

    attempts = []
    if config.WECOM_WEBHOOK_URL:
        attempts.append(("企业微信群机器人", _send_wecom))
    if config.PUSHPLUS_TOKEN:
        attempts.append(("PushPlus", _send_pushplus))
    if config.SERVERCHAN_SENDKEY:
        attempts.append(("Server酱", _send_serverchan))

    if not attempts:
        return {
            "ok": False, "channels": ["日志"], "external": False,
            "detail": "未配置外部通知通道，仅写入 data/notify.log（未送达）",
        }

    sent: list[str] = []
    failed: list[str] = []
    retries = max(0, int(getattr(config, "NOTIFY_RETRY_MAX", 2)))
    backoff = max(0.0, float(getattr(config, "NOTIFY_RETRY_BACKOFF_SECONDS", 0.5)))
    for name, fn in attempts:
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                fn(title, text)
                sent.append(name)
                last_exc = None
                try:
                    _log(name, True, "", title, text)
                except Exception:  # noqa: BLE001
                    pass
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < retries and backoff > 0:
                    time.sleep(backoff * (attempt + 1))
        if last_exc is not None:
            failed.append(name)
            try:
                _log(name, False, f"{type(last_exc).__name__}: {last_exc}", title, text)
            except Exception:  # noqa: BLE001
                pass

    channels = ["日志"] + sent
    detail = ""
    if not sent:
        detail = "外部通道发送失败，已降级写入 data/notify.log（未送达）"
    elif failed:
        detail = "部分外部通道发送失败：" + "、".join(failed)
    return {
        "ok": bool(sent),
        "channels": channels,
        "external": bool(sent),
        "detail": detail,
        "failed": failed,
    }


def send_async(title: str, text: str, on_done=None) -> threading.Thread:
    """后台线程发送通知（不阻塞对话响应）；完成后可回调 on_done(result)。"""
    def runner() -> None:
        result = send_notification(title, text)
        if on_done:
            try:
                on_done(result)
            except Exception:  # noqa: BLE001
                pass

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    return t
