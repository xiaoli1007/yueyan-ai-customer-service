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


def _env_int(key: str, default: int) -> int:
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    return _env(key, "1" if default else "0").lower() in ("1", "true", "yes", "on")


def _env_float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)) or default)
    except ValueError:
        return default


# ---------- 路径 ----------
ROOT = ROOT_DIR
KNOWLEDGE_DIR = ROOT_DIR / "knowledge"
STATIC_DIR = ROOT_DIR / "static"
DATA_DIR = ROOT_DIR / "data"
DB_PATH = DATA_DIR / "app.db"
_learned_env = _env("LEARNED_PATH", str(DATA_DIR / "learned_pending.md"))
LEARNED_PATH = Path(_learned_env) if Path(_learned_env).is_absolute() else ROOT_DIR / _learned_env
NOTIFY_LOG = DATA_DIR / "notify.log"
SERVER_LOG = DATA_DIR / "server.log"

# ---------- 服务 ----------
HOST = _env("HOST", "127.0.0.1") or "127.0.0.1"
PORT = _env_int("PORT", 8000)

# ---------- 管理端鉴权 / API 防护 ----------
# 本地演示可设 0；上线/公网部署必须设 1 并配置密码与 AUTH_SECRET。
AUTH_ENABLED = _env_bool("AUTH_ENABLED", False)
AUTH_SECRET = _env("AUTH_SECRET")
ADMIN_USERNAME = _env("ADMIN_USERNAME", "admin") or "admin"
ADMIN_PASSWORD_HASH = _env("ADMIN_PASSWORD_HASH")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD")
AGENT_USERNAME = _env("AGENT_USERNAME", "agent") or "agent"
AGENT_PASSWORD_HASH = _env("AGENT_PASSWORD_HASH")
AGENT_PASSWORD = _env("AGENT_PASSWORD")
# 仅兼容旧环境/本地开发；默认关闭：明文密码不参与登录。
ALLOW_PLAINTEXT_PASSWORDS = _env_bool("ALLOW_PLAINTEXT_PASSWORDS", False)
SESSION_TTL_SECONDS = _env_int("SESSION_TTL_SECONDS", 8 * 3600)
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in _env("ALLOWED_ORIGINS").split(",") if o.strip()]
RATE_LIMIT_PER_MINUTE = _env_int("RATE_LIMIT_PER_MINUTE", 300)
LOGIN_RATE_LIMIT_PER_MINUTE = _env_int("LOGIN_RATE_LIMIT_PER_MINUTE", 12)
# 并发请求线程上限：超出时直接拒绝连接（避免 ThreadingHTTPServer 每请求一线程被耗尽）。
API_MAX_WORKERS = _env_int("API_MAX_WORKERS", 64)
# 会话 Cookie 的 Secure 属性不再信任客户端 X-Forwarded-Proto；默认安全，仅本地 http 演示可设 0。
COOKIE_SECURE = _env_bool("COOKIE_SECURE", True)

# ---------- DeepSeek ----------
DEEPSEEK_API_KEY = _env("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = (_env("DEEPSEEK_BASE_URL", "https://api.deepseek.com") or "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL = _env("DEEPSEEK_MODEL", "deepseek-chat") or "deepseek-chat"
DEMO_MODE = _env("DEMO_MODE", "0").lower() in ("1", "true", "yes", "on")
# 评测消融/降级开关：默认全部开启
HARD_TRIGGER_ENABLED = _env_bool("HARD_TRIGGER_ENABLED", True)
REPLY_VALIDATION_ENABLED = _env_bool("REPLY_VALIDATION_ENABLED", True)

# ---------- 通知通道（全部可选） ----------
WECOM_WEBHOOK_URL = _env("WECOM_WEBHOOK_URL")
PUSHPLUS_TOKEN = _env("PUSHPLUS_TOKEN")
SERVERCHAN_SENDKEY = _env("SERVERCHAN_SENDKEY")
NOTIFY_RETRY_MAX = _env_int("NOTIFY_RETRY_MAX", 2)
NOTIFY_RETRY_BACKOFF_SECONDS = _env_float("NOTIFY_RETRY_BACKOFF_SECONDS", 0.5)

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
DOUYIN_CHALLENGE_TTL_SECONDS = _env_int("DOUYIN_CHALLENGE_TTL_SECONDS", 600)
DOUYIN_RETRY_MAX = _env_int("DOUYIN_RETRY_MAX", 2)
DOUYIN_RETRY_BACKOFF_SECONDS = _env_float("DOUYIN_RETRY_BACKOFF_SECONDS", 0.5)
CHANNEL_EVENT_TTL_DAYS = _env_int("CHANNEL_EVENT_TTL_DAYS", 30)
# 通知正文默认不带完整手机号/微信号；仅在明确业务需要时设为 1。
NOTIFY_INCLUDE_PII = _env_bool("NOTIFY_INCLUDE_PII", False)

# ---------- LLM 上下文/成本/可靠性 ----------
HISTORY_TOKEN_BUDGET = _env_int("HISTORY_TOKEN_BUDGET", 1800)
CONTEXT_TOKEN_BUDGET = _env_int("CONTEXT_TOKEN_BUDGET", 6000)
LLM_MAX_TOKENS = _env_int("LLM_MAX_TOKENS", 750)
LLM_TIMEOUT_SECONDS = _env_int("LLM_TIMEOUT_SECONDS", 60)
LLM_MAX_RETRIES = _env_int("LLM_MAX_RETRIES", 2)
LLM_BREAKER_FAILURES = _env_int("LLM_BREAKER_FAILURES", 3)
LLM_BREAKER_COOLDOWN_SECONDS = _env_int("LLM_BREAKER_COOLDOWN_SECONDS", 60)
LLM_INPUT_COST_PER_1M = _env_float("LLM_INPUT_COST_PER_1M", 0.0)
LLM_OUTPUT_COST_PER_1M = _env_float("LLM_OUTPUT_COST_PER_1M", 0.0)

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
