"""通用小工具：时间、ID、JSON。"""
from __future__ import annotations

import json
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config

TZ = ZoneInfo("Asia/Shanghai")
TIME_FMT = "%Y-%m-%d %H:%M:%S"


def now_dt() -> datetime:
    return datetime.now(TZ)


def now_str() -> str:
    return now_dt().strftime(TIME_FMT)


def today_str() -> str:
    return now_dt().strftime("%Y-%m-%d")


def new_conversation_id() -> str:
    return "c_" + secrets.token_hex(4)


def is_after_hours(dt: datetime | None = None) -> bool:
    """非人工服务时间：22:00–次日 10:00（Asia/Shanghai）。"""
    if getattr(config, "FORCE_OPEN_HOURS", False):
        return False
    dt = dt or now_dt()
    return dt.hour < config.OPEN_HOUR or dt.hour >= config.CLOSE_HOUR


def json_dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def truncate(text: str, limit: int = 120) -> str:
    text = (text or "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"
