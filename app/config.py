"""全局配置：读取 .env、路径、品牌与营业时间常量。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    """极简 .env 读取器（不依赖第三方库）；不覆盖已存在的环境变量。"""
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


# ---------- 路径 ----------
ROOT = ROOT_DIR
KNOWLEDGE_DIR = ROOT_DIR / "knowledge"
STATIC_DIR = ROOT_DIR / "static"
DATA_DIR = ROOT_DIR / "data"
DB_PATH = DATA_DIR / "app.db"
LEARNED_PATH = KNOWLEDGE_DIR / "learned_pending.md"
NOTIFY_LOG = DATA_DIR / "notify.log"
SERVER_LOG = DATA_DIR / "server.log"

# ---------- 服务 ----------
HOST = _env("HOST", "127.0.0.1") or "127.0.0.1"
try:
    PORT = int(_env("PORT", "8000"))
except ValueError:
    PORT = 8000

# ---------- DeepSeek ----------
DEEPSEEK_API_KEY = _env("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = (_env("DEEPSEEK_BASE_URL", "https://api.deepseek.com") or "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL = _env("DEEPSEEK_MODEL", "deepseek-chat") or "deepseek-chat"
DEMO_MODE = _env("DEMO_MODE", "0").lower() in ("1", "true", "yes", "on")

# ---------- 通知通道（全部可选） ----------
WECOM_WEBHOOK_URL = _env("WECOM_WEBHOOK_URL")
PUSHPLUS_TOKEN = _env("PUSHPLUS_TOKEN")
SERVERCHAN_SENDKEY = _env("SERVERCHAN_SENDKEY")

# ---------- 抖音开放平台私信（官方 Webhook + OpenAPI） ----------
# simulator：本地模拟器走完整通道适配与出站落库，不调用真实抖音接口
# live：使用真实 Webhook + 私信回复接口（需企业号授权、im.direct_message 权限、公网 HTTPS 回调）
DOUYIN_MODE = (_env("DOUYIN_MODE", "simulator") or "simulator").lower()
DOUYIN_CLIENT_KEY = _env("DOUYIN_CLIENT_KEY")
DOUYIN_CLIENT_SECRET = _env("DOUYIN_CLIENT_SECRET")
DOUYIN_ACCESS_TOKEN = _env("DOUYIN_ACCESS_TOKEN")
DOUYIN_OPEN_ID = _env("DOUYIN_OPEN_ID")              # 门店/经营者授权抖音号的 open_id
DOUYIN_API_BASE = (_env("DOUYIN_API_BASE", "https://open.douyin.com") or "https://open.douyin.com").rstrip("/")
DOUYIN_SEND_PATH = _env("DOUYIN_SEND_PATH", "/im/send/msg/") or "/im/send/msg/"
DOUYIN_SEND_CONTENT_MODE = (_env("DOUYIN_SEND_CONTENT_MODE", "object") or "object").lower()  # object：content 为对象；string：content 为 JSON 字符串
DOUYIN_REPLY_SCENE = _env("DOUYIN_REPLY_SCENE", "im_reply_msg") or "im_reply_msg"
_sim_default = "0" if DOUYIN_MODE == "live" else "1"
DOUYIN_SIMULATOR_ENABLED = _env("DOUYIN_SIMULATOR_ENABLED", _sim_default).lower() in ("1", "true", "yes", "on")
DOUYIN_CHANNEL = "抖音私信"

# 需求识别/推荐开关（默认开启；离线评测中用于对比“无需求推荐”的中间版本）
RECOMMENDATION_ENABLED = _env("RECOMMENDATION_ENABLED", "1").lower() in ("1", "true", "yes", "on")

# ---------- 品牌与规则 ----------
BRAND = {
    "name": "悦颜美肌·皮肤管理",
    "short": "悦颜美肌",
    "tagline": "社区里的皮肤管理小店，干净、温和、不硬推销",
    "hours": "每天 10:00–22:00",
    "human_hours": "每天 10:00–22:00",
    "address": "清溪县人民路 88 号 2 楼",
}
OPEN_HOUR = 10          # 营业/人工开始（含）
CLOSE_HOUR = 22         # 营业/人工结束（不含；22:00 起为非人工时段）
# 仅用于本地演示/自动化走查：设为 1 时强制按人工服务时段运行（不改变生产默认行为）
FORCE_OPEN_HOURS = _env("FORCE_OPEN_HOURS", "0").lower() in ("1", "true", "yes", "on")
CHANNELS = ["网页演示", "微信私信", "抖音私信", "美团咨询"]
PRIVACY_VERSION = "2026-12-28"
