"""SQLite 初始化与连接。仅使用 Python 标准库。"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from . import config

_INIT_LOCK = threading.Lock()
_ready_path: str | None = None

# 写操作串行化锁（读操作使用 WAL 可并发）
WRITE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  channel TEXT NOT NULL DEFAULT '网页演示',
  status TEXT NOT NULL DEFAULT 'bot',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  handoff_reason TEXT NOT NULL DEFAULT '',
  handed_off INTEGER NOT NULL DEFAULT 0,
  intent TEXT NOT NULL DEFAULT '',
  lead_form_shown INTEGER NOT NULL DEFAULT 0,
  unresolved_count INTEGER NOT NULL DEFAULT 0,
  csat INTEGER,
  csat_at TEXT,
  is_demo INTEGER NOT NULL DEFAULT 0,
  version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  sources TEXT NOT NULL DEFAULT '[]',
  meta TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  contact_type TEXT NOT NULL,
  contact TEXT NOT NULL,
  project TEXT NOT NULL DEFAULT '',
  contact_time TEXT NOT NULL DEFAULT '',
  channel TEXT NOT NULL DEFAULT '',
  consent INTEGER NOT NULL DEFAULT 1,
  note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '待跟进',
  notified INTEGER NOT NULL DEFAULT 0,
  notify_channels TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leads_conv ON leads(conversation_id, id);

CREATE TABLE IF NOT EXISTS handoffs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  trigger TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  notified INTEGER NOT NULL DEFAULT 0,
  notify_channels TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_handoffs_conv ON handoffs(conversation_id, id);

CREATE TABLE IF NOT EXISTS unresolved (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  question TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- ---------- 服务端会话（可吊销）与审计 ----------
CREATE TABLE IF NOT EXISTS sessions (
  jti TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  username TEXT NOT NULL,
  csrf TEXT NOT NULL,
  credential_fingerprint TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(id);

-- ---------- 外部渠道（抖音私信等） ----------
CREATE TABLE IF NOT EXISTS channel_sessions (
  channel TEXT NOT NULL,
  external_user_id TEXT NOT NULL,
  external_conversation_id TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL,
  external_user_name TEXT NOT NULL DEFAULT '',
  last_inbound_message_id TEXT NOT NULL DEFAULT '',
  last_event_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (channel, external_user_id)
);
CREATE INDEX IF NOT EXISTS idx_channel_sessions_conv ON channel_sessions(conversation_id);

CREATE TABLE IF NOT EXISTS channel_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel TEXT NOT NULL,
  event_key TEXT NOT NULL UNIQUE,
  event_type TEXT NOT NULL DEFAULT '',
  external_user_id TEXT NOT NULL DEFAULT '',
  external_message_id TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'received',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  processed_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS channel_outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  to_user_id TEXT NOT NULL,
  conversation_ref TEXT NOT NULL DEFAULT '',
  reply_msg_id TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  error TEXT NOT NULL DEFAULT '',
  external_message_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  sent_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_channel_outbox_conv ON channel_outbox(conversation_id, id);
"""


def connect() -> sqlite3.Connection:
    db_path = Path(config.DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def ensure_db() -> None:
    """确保当前 DB_PATH 已初始化（测试可切换临时 DB 路径）。"""
    global _ready_path
    path_str = str(config.DB_PATH)
    with _INIT_LOCK:
        if _ready_path == path_str:
            return
        conn = connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            # 轻量迁移：兼容 v1.1 已存在的 data/app.db。
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)").fetchall()}
            if "is_demo" not in cols:
                conn.execute("ALTER TABLE conversations ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0")
            if "version" not in cols:
                conn.execute("ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0")
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES('ai_enabled', '1')")
            conn.commit()
        finally:
            conn.close()
        _ready_path = path_str
