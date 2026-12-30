"""v1.3 安全/可靠性回归：鉴权、CSRF、护栏、PII 全链路、通知语义、并发接管、抖音验签。"""
from __future__ import annotations

import hashlib
import http.client
import json
import shutil
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
import unittest
from unittest import mock
from pathlib import Path

from app import api, auth, chat, config, db, douyin, guardrails, knowledge, llm, notify, store, utils

CONFIG_KEYS = (
    "DATA_DIR", "DB_PATH", "NOTIFY_LOG", "LEARNED_PATH", "DEMO_MODE",
    "AUTH_ENABLED", "AUTH_SECRET", "ADMIN_USERNAME", "ADMIN_PASSWORD",
    "AGENT_USERNAME", "AGENT_PASSWORD", "SESSION_TTL_SECONDS",
    "ADMIN_PASSWORD_HASH", "AGENT_PASSWORD_HASH", "ALLOW_PLAINTEXT_PASSWORDS",
    "NOTIFY_INCLUDE_PII",
    "NOTIFY_RETRY_MAX", "NOTIFY_RETRY_BACKOFF_SECONDS",
    "WECOM_WEBHOOK_URL", "PUSHPLUS_TOKEN", "SERVERCHAN_SENDKEY",
    "DOUYIN_MODE", "DOUYIN_CLIENT_SECRET", "DOUYIN_SIMULATOR_ENABLED",
    "RATE_LIMIT_PER_MINUTE", "LOGIN_RATE_LIMIT_PER_MINUTE",
    "HARD_TRIGGER_ENABLED", "REPLY_VALIDATION_ENABLED", "RECOMMENDATION_ENABLED",
    "LLM_INPUT_COST_PER_1M", "LLM_OUTPUT_COST_PER_1M", "DEEPSEEK_API_KEY",
    "LLM_MAX_RETRIES", "LLM_BREAKER_FAILURES", "LLM_BREAKER_COOLDOWN_SECONDS", "LLM_TIMEOUT_SECONDS",
    "CHANNEL_EVENT_TTL_DAYS", "DOUYIN_CHALLENGE_TTL_SECONDS",
    "ALLOWED_ORIGINS", "API_MAX_WORKERS", "COOKIE_SECURE",
)


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._orig = {k: getattr(config, k) for k in CONFIG_KEYS}
        self.tmp = Path(tempfile.mkdtemp(prefix="yueyan_security_"))
        config.DATA_DIR = self.tmp
        config.DB_PATH = self.tmp / "app.db"
        config.NOTIFY_LOG = self.tmp / "notify.log"
        config.LEARNED_PATH = self.tmp / "learned_pending.md"
        config.DEMO_MODE = True
        config.AUTH_ENABLED = False
        config.AUTH_SECRET = "unit-test-secret-please-change-0123456789"
        config.ADMIN_PASSWORD_HASH = ""
        config.AGENT_PASSWORD_HASH = ""
        config.ALLOW_PLAINTEXT_PASSWORDS = False
        config.NOTIFY_INCLUDE_PII = False
        config.NOTIFY_RETRY_MAX = 1
        config.NOTIFY_RETRY_BACKOFF_SECONDS = 0
        config.WECOM_WEBHOOK_URL = ""
        config.PUSHPLUS_TOKEN = ""
        config.SERVERCHAN_SENDKEY = ""
        config.DOUYIN_MODE = "simulator"
        config.DOUYIN_CLIENT_SECRET = "testsecret"
        config.DOUYIN_SIMULATOR_ENABLED = True
        config.HARD_TRIGGER_ENABLED = True
        config.REPLY_VALIDATION_ENABLED = True
        config.RECOMMENDATION_ENABLED = True
        config.DEEPSEEK_API_KEY = ""
        config.RATE_LIMIT_PER_MINUTE = 10000
        config.LOGIN_RATE_LIMIT_PER_MINUTE = 10000
        self._orig_after = utils.is_after_hours
        utils.is_after_hours = lambda dt=None: False
        db.ensure_db()

    def tearDown(self):
        utils.is_after_hours = self._orig_after
        for k, v in self._orig.items():
            setattr(config, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestGuardrails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = knowledge.KnowledgeBase()

    def test_mask_pii_formats_and_wechat_aliases(self):
        text = "手机 138 0013-8000，微信：wxid_abc123，vx: abc_12345，V信：xyz_98765"
        masked = guardrails.mask_pii(text)
        self.assertIn("138****8000", masked)
        for raw in ("13800138000", "138 0013-8000", "wxid_abc123", "abc_12345", "xyz_98765"):
            self.assertNotIn(raw, masked)
        self.assertIn("***", masked)

    def test_negation_is_clause_scoped(self):
        self.assertTrue(guardrails.validate_reply("不承诺美白、祛斑或“白几个度”的效果，效果因人而异。", self.kb)[0])
        self.assertTrue(guardrails.validate_reply("不保证根治，但可以放心体验。", self.kb)[0])
        ok, reason = guardrails.validate_reply("不保证根治，但可以保证效果。", self.kb)
        self.assertFalse(ok)
        self.assertIn("promise", reason)
        self.assertTrue(guardrails.validate_reply("门店目前没有八折活动，也不能自行打折。", self.kb)[0])
        ok, reason = guardrails.validate_reply("虽然没有八折，但可以给您打八折。", self.kb)
        self.assertFalse(ok)
        self.assertIn("discount", reason)
        self.assertTrue(guardrails.validate_reply("我们不提供免费项目，所有价格以门店为准。", self.kb)[0])
        self.assertFalse(guardrails.validate_reply("免费送您一次小气泡。", self.kb)[0])

    def test_price_whitelist_comes_only_from_structured_fields(self):
        expected = set()
        for p in self.kb.projects:
            for field in ("price", "original_price"):
                if p.get(field) is not None:
                    expected.add(guardrails._norm_num(p[field]))
        self.assertEqual(self.kb.allowed_prices, expected)
        self.assertNotIn("888", self.kb.allowed_prices)

    def test_mask_contact(self):
        self.assertEqual(guardrails.mask_contact("手机号", "13800138000"), "138****8000")
        self.assertEqual(guardrails.mask_contact("手机号", "138 0013 8000"), "138****8000")
        self.assertEqual(guardrails.mask_contact("微信号", "wxid_abc123"), "wx***23")
        self.assertEqual(guardrails.mask_contact("微信号", "a"), "***")

    def test_negation_adversarial_cases(self):
        # “不仅/不但”不是否定：不能因为含“不”就放行肯定式承诺或折扣。
        ok, reason = guardrails.validate_reply("我们不仅免费送您一次小气泡，还送补水。", self.kb)
        self.assertFalse(ok)
        self.assertIn("unknown_free", reason)
        ok, reason = guardrails.validate_reply("不但可以给您打八折，还能再送一次。", self.kb)
        self.assertFalse(ok)
        self.assertIn("unknown_discount", reason)
        ok, reason = guardrails.validate_reply("不仅保证根治，还保证不反弹。", self.kb)
        self.assertFalse(ok)
        self.assertIn("promise", reason)
        # 双重否定 = 肯定
        self.assertFalse(guardrails.is_negated("没有不保证的", 3))
        ok, reason = guardrails.validate_reply("我们没有不保证的效果。", self.kb)
        self.assertFalse(ok)
        self.assertIn("promise", reason)
        # 真正被否定时仍放行
        self.assertTrue(guardrails.is_negated("我们不保证", 4))
        self.assertTrue(guardrails.validate_reply("门店没有免费项目，也不能保证效果。", self.kb)[0])


class TestAuthSession(unittest.TestCase):
    def setUp(self):
        self._orig = {k: getattr(config, k) for k in CONFIG_KEYS}
        self.tmp = Path(tempfile.mkdtemp(prefix="yueyan_auth_session_"))
        config.DATA_DIR = self.tmp
        config.DB_PATH = self.tmp / "app.db"
        db.ensure_db()
        config.AUTH_ENABLED = True
        config.AUTH_SECRET = "unit-test-secret-please-change-0123456789"
        config.ADMIN_USERNAME = "admin"
        config.ADMIN_PASSWORD = ""
        config.ADMIN_PASSWORD_HASH = auth.hash_password("admin-pass-123456", iterations=1000)
        config.AGENT_USERNAME = "agent"
        config.AGENT_PASSWORD = ""
        config.AGENT_PASSWORD_HASH = auth.hash_password("agent-pass-123456", iterations=1000)
        config.ALLOW_PLAINTEXT_PASSWORDS = False
        config.SESSION_TTL_SECONDS = 3600

    def tearDown(self):
        for k, v in self._orig.items():
            setattr(config, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_login_session_signature_csrf_and_ttl(self):
        self.assertEqual(auth.login("admin", "admin-pass-123456"), "admin")
        self.assertEqual(auth.login("agent", "agent-pass-123456"), "agent")
        self.assertIsNone(auth.login("admin", "wrong"))
        token, csrf = auth.create_session("admin", username="admin")
        payload = auth.verify_session(token)
        self.assertEqual(payload["role"], "admin")
        self.assertEqual(payload["username"], "admin")
        self.assertTrue(auth.verify_csrf(payload, csrf))
        self.assertFalse(auth.verify_csrf(payload, "wrong"))
        self.assertIsNone(auth.verify_session(token + "x"))
        # 登出后服务端吊销：旧 Cookie 立即失效，不能只清浏览器。
        self.assertTrue(auth.revoke_session(payload["jti"]))
        self.assertIsNone(auth.verify_session(token))
        token2, csrf2 = auth.create_session("admin", username="admin")
        payload2 = auth.verify_session(token2)
        self.assertTrue(auth.verify_csrf(payload2, csrf2))
        config.SESSION_TTL_SECONDS = -5
        expired, _ = auth.create_session("admin", username="admin")
        self.assertIsNone(auth.verify_session(expired))

    def test_credential_timing_safe_comparison_and_empty_password(self):
        config.AGENT_PASSWORD_HASH = ""
        self.assertIsNone(auth.login("agent", ""))
        self.assertEqual(auth.login("admin", "admin-pass-123456"), "admin")

    def test_plaintext_password_rejected_by_default(self):
        config.ADMIN_PASSWORD_HASH = ""
        config.ADMIN_PASSWORD = "admin-pass-123456"
        self.assertIsNone(auth.login("admin", "admin-pass-123456"))
        config.ALLOW_PLAINTEXT_PASSWORDS = True
        self.assertEqual(auth.login("admin", "admin-pass-123456"), "admin")

    def test_password_change_invalidates_existing_sessions(self):
        token, _ = auth.create_session("admin", username="admin")
        self.assertIsNotNone(auth.verify_session(token))
        config.ADMIN_PASSWORD_HASH = auth.hash_password("new-admin-pass-987654", iterations=1000)
        self.assertIsNone(auth.verify_session(token))

    def test_security_config_rejects_weak_or_placeholder_setup(self):
        auth.validate_security_config()  # 当前配置合法，不应抛错
        config.AUTH_SECRET = "replace-with-a-long-random-secret-at-least-32-chars"
        with self.assertRaises(RuntimeError):
            auth.validate_security_config()
        config.AUTH_SECRET = "unit-test-secret-please-change-0123456789"
        config.ADMIN_PASSWORD_HASH = auth.hash_password("replace-with-a-strong-admin-password", iterations=1000)
        with self.assertRaises(RuntimeError):
            auth.validate_security_config()
        config.ADMIN_PASSWORD_HASH = ""
        config.ADMIN_PASSWORD = "admin-pass-123456"
        with self.assertRaises(RuntimeError):
            auth.validate_security_config()

class TestAuthAPI(unittest.TestCase):
    def setUp(self):
        self._orig = {k: getattr(config, k) for k in CONFIG_KEYS}
        self.tmp = Path(tempfile.mkdtemp(prefix="yueyan_auth_api_"))
        config.DATA_DIR = self.tmp
        config.DB_PATH = self.tmp / "app.db"
        config.NOTIFY_LOG = self.tmp / "notify.log"
        config.LEARNED_PATH = self.tmp / "learned.md"
        config.DEMO_MODE = True
        config.AUTH_ENABLED = True
        config.AUTH_SECRET = "unit-test-secret-please-change-0123456789"
        config.ADMIN_USERNAME = "admin"
        config.ADMIN_PASSWORD = ""
        config.ADMIN_PASSWORD_HASH = auth.hash_password("admin-pass-123456", iterations=1000)
        config.AGENT_USERNAME = "agent"
        config.AGENT_PASSWORD = ""
        config.AGENT_PASSWORD_HASH = auth.hash_password("agent-pass-123456", iterations=1000)
        config.ALLOW_PLAINTEXT_PASSWORDS = False
        config.SESSION_TTL_SECONDS = 3600
        config.RATE_LIMIT_PER_MINUTE = 10000
        config.LOGIN_RATE_LIMIT_PER_MINUTE = 10000
        config.ALLOWED_ORIGINS = []
        self._orig_after = utils.is_after_hours
        utils.is_after_hours = lambda dt=None: False
        db.ensure_db()
        self.httpd = api.make_server("127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        utils.is_after_hours = self._orig_after
        for k, v in self._orig.items():
            setattr(config, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=h)
        resp = conn.getresponse()
        raw = resp.read()
        set_cookies = [v for k, v in resp.getheaders() if k.lower() == "set-cookie"]
        status = resp.status
        conn.close()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return status, payload, set_cookies

    def login(self, username, password):
        status, payload, set_cookies = self.request("POST", "/api/auth/login", {"username": username, "password": password})
        self.assertEqual(status, 200, payload)
        pairs = [c.split(";", 1)[0] for c in set_cookies]
        cookie = "; ".join(pairs)
        csrf = ""
        for pair in pairs:
            if pair.startswith("yueyan_csrf="):
                csrf = pair.split("=", 1)[1]
        self.assertTrue(cookie and csrf)
        return cookie, csrf, payload

    def test_role_auth_csrf_and_logout(self):
        status, _, _ = self.request("GET", "/api/dashboard?range=all")
        self.assertEqual(status, 401)
        status, _, _ = self.request("POST", "/api/settings", {"ai_enabled": True})
        self.assertEqual(status, 401)

        cookie, csrf, login_payload = self.login("admin", "admin-pass-123456")
        self.assertEqual(login_payload["role"], "admin")
        status, me, _ = self.request("GET", "/api/auth/me", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["username"], "admin")
        self.assertEqual(me["csrf"], csrf)
        status, dash, _ = self.request("GET", "/api/dashboard?range=all", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn("conversations", dash)

        # 有会话的写请求必须带 CSRF
        status, _, _ = self.request("POST", "/api/settings", {"ai_enabled": False}, headers={"Cookie": cookie})
        self.assertEqual(status, 403)
        status, _, _ = self.request(
            "POST", "/api/settings", {"ai_enabled": False},
            headers={"Cookie": cookie, "X-CSRF-Token": csrf},
        )
        self.assertEqual(status, 200)

        status, _, _ = self.request("POST", "/api/auth/logout", {}, headers={"Cookie": cookie, "X-CSRF-Token": csrf})
        self.assertEqual(status, 200)
        # 服务端会话已吊销：旧 Cookie 立刻失效（不是只清浏览器）
        status, me_after, _ = self.request("GET", "/api/auth/me", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertFalse(me_after["authenticated"])
        status, _, _ = self.request("GET", "/api/dashboard?range=all", headers={"Cookie": cookie})
        self.assertEqual(status, 401)

        # 坐席可看坐席台/模拟器，但不能看数据看板或重载知识
        agent_cookie, agent_csrf, agent_login = self.login("agent", "agent-pass-123456")
        self.assertEqual(agent_login["role"], "agent")
        status, _, _ = self.request("GET", "/api/agent/conversations", headers={"Cookie": agent_cookie})
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/api/dashboard?range=all", headers={"Cookie": agent_cookie})
        self.assertEqual(status, 403)
        status, _, _ = self.request(
            "POST", "/api/knowledge/reload", {},
            headers={"Cookie": agent_cookie, "X-CSRF-Token": agent_csrf},
        )
        self.assertEqual(status, 403)

    def test_export_and_delete_require_reauth_and_are_audited(self):
        cookie, csrf, _ = self.login("admin", "admin-pass-123456")
        status, _, _ = self.request("GET", "/api/data/export", headers={"Cookie": cookie})
        self.assertEqual(status, 403)
        status, payload, _ = self.request(
            "GET", "/api/data/export",
            headers={"Cookie": cookie, "X-Reauth-Password": "admin-pass-123456"},
        )
        self.assertEqual(status, 200)
        self.assertIn("tables", payload)

        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        status, _, _ = self.request(
            "DELETE", f"/api/conversations/{cid}",
            headers={"Cookie": cookie, "X-CSRF-Token": csrf},
        )
        self.assertEqual(status, 403)
        status, _, _ = self.request(
            "DELETE", f"/api/conversations/{cid}",
            headers={"Cookie": cookie, "X-CSRF-Token": csrf, "X-Reauth-Password": "admin-pass-123456"},
        )
        self.assertEqual(status, 200)

        status, logs, _ = self.request("GET", "/api/audit/logs", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        actions = [row["action"] for row in logs["logs"]]
        self.assertIn("data.export", actions)
        self.assertIn("conversation.delete", actions)

    def test_login_logout_are_audited_without_secrets(self):
        cookie, csrf, _ = self.login("admin", "admin-pass-123456")
        session_token = ""
        for pair in cookie.split("; "):
            if pair.startswith("yueyan_session="):
                session_token = pair.split("=", 1)[1]
        self.assertTrue(session_token)
        status, _, _ = self.request("POST", "/api/auth/logout", {}, headers={"Cookie": cookie, "X-CSRF-Token": csrf})
        self.assertEqual(status, 200)
        # 旧会话已吊销，重新登录后读取审计日志
        cookie2, _csrf2, _ = self.login("admin", "admin-pass-123456")
        status, logs, _ = self.request("GET", "/api/audit/logs", headers={"Cookie": cookie2})
        self.assertEqual(status, 200)
        rows = logs["logs"]
        actions = [row["action"] for row in rows]
        self.assertIn("auth.login", actions)
        self.assertIn("auth.logout", actions)
        blob = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn("admin-pass-123456", blob)
        self.assertNotIn(csrf, blob)
        self.assertNotIn(session_token, blob)
        for row in rows:
            if row["action"] in ("auth.login", "auth.logout"):
                self.assertEqual(row["ip"], "127.0.0.1")
                self.assertEqual(row["actor"], "admin")
                self.assertEqual(row["role"], "admin")

    def test_public_state_masks_pii_and_agent_endpoint_requires_login(self):
        st = chat.create_conversation("微信私信")
        cid = st["conversation"]["id"]
        chat.submit_lead(cid, {
            "contact_type": "手机号", "contact": "13800138000",
            "project": "小气泡清洁", "consent": True,
        })
        status, public, _ = self.request("GET", f"/api/conversations/{cid}")
        self.assertEqual(status, 200)
        blob = json.dumps(public, ensure_ascii=False)
        self.assertNotIn("13800138000", blob)
        self.assertIn("138****8000", blob)
        self.assertNotIn("notified", public["lead"])
        self.assertNotIn("note", public["lead"])

        status, _, _ = self.request("GET", f"/api/agent/conversations/{cid}")
        self.assertEqual(status, 401)
        cookie, _csrf, _ = self.login("agent", "agent-pass-123456")
        status, full, _ = self.request("GET", f"/api/agent/conversations/{cid}", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertEqual(full["lead"]["contact"], "13800138000")

    def test_agent_pages_redirect_without_login(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        conn.request("GET", "/dashboard")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 302)
        self.assertTrue(resp.getheader("Location", "").startswith("/login?next="))
        resp.read()
        conn.close()


class TestPiiChain(BaseCase):
    def test_lead_confirmation_and_log_are_masked(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        chat.submit_lead(cid, {
            "contact_type": "手机号", "contact": "138 0013 8000",
            "project": "小气泡清洁", "consent": True,
        })
        state = chat.get_state(cid)
        confirm = state["messages"][-1]["content"]
        self.assertIn("138****8000", confirm)
        self.assertNotIn("13800138000", confirm)
        self.assertEqual(state["lead"]["contact"], "13800138000")  # 运营库保留完整线索，供回访
        time.sleep(0.4)
        log_text = config.NOTIFY_LOG.read_text(encoding="utf-8")
        self.assertNotIn("13800138000", log_text)
        self.assertIn("138****8000", log_text)

    def test_channel_event_payload_masked_in_db(self):
        douyin.simulate_inbound("dy_pii", "我手机号 13812345678，想约小气泡", nickname="测试")
        conn = db.connect()
        try:
            rows = conn.execute("SELECT payload FROM channel_events ORDER BY id DESC").fetchall()
        finally:
            conn.close()
        joined = "\n".join(r["payload"] for r in rows)
        self.assertNotIn("13812345678", joined)
        self.assertIn("138****5678", joined)

    def test_learn_knowledge_masks_pii_and_rejects_unsafe_claims(self):
        res = chat.learn_knowledge("顾客手机号 13800138000 可以加微信吗？", "可以，门店微信是 wxid_abc123", "c_x")
        self.assertTrue(res["ok"])
        text = config.LEARNED_PATH.read_text(encoding="utf-8")
        self.assertNotIn("13800138000", text)
        self.assertNotIn("wxid_abc123", text)
        self.assertIn("138****8000", text)
        with self.assertRaises(chat.ChatError) as ctx:
            chat.learn_knowledge("能根治吗？", "保证根治，无效退款。", "c_x")
        self.assertEqual(ctx.exception.status, 400)

    def test_export_and_delete_conversation(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        chat.handle_message(cid, "小气泡多少钱？")
        chat.submit_lead(cid, {"contact_type": "手机号", "contact": "13912345678", "project": "小气泡清洁", "consent": True})
        snapshot = store.export_all_data()
        self.assertEqual(snapshot["schema"], "yueyan-ai-export-v1")
        self.assertIn(cid, [c["id"] for c in snapshot["tables"]["conversations"]])
        deleted = store.delete_conversation(cid)
        self.assertIsNotNone(deleted)
        self.assertIsNone(store.get_conversation(cid))
        self.assertEqual(store.get_messages(cid), [])
        self.assertEqual(store.get_leads_for_conversation(cid), [])
        self.assertIsNone(store.delete_conversation(cid))

    def test_outbound_notification_masks_contact_by_default(self):
        lead = {
            "name": "李女士", "contact_type": "手机号", "contact": "13912345678",
            "project": "小气泡清洁", "channel": "微信私信", "contact_time": "下午", "created_at": "2026-12-29 10:00:00",
        }
        conv = {"id": "c_x", "channel": "微信私信"}
        messages = [{"role": "user", "content": "我的手机号是 13912345678"}]
        _title, text = chat.format_lead_notification(lead, messages, "c_x")
        self.assertNotIn("13912345678", text)
        self.assertIn("139****5678", text)
        self.assertIn("坐席工作台", text)
        _title2, text2 = chat.format_handoff_notification(conv, "高意向留资", "", messages, lead)
        self.assertNotIn("13912345678", text2)
        # 显式开启时才带完整号码（业务确需时）
        config.NOTIFY_INCLUDE_PII = True
        _title3, text3 = chat.format_lead_notification(lead, messages, "c_x")
        self.assertIn("13912345678", text3)


class TestBoundedState(BaseCase):
    def test_conversation_id_has_high_entropy(self):
        cid = utils.new_conversation_id()
        self.assertTrue(cid.startswith("c_"))
        self.assertGreaterEqual(len(cid) - 2, 32)
        ids = {utils.new_conversation_id() for _ in range(500)}
        self.assertEqual(len(ids), 500)

    def test_rate_buckets_are_bounded(self):
        orig_max = api._RATE_MAX_BUCKETS
        api._RATE_MAX_BUCKETS = 32
        api._RATE_BUCKETS.clear()
        api._rate_last_sweep = 0.0
        try:
            for i in range(200):
                api._rate_allow(f"get:10.0.0.{i}", 100)
            self.assertLessEqual(len(api._RATE_BUCKETS), 32)
        finally:
            api._RATE_MAX_BUCKETS = orig_max
            api._RATE_BUCKETS.clear()
            api._rate_last_sweep = 0.0

    def test_conversation_locks_are_striped_and_bounded(self):
        locks = {id(chat._conv_lock(f"c_{i}")) for i in range(2000)}
        self.assertLessEqual(len(locks), chat._CONV_LOCK_STRIPES)
        self.assertIs(chat._conv_lock("c_same"), chat._conv_lock("c_same"))


class TestNotifySemantics(BaseCase):
    def test_log_only_is_not_delivery(self):
        result = notify.send_notification("测试", "请联系 13800138000")
        self.assertFalse(result["ok"])
        self.assertFalse(result["external"])
        self.assertIn("未送达", result["detail"])
        log_text = config.NOTIFY_LOG.read_text(encoding="utf-8")
        self.assertNotIn("13800138000", log_text)

    def test_external_retry_then_success_and_failure(self):
        config.WECOM_WEBHOOK_URL = "https://example.invalid/hook"
        calls = {"n": 0}

        def flaky(title, text):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("temporary")
            return "ok"

        orig = notify._send_wecom
        notify._send_wecom = flaky
        try:
            result = notify.send_notification("测试", "通知正文 13800138000")
        finally:
            notify._send_wecom = orig
        self.assertTrue(result["ok"])
        self.assertTrue(result["external"])
        self.assertEqual(calls["n"], 2)

        def always_fail(title, text):
            raise RuntimeError("down")

        notify._send_wecom = always_fail
        try:
            failed = notify.send_notification("测试", "通知正文")
        finally:
            notify._send_wecom = orig
        self.assertFalse(failed["ok"])
        self.assertIn("企业微信群机器人", failed["failed"])


class TestConcurrency(BaseCase):
    def test_takeover_during_generation_suppresses_bot_reply(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        # 清掉开场白，便于断言没有新增 assistant 消息
        cfg_before = (config.DEMO_MODE, config.DEEPSEEK_API_KEY)
        config.DEMO_MODE = False
        config.DEEPSEEK_API_KEY = "unit-test-key"
        entered = threading.Event()
        release = threading.Event()
        orig_complete = llm.complete

        def slow_complete(messages, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return "小气泡清洁 ¥128，约 40 分钟，欢迎到店体验。"

        llm.complete = slow_complete
        result_box: dict = {}

        def worker():
            try:
                result_box["result"] = chat.handle_message(cid, "小气泡多少钱？")
            except Exception as exc:  # noqa: BLE001
                result_box["error"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        try:
            thread.start()
            self.assertTrue(entered.wait(timeout=3), "handle_message 未进入模型调用")
            takeover_state = chat.takeover(cid)
            self.assertEqual(takeover_state["conversation"]["status"], "human")
            release.set()
            thread.join(timeout=5)
        finally:
            release.set()
            llm.complete = orig_complete
            config.DEMO_MODE, config.DEEPSEEK_API_KEY = cfg_before
        self.assertNotIn("error", result_box)
        result = result_box["result"]
        self.assertTrue(result.get("superseded"))
        self.assertIsNone(result.get("reply"))
        state = chat.get_state(cid)
        self.assertEqual(state["conversation"]["status"], "human")
        assistant_texts = [m["content"] for m in state["messages"] if m["role"] == "assistant"]
        self.assertFalse(any("¥128" in t for t in assistant_texts), "接管后的 AI 回复不应落库")


class TestDouyinSecurity(BaseCase):
    @staticmethod
    def payload(challenge=None, text="你好", mid="m1"):
        if challenge is not None:
            return {"event": "verify_webhook", "content": {"challenge": challenge}}
        return {
            "event": "im_receive_msg", "from_user_id": "u1", "to_user_id": "store",
            "content": {"conversation_short_id": "conv1", "server_message_id": mid, "message_type": "text", "text": text},
        }

    def signed(self, payload, secret="testsecret"):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        sig = hashlib.sha1(secret.encode("utf-8") + raw).hexdigest()
        return raw, {"X-Douyin-Signature": sig}

    def test_webhook_requires_secret_even_in_simulator(self):
        raw, _ = self.signed(self.payload(challenge="c-no-secret"))
        config.DOUYIN_CLIENT_SECRET = ""
        status, body = douyin.handle_webhook(raw, {}, async_process=False)
        self.assertEqual(status, 401)
        self.assertIn("DOUYIN_CLIENT_SECRET", body["error"])

    def test_challenge_replay_is_rejected_within_ttl(self):
        raw, headers = self.signed(self.payload(challenge="replay-challenge-1"))
        status, body = douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 200)
        self.assertEqual(body["challenge"], "replay-challenge-1")
        status, body = douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 409)
        self.assertIn("防重放", body["error"])

    def test_outbound_sanitizer_covers_aliases_and_sentence_boundary(self):
        text = "加我vx：abc_12345，扫二维码领券，V信 xyz_98765，详情 https://evil.example/x"
        out = douyin.prepare_outbound_text(text)
        for bad in ("vx", "V信", "abc_12345", "xyz_98765", "二维码", "扫码", "http"):
            self.assertNotIn(bad, out)
        long_sentences = "第一句话没有问题。" * 120
        cut = douyin.prepare_outbound_text(long_sentences)
        self.assertLessEqual(len(cut), 1000)
        self.assertTrue(cut.endswith("。"))
        self.assertNotIn("…", cut)

    def test_douyin_webhook_no_longer_accepts_missing_signature(self):
        raw, _ = self.signed(self.payload(text="想了解一下项目，最近脸很干", mid="m-nosig"))
        status, _ = douyin.handle_webhook(raw, {}, async_process=False)
        self.assertEqual(status, 401)


class TestHttpGuards(BaseCase):
    def _raw_request(self, path: str, content_length: str) -> str:
        srv = api.make_server("127.0.0.1", 0)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.settimeout(5)
                req = (
                    f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    f"Content-Length: {content_length}\r\nConnection: close\r\n\r\n"
                ).encode("latin-1")
                sock.sendall(req)
                return sock.recv(4096).decode("latin-1", "replace")
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(timeout=3)

    def test_parse_content_length_rejects_negative_and_oversize(self):
        self.assertEqual(api._parse_content_length(None, 1000), 0)
        self.assertEqual(api._parse_content_length("", 1000), 0)
        self.assertEqual(api._parse_content_length("42", 1000), 42)
        with self.assertRaises(ValueError):
            api._parse_content_length("-1", 1000)
        with self.assertRaises(ValueError):
            api._parse_content_length("abc", 1000)
        with self.assertRaises(ValueError):
            api._parse_content_length("2000", 1000)

    def test_negative_content_length_returns_400(self):
        status_line = self._raw_request("/api/conversations", "-1")
        self.assertIn(" 400 ", status_line)

    def test_oversize_content_length_returns_400(self):
        status_line = self._raw_request("/api/conversations", "999999999999")
        self.assertIn(" 400 ", status_line)

    def test_session_cookie_secure_follows_config_not_header(self):
        config.COOKIE_SECURE = True
        for header in api._session_cookie_headers("tok", "csr"):
            self.assertIn("; Secure", header)
        config.COOKIE_SECURE = False
        for header in api._session_cookie_headers("tok", "csr"):
            self.assertNotIn("; Secure", header)

    def test_worker_slots_reject_when_exhausted(self):
        srv = api.make_server("127.0.0.1", 0)
        try:
            self.assertTrue(hasattr(srv, "_worker_slots"))
            srv._worker_slots = mock.Mock()
            srv._worker_slots.acquire = mock.Mock(return_value=False)
            request = mock.Mock()
            srv.process_request(request, ("127.0.0.1", 1))
            request.sendall.assert_called_once()
            request.shutdown.assert_called_once()
            request.close.assert_called_once()
        finally:
            srv.server_close()


class TestLlmReliability(BaseCase):
    class _FakeResp:
        def __init__(self, chunks):
            self._chunks = chunks

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __iter__(self):
            return iter(self._chunks)

    def setUp(self):
        super().setUp()
        config.DEMO_MODE = False
        config.DEEPSEEK_API_KEY = "unit-test-llm-key"
        config.LLM_MAX_RETRIES = 2
        config.LLM_BREAKER_FAILURES = 3
        config.LLM_BREAKER_COOLDOWN_SECONDS = 60
        config.LLM_TIMEOUT_SECONDS = 5
        self._reset_llm_state()

    def _reset_llm_state(self):
        with llm._usage_lock:
            for key in ("calls", "successes", "failures", "retries",
                        "prompt_tokens", "completion_tokens", "total_tokens",
                        "trimmed_messages", "trimmed_tokens"):
                llm._usage[key] = 0
            llm._usage["estimated_cost"] = 0.0
            llm._breaker["consecutive_failures"] = 0
            llm._breaker["open_until"] = 0.0
            llm._breaker["last_trip_at"] = ""

    @staticmethod
    def _http_error(code: int) -> urllib.error.HTTPError:
        return urllib.error.HTTPError("http://unit.test", code, "err", {}, None)

    @staticmethod
    def _sse_resp() -> "_FakeResp":
        return TestLlmReliability._FakeResp([
            b'data: {"choices":[{"delta":{"content":"\\u4f60\\u597d"}}]}\n',
            b'data: [DONE]\n',
        ])

    def test_429_is_not_retried_and_does_not_trip_breaker(self):
        with mock.patch.object(urllib.request, "urlopen", side_effect=self._http_error(429)) as uo:
            for _ in range(3):
                with self.assertRaises(llm.NonRetryableError):
                    llm.complete([{"role": "user", "content": "hi"}], temperature=0.0, max_tokens=8)
        self.assertEqual(uo.call_count, 3)
        snap = llm.usage_snapshot()
        self.assertEqual(snap["retries"], 0)
        self.assertEqual(snap["breaker"]["consecutive_failures"], 0)
        self.assertEqual(snap["failures"], 3)

    def test_402_is_not_retried(self):
        with mock.patch.object(urllib.request, "urlopen", side_effect=self._http_error(402)) as uo:
            with self.assertRaises(llm.NonRetryableError):
                llm.complete([{"role": "user", "content": "hi"}], temperature=0.0, max_tokens=8)
        self.assertEqual(uo.call_count, 1)
        self.assertEqual(llm.usage_snapshot()["retries"], 0)

    def test_500_is_retried_then_succeeds(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("http://unit.test", 500, "boom", {}, None)
            return self._sse_resp()

        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            out = llm.complete([{"role": "user", "content": "hi"}], temperature=0.0, max_tokens=8)
        self.assertEqual(out, "你好")
        self.assertEqual(calls["n"], 2)
        snap = llm.usage_snapshot()
        self.assertEqual(snap["retries"], 1)
        self.assertEqual(snap["successes"], 1)
        self.assertEqual(snap["breaker"]["consecutive_failures"], 0)

    def test_network_error_is_retried_then_succeeds(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError("network down")
            return self._sse_resp()

        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            out = llm.complete([{"role": "user", "content": "hi"}], temperature=0.0, max_tokens=8)
        self.assertEqual(out, "你好")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(llm.usage_snapshot()["retries"], 1)


class TestPromptPriceInjection(unittest.TestCase):
    def test_suggest_prompt_uses_kb_new_guest_price(self):
        kb = knowledge.KnowledgeBase()
        search = {"confident": False, "chunks": []}
        prompt = chat._build_suggest_prompt("抖音私信", search, False, kb)
        self.assertIn("新客体验套餐 ¥99", prompt)
        self.assertNotIn("新客体验套餐 ¥199", prompt)

        kb.projects_by_name["新客体验套餐"]["price"] = 199
        kb.projects_by_name["新客体验套餐"]["original_price"] = 299
        kb.projects_by_name["新客体验套餐"]["duration"] = "约 80 分钟"
        prompt2 = chat._build_suggest_prompt("抖音私信", search, False, kb)
        self.assertIn("新客体验套餐 ¥199", prompt2)
        self.assertIn("原价 ¥299", prompt2)
        self.assertIn("80 分钟", prompt2)
        self.assertNotIn("新客体验套餐 ¥99", prompt2)


if __name__ == "__main__":
    unittest.main()
