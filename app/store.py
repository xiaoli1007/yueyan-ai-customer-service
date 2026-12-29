"""数据存取层：会话、消息、线索、转人工、未解决问题、设置、看板统计。"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import timedelta

from . import config, db
from .utils import new_conversation_id, now_dt, now_str

_CONV_FIELDS = {
    "channel", "status", "updated_at", "handoff_reason", "handed_off",
    "intent", "lead_form_shown", "unresolved_count", "csat", "csat_at",
}


def _conn() -> sqlite3.Connection:
    db.ensure_db()
    return db.connect()


def _conv_dict(row) -> dict:
    return dict(row) if row is not None else None


def _msg_dict(row) -> dict:
    d = dict(row)
    try:
        d["sources"] = json.loads(d.get("sources") or "[]")
    except (TypeError, ValueError):
        d["sources"] = []
    try:
        d["meta"] = json.loads(d.get("meta") or "{}")
    except (TypeError, ValueError):
        d["meta"] = {}
    return d


# ---------------- 设置 ----------------
def get_setting(key: str, default: str = "") -> str:
    conn = _conn()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
            conn.commit()
        finally:
            conn.close()


def get_ai_enabled() -> bool:
    return get_setting("ai_enabled", "1") == "1"


def set_ai_enabled(enabled: bool) -> None:
    set_setting("ai_enabled", "1" if enabled else "0")


# ---------------- 会话 ----------------
def create_conversation(channel: str, status: str = "bot") -> str:
    cid = new_conversation_id()
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO conversations(id, channel, status, created_at, updated_at) VALUES(?,?,?,?,?)",
                (cid, channel, status, now, now),
            )
            conn.commit()
        finally:
            conn.close()
    return cid


def get_conversation(cid: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        return _conv_dict(row)
    finally:
        conn.close()


def update_conversation(cid: str, **fields) -> None:
    clean = {k: v for k, v in fields.items() if k in _CONV_FIELDS}
    if not clean:
        return
    clean.setdefault("updated_at", now_str())
    cols = ", ".join(f"{k}=?" for k in clean)
    vals = list(clean.values()) + [cid]
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(f"UPDATE conversations SET {cols} WHERE id=?", vals)
            conn.commit()
        finally:
            conn.close()


def get_messages(cid: str) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY id ASC", (cid,)).fetchall()
        return [_msg_dict(r) for r in rows]
    finally:
        conn.close()


def add_message(cid: str, role: str, content: str, sources: list | None = None, meta: dict | None = None) -> dict:
    now = now_str()
    src = json.dumps(sources or [], ensure_ascii=False)
    meta_s = json.dumps(meta or {}, ensure_ascii=False)
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            cur = conn.execute(
                "INSERT INTO messages(conversation_id, role, content, sources, meta, created_at) VALUES(?,?,?,?,?,?)",
                (cid, role, content, src, meta_s, now),
            )
            msg_id = cur.lastrowid
            conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, cid))
            conn.commit()
        finally:
            conn.close()
    return {
        "id": msg_id, "conversation_id": cid, "role": role, "content": content,
        "sources": sources or [], "meta": meta or {}, "created_at": now,
    }


def get_state_raw(cid: str) -> dict | None:
    conv = get_conversation(cid)
    if not conv:
        return None
    messages = get_messages(cid)
    leads = get_leads_for_conversation(cid)
    return {
        "conversation": conv,
        "messages": messages,
        "leads": leads,
        "lead": leads[-1] if leads else None,
    }


def list_conversations(limit: int = 100) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            """
            SELECT c.*,
              (SELECT content FROM messages m WHERE m.conversation_id = c.id ORDER BY m.id DESC LIMIT 1) AS last_message,
              (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
              (SELECT COUNT(*) FROM leads l WHERE l.conversation_id = c.id) AS lead_count,
              (SELECT name FROM leads l WHERE l.conversation_id = c.id ORDER BY l.id DESC LIMIT 1) AS lead_name,
              (SELECT project FROM leads l WHERE l.conversation_id = c.id ORDER BY l.id DESC LIMIT 1) AS lead_project
            FROM conversations c
            ORDER BY CASE c.status WHEN 'human' THEN 0 WHEN 'bot' THEN 1 ELSE 2 END, c.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------- 留资 ----------------
def get_lead(lead_id: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_leads_for_conversation(cid: str) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM leads WHERE conversation_id=? ORDER BY id ASC", (cid,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_lead(data: dict) -> int:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO leads(conversation_id, name, contact_type, contact, project, contact_time, channel, consent, note, status, created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    data["conversation_id"], data.get("name", ""), data["contact_type"], data["contact"],
                    data.get("project", ""), data.get("contact_time", ""), data.get("channel", ""),
                    1 if data.get("consent", True) else 0, data.get("note", ""), data.get("status", "待跟进"), now,
                ),
            )
            lead_id = cur.lastrowid
            conn.commit()
        finally:
            conn.close()
    return lead_id


def update_lead_notify(lead_id: int, notified: int, channels: str) -> None:
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute("UPDATE leads SET notified=?, notify_channels=? WHERE id=?", (notified, channels, lead_id))
            conn.commit()
        finally:
            conn.close()


def list_leads(limit: int = 200) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------- 转人工 ----------------
def create_handoff(cid: str, trigger: str, detail: str = "", status: str = "pending") -> int:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            cur = conn.execute(
                "INSERT INTO handoffs(conversation_id, trigger, detail, status, created_at) VALUES(?,?,?,?,?)",
                (cid, trigger, detail, status, now),
            )
            hid = cur.lastrowid
            conn.commit()
        finally:
            conn.close()
    return hid


def update_handoff_notify(hid: int, notified: int, channels: str) -> None:
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute("UPDATE handoffs SET notified=?, notify_channels=? WHERE id=?", (notified, channels, hid))
            conn.commit()
        finally:
            conn.close()


def set_open_handoffs_status(cid: str, status: str) -> None:
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                "UPDATE handoffs SET status=? WHERE conversation_id=? AND status IN ('pending','accepted')",
                (status, cid),
            )
            conn.commit()
        finally:
            conn.close()


def get_latest_handoff(cid: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM handoffs WHERE conversation_id=? ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ---------------- 未解决问题 ----------------
def add_unresolved(cid: str, question: str, reason: str = "") -> None:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO unresolved(conversation_id, question, reason, created_at) VALUES(?,?,?,?)",
                (cid, (question or "").strip()[:160], reason, now),
            )
            conn.commit()
        finally:
            conn.close()


# ---------------- 看板统计 ----------------
def compute_dashboard(range_key: str = "today") -> dict:
    now = now_dt()
    if range_key == "7d":
        boundary = (now - timedelta(days=6)).strftime("%Y-%m-%d") + " 00:00:00"
    elif range_key == "all":
        boundary = None
    else:
        range_key = "today"
        boundary = now.strftime("%Y-%m-%d") + " 00:00:00"

    conn = _conn()
    try:
        all_convs = [dict(r) for r in conn.execute("SELECT * FROM conversations ORDER BY created_at DESC").fetchall()]
        all_leads = [dict(r) for r in conn.execute("SELECT * FROM leads ORDER BY id DESC").fetchall()]
        all_handoffs = [dict(r) for r in conn.execute("SELECT * FROM handoffs ORDER BY id DESC").fetchall()]
        all_unresolved = [dict(r) for r in conn.execute("SELECT * FROM unresolved ORDER BY id DESC").fetchall()]
        user_counts = {
            r["conversation_id"]: r["c"]
            for r in conn.execute("SELECT conversation_id, COUNT(*) c FROM messages WHERE role='user' GROUP BY conversation_id").fetchall()
        }
        msg_counts = {
            r["conversation_id"]: r["c"]
            for r in conn.execute("SELECT conversation_id, COUNT(*) c FROM messages GROUP BY conversation_id").fetchall()
        }
    finally:
        conn.close()

    convs = [c for c in all_convs if boundary is None or c["created_at"] >= boundary]
    ids = {c["id"] for c in convs}
    leads = [l for l in all_leads if l["conversation_id"] in ids]
    handoffs = [h for h in all_handoffs if h["conversation_id"] in ids]
    unresolved = [u for u in all_unresolved if u["conversation_id"] in ids]

    n = len(convs)
    leads_total = len(leads)
    leads_valid = sum(1 for l in leads if (l.get("contact") or "").strip() and (l.get("project") or "").strip())
    lead_convs = len({l["conversation_id"] for l in leads})
    lead_rate = round(lead_convs / n * 100, 1) if n else 0.0
    avg_turns = round(sum(user_counts.get(c["id"], 0) for c in convs) / n, 1) if n else 0.0
    csats = [c["csat"] for c in convs if c.get("csat") is not None]
    csat_avg = round(sum(csats) / len(csats), 2) if csats else None
    csat_count = len(csats)
    handoff_count = sum(1 for c in convs if c.get("handed_off"))
    handoff_rate = round(handoff_count / n * 100, 1) if n else 0.0
    messages_total = sum(msg_counts.get(c["id"], 0) for c in convs)

    top_unresolved = [
        {"question": q, "count": c}
        for q, c in Counter(u["question"] for u in unresolved if u.get("question")).most_common(6)
    ]
    top_projects = [
        {"project": p, "count": c}
        for p, c in Counter(c.get("intent") for c in convs if c.get("intent")).most_common(6)
    ]
    handoff_reasons = [
        {"trigger": t, "count": c}
        for t, c in Counter(h["trigger"] for h in handoffs if h.get("trigger")).most_common(6)
    ]

    # 近 7 日趋势（固定展示最近 7 天，不受 range 影响）
    trend = []
    for i in range(6, -1, -1):
        d = (now - timedelta(days=i)).date()
        ds = d.strftime("%Y-%m-%d")
        trend.append({
            "date": ds,
            "label": d.strftime("%m-%d"),
            "conversations": sum(1 for c in all_convs if c["created_at"][:10] == ds),
            "leads": sum(1 for l in all_leads if l["created_at"][:10] == ds),
        })

    return {
        "range": range_key,
        "generated_at": now_str(),
        "conversations": n,
        "messages_total": messages_total,
        "leads_total": leads_total,
        "leads_valid": leads_valid,
        "lead_conversations": lead_convs,
        "lead_rate": lead_rate,
        "avg_turns": avg_turns,
        "csat_avg": csat_avg,
        "csat_count": csat_count,
        "handoff_count": handoff_count,
        "handoff_rate": handoff_rate,
        "top_unresolved": top_unresolved,
        "top_projects": top_projects,
        "handoff_reasons": handoff_reasons,
        "trend": trend,
    }


# =====================================================================
# 外部渠道（抖音私信等）：会话映射 / 入站事件去重 / 出站发件箱
# =====================================================================
def get_channel_session(channel: str, external_user_id: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM channel_sessions WHERE channel=? AND external_user_id=?",
            (channel, external_user_id),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_channel_session_by_conversation(cid: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM channel_sessions WHERE conversation_id=? ORDER BY updated_at DESC LIMIT 1",
            (cid,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def upsert_channel_session(
    channel: str, external_user_id: str, external_conversation_id: str, conversation_id: str,
    external_user_name: str = "", last_inbound_message_id: str = "", event_time: str = "",
) -> None:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                """
                INSERT INTO channel_sessions(
                  channel, external_user_id, external_conversation_id, conversation_id,
                  external_user_name, last_inbound_message_id, last_event_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(channel, external_user_id) DO UPDATE SET
                  external_conversation_id=excluded.external_conversation_id,
                  conversation_id=excluded.conversation_id,
                  external_user_name=CASE WHEN excluded.external_user_name <> '' THEN excluded.external_user_name ELSE channel_sessions.external_user_name END,
                  last_inbound_message_id=excluded.last_inbound_message_id,
                  last_event_at=excluded.last_event_at,
                  updated_at=excluded.updated_at
                """,
                (
                    channel, external_user_id, external_conversation_id or "", conversation_id,
                    external_user_name or "", last_inbound_message_id or "", event_time or now, now, now,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def record_channel_event(
    channel: str, event_key: str, event_type: str, external_user_id: str,
    external_message_id: str, conversation_id: str, payload: str,
) -> tuple[int, bool]:
    """写入入站事件；event_key 唯一，返回 (event_id, is_new)。重复事件返回已有 id 与 False。"""
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO channel_events(
                      channel, event_key, event_type, external_user_id, external_message_id,
                      conversation_id, payload, status, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?)
                    """,
                    (channel, event_key, event_type, external_user_id, external_message_id,
                     conversation_id, payload[:200000], "received", now),
                )
                eid = cur.lastrowid
                conn.commit()
                return eid, True
            except sqlite3.IntegrityError:
                row = conn.execute("SELECT id FROM channel_events WHERE event_key=?", (event_key,)).fetchone()
                return (row["id"] if row else 0), False
        finally:
            conn.close()


def update_channel_event(event_id: int, status: str, note: str = "", conversation_id: str | None = None) -> None:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            if conversation_id is not None:
                conn.execute(
                    "UPDATE channel_events SET status=?, note=?, conversation_id=?, processed_at=? WHERE id=?",
                    (status, note[:500], conversation_id, now, event_id),
                )
            else:
                conn.execute(
                    "UPDATE channel_events SET status=?, note=?, processed_at=? WHERE id=?",
                    (status, note[:500], now, event_id),
                )
            conn.commit()
        finally:
            conn.close()


def create_outbox_entry(
    channel: str, conversation_id: str, to_user_id: str, conversation_ref: str,
    reply_msg_id: str, text: str,
) -> int:
    now = now_str()
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO channel_outbox(
                  channel, conversation_id, to_user_id, conversation_ref, reply_msg_id,
                  text, status, created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (channel, conversation_id, to_user_id, conversation_ref or "", reply_msg_id or "",
                 text, "pending", now),
            )
            oid = cur.lastrowid
            conn.commit()
            return oid
        finally:
            conn.close()


def update_outbox_entry(
    oid: int, status: str, error: str = "", external_message_id: str = "", sent_at: str | None = None,
) -> None:
    with db.WRITE_LOCK:
        conn = _conn()
        try:
            conn.execute(
                "UPDATE channel_outbox SET status=?, error=?, external_message_id=?, sent_at=? WHERE id=?",
                (status, error[:500], external_message_id or "", sent_at if sent_at is not None else now_str(), oid),
            )
            conn.commit()
        finally:
            conn.close()


def get_outbox_entry(oid: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM channel_outbox WHERE id=?", (oid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_outbox(limit: int = 20) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM channel_outbox ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_outbox_for_conversation(cid: str, limit: int = 10) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM channel_outbox WHERE conversation_id=? ORDER BY id DESC LIMIT ?", (cid, limit)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_channel_events(limit: int = 20) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, channel, event_key, event_type, external_user_id, external_message_id, conversation_id, status, note, created_at, processed_at "
            "FROM channel_events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_lead_by_contact(cid: str, contact: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM leads WHERE conversation_id=? AND contact=? ORDER BY id DESC LIMIT 1", (cid, contact)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
