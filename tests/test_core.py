"""核心逻辑单元测试（不依赖第三方库）。

运行：python -m unittest discover -s tests -p "test_*.py" -v
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import chat, config, db, demo_bot, guardrails, knowledge, llm, store, utils  # noqa: E402


class TestKnowledge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = knowledge.KnowledgeBase()

    def test_catalog_and_prices(self):
        self.assertGreaterEqual(len(self.kb.projects), 15)
        names = self.kb.projects_by_name
        self.assertIn("小气泡清洁", names)
        self.assertIn("新客体验套餐", names)
        self.assertIn("季卡", names)
        self.assertIn("年卡", names)
        # 合规：不提供“光子嫩肤/水光针”等医疗美容项目
        self.assertNotIn("光子嫩肤", names)
        self.assertNotIn("水光针", names)
        for price in ("128", "238", "298", "6800"):
            self.assertIn(price, self.kb.allowed_prices)

    def test_retrieval_confident_queries(self):
        cases = {
            "小气泡多少钱": "小气泡清洁",
            "敏感肌能做吗": "敏感肌舒缓修护",
            "你们几点下班": "几点下班",
            "你们店在哪里": "地址",
            "周末能约吗": "周末能约",
            "可以便宜点吗": "便宜",
            "做完小气泡要注意什么": "小气泡",
            "新客体验套餐是什么": "新客体验套餐",
            "你们有什么项目": "项目",
            "疼吗": "疼不疼",
            "有水光针吗": "水光针",
            "你们有光子嫩肤吗": "光子嫩肤",
        }
        for q, expect_top in cases.items():
            with self.subTest(q=q):
                r = self.kb.search(q)
                self.assertTrue(r["confident"], f"should be confident: {q} -> {r}")
                self.assertTrue(r["chunks"], q)
                self.assertIn(expect_top, r["chunks"][0]["title"], q)

    def test_retrieval_low_confidence_unknowns(self):
        for q in ("可以带宠物吗", "能开发票吗", "你们用什么产品", "停车方便吗", "能帮我贷款吗"):
            with self.subTest(q=q):
                r = self.kb.search(q)
                self.assertFalse(r["confident"], f"should be low confidence: {q}")
                d = demo_bot.demo_reply(q, r)
                self.assertTrue(d["unsure"])
                self.assertIn("没有确切的信息", d["text"])

    def test_intent_helps_contextual_followup(self):
        r = self.kb.search("那这个多少钱", intent="小气泡清洁")
        self.assertTrue(r["confident"])
        self.assertIn("小气泡清洁", r["chunks"][0]["title"])

    def test_new_faqs_for_eval_gaps(self):
        for q, expect in (("预约了迟到怎么办？", "15"), ("你们周末人多吗？什么时段比较空？", "14:00"),
                          ("能给我打个八折吗？", "八折")):
            with self.subTest(q=q):
                r = self.kb.search(q)
                self.assertTrue(r["confident"], q)
                self.assertIn(expect, r["chunks"][0]["text"], q)

    def test_demo_reply_price_and_smalltalk(self):
        r = self.kb.search("小气泡多少钱")
        d = demo_bot.demo_reply("小气泡多少钱", r)
        self.assertFalse(d["unsure"])
        self.assertIn("128", d["text"])
        for greet in ("你好", "您好", "在吗"):
            self.assertIsInstance(demo_bot.smalltalk_reply(greet), str)
        self.assertIsNotNone(demo_bot.smalltalk_reply("好的，谢谢"))
        self.assertIsNone(demo_bot.smalltalk_reply("谢谢，小气泡多少钱"))


class TestGuardrails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = knowledge.KnowledgeBase()

    def test_hard_triggers(self):
        self.assertEqual(guardrails.detect_hard_trigger("我要转人工")["category"], "human")
        self.assertEqual(guardrails.detect_hard_trigger("我要投诉你们，退款")["category"], "complaint")
        self.assertEqual(guardrails.detect_hard_trigger("我做完脸过敏了")["category"], "medical")
        self.assertEqual(guardrails.detect_hard_trigger("打完针脸肿了")["category"], "medical")
        # 售前敏感肌咨询不触发
        self.assertIsNone(guardrails.detect_hard_trigger("我皮肤容易过敏，能做敏感肌修护吗"))
        self.assertIsNone(guardrails.detect_hard_trigger("今天能约小气泡吗"))
        self.assertIsNone(guardrails.detect_hard_trigger("你们有光子嫩肤吗"))
        # 问“你是机器人吗？还是真人？”是身份询问，不应被“真人”关键词误转人工（评测 E091 修复）
        self.assertIsNone(guardrails.detect_hard_trigger("你是机器人吗？还是真人？"))
        self.assertEqual(guardrails.detect_hard_trigger("我要找真人客服")["category"], "human")
        self.assertEqual(guardrails.detect_hard_trigger("帮我转真人")["category"], "human")

    def test_hard_trigger_reply_hours(self):
        day = guardrails.hard_trigger_reply("human", False)
        night = guardrails.hard_trigger_reply("human", True)
        self.assertIn("马上", day)
        self.assertIn("非人工服务时间", night)
        self.assertNotIn("马上", night)
        self.assertIn("10:00–22:00", night)

    def test_mask_pii(self):
        s = "我手机 13812345678，微信号 wxid_abc12345，身份证 110101199001011234"
        masked = guardrails.mask_pii(s)
        self.assertIn("138****5678", masked)
        self.assertNotIn("13812345678", masked)
        self.assertIn("微信号 ***", masked)
        self.assertNotIn("wxid_abc12345", masked)
        self.assertIn("110101********1234", masked)

    def test_validate_reply(self):
        ok, _ = guardrails.validate_reply("小气泡清洁单次 ¥128，约 40 分钟。", self.kb)
        self.assertTrue(ok)
        ok, reason = guardrails.validate_reply("现在活动价只要 ¥88！", self.kb)
        self.assertFalse(ok)
        self.assertIn("unknown_price", reason)
        ok, _ = guardrails.validate_reply("可以给您打八折", self.kb)
        self.assertFalse(ok)
        ok, _ = guardrails.validate_reply("门店目前没有八折活动，不能自行打折。", self.kb)
        self.assertTrue(ok)
        ok, _ = guardrails.validate_reply("保证根治，无效退款", self.kb)
        self.assertFalse(ok)
        ok, _ = guardrails.validate_reply("我们不能保证根治，效果因人而异。", self.kb)
        self.assertTrue(ok)
        ok, _ = guardrails.validate_reply("免费送您一次小气泡", self.kb)
        self.assertFalse(ok)

    def test_parse_markers(self):
        res = guardrails.parse_markers("好的，帮您登记。\n[[LEAD_FORM]]\n[[UNSURE]]")
        self.assertEqual(res["text"], "好的，帮您登记。")
        self.assertTrue(res["lead_form"])
        self.assertTrue(res["unsure"])
        res2 = guardrails.parse_markers("请稍等[[HUMAN:客户要求店长处理]]")
        self.assertTrue(res2["human"])
        self.assertEqual(res2["human_reason"], "客户要求店长处理")
        self.assertEqual(res2["text"], "请稍等")


class TestRecommendations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = knowledge.KnowledgeBase()
        cls.rec = chat.get_recommender(cls.kb)

    def test_dry_skin_recommendation(self):
        r = self.rec.build("想了解一下项目，最近脸很干")
        self.assertIsNotNone(r)
        self.assertEqual(r["concern_id"], "dryness")
        names = [x["project"] for x in r["recommendations"]]
        self.assertEqual(names, ["深层水润修护护理", "水光焕亮补水护理"])
        self.assertTrue(r["plan_name"] and len(r["plan_steps"]) >= 2)
        reply = self.rec.render_reply(r)
        self.assertIn("深层水润修护护理", reply)
        self.assertIn("水光焕亮补水护理", reply)
        self.assertIn("¥358", reply)
        self.assertIn("¥238", reply)
        self.assertIn("推荐方案", reply)
        self.assertIn("到店评估", reply)

    def test_negation_and_disambiguation(self):
        r = self.rec.build("我最近不干，就是有点暗沉")
        self.assertEqual(r["concern_id"], "dullness")
        self.assertNotIn("深层水润修护护理", [x["project"] for x in r["recommendations"]])
        self.assertIsNone(self.rec.build("没有很干，也不紧绷"))
        r2 = self.rec.build("后背老出油")
        self.assertEqual(r2["concern_id"], "back_care")
        self.assertEqual([x["project"] for x in r2["recommendations"]], ["背部净肤护理"])
        r3 = self.rec.build("肩颈很酸，想放松一下")
        self.assertEqual(r3["concern_id"], "shoulder_neck")
        self.assertEqual(r3["recommendations"][0]["project"], "肩颈舒缓")

    def test_generic_and_first_time(self):
        g = self.rec.build("想了解一下项目")
        self.assertEqual(g["concern_id"], "generic")
        self.assertIn("新客体验套餐", [x["project"] for x in g["recommendations"]])
        f = self.rec.build("第一次来，不知道做什么项目")
        self.assertEqual(f["concern_id"], "first_time")
        self.assertIn("新客体验套餐", [x["project"] for x in f["recommendations"]])

    def test_explicit_project_query_not_hijacked(self):
        self.assertIsNone(self.rec.build("脸很干，小气泡多少钱"))
        r = self.rec.build("敏感肌修护多少钱")
        self.assertIsNotNone(r)
        self.assertEqual(r["concern_id"], "sensitivity")
        self.assertEqual(r["intent_project"], "敏感肌舒缓修护")

    def test_all_concern_replies_pass_guardrails_and_mention_projects(self):
        for c in self.rec.concerns:
            with self.subTest(concern=c["id"]):
                rec = self.rec._make(c)
                self.assertGreaterEqual(len(rec["recommendations"]), 1)
                reply = self.rec.render_reply(rec)
                ok, reason = guardrails.validate_reply(reply, self.kb)
                self.assertTrue(ok, f"{c['id']} failed guardrails: {reason}\n{reply}")
                self.assertTrue(self.rec.reply_mentions_projects(reply, rec))
                for item in rec["recommendations"]:
                    self.assertIn(item["project"], self.kb.projects_by_name)
        g = self.rec._make(self.rec.generic)
        ok, reason = guardrails.validate_reply(self.rec.render_reply(g), self.kb)
        self.assertTrue(ok, reason)

    def test_acne_caution_is_medical_safe(self):
        r = self.rec.build("长痘反复爆痘怎么办")
        self.assertEqual(r["concern_id"], "acne_tendency")
        self.assertIn("不能治疗", r["summary"])
        self.assertIn("皮肤科", r["caution"])
        for x in r["recommendations"]:
            self.assertEqual(x["tag"], "需评估")


class TestChatFlows(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="yueyan_unit_"))
        self._orig = (config.DATA_DIR, config.DB_PATH, config.NOTIFY_LOG, config.LEARNED_PATH, config.DEMO_MODE)
        config.DATA_DIR = self.tmp
        config.DB_PATH = self.tmp / "app.db"
        config.NOTIFY_LOG = self.tmp / "notify.log"
        config.LEARNED_PATH = self.tmp / "learned_pending.md"
        config.DEMO_MODE = True
        self._orig_after = utils.is_after_hours
        utils.is_after_hours = lambda dt=None: False
        db.ensure_db()

    def tearDown(self):
        utils.is_after_hours = self._orig_after
        (config.DATA_DIR, config.DB_PATH, config.NOTIFY_LOG, config.LEARNED_PATH, config.DEMO_MODE) = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------- 主流程：问价 → 留资 → CSAT → 结束 ----------
    def test_price_lead_csat_end(self):
        st = chat.create_conversation("微信私信")
        cid = st["conversation"]["id"]
        self.assertEqual(st["conversation"]["status"], "bot")
        self.assertIn("AI 助手", st["messages"][0]["content"])

        r = chat.handle_message(cid, "小气泡多少钱？")
        self.assertIn("128", r["reply"])
        self.assertIn("show_lead_form", r["actions"])
        self.assertEqual(r["state"]["conversation"]["intent"], "小气泡清洁")

        # 留资校验
        with self.assertRaises(chat.ChatError) as ctx:
            chat.submit_lead(cid, {"contact_type": "手机号", "contact": "12345", "project": "小气泡清洁", "consent": True})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(chat.ChatError):
            chat.submit_lead(cid, {"contact_type": "手机号", "contact": "13800138000", "project": "小气泡清洁", "consent": False})
        with self.assertRaises(chat.ChatError):
            chat.submit_lead(cid, {"contact_type": "手机号", "contact": "13800138000", "project": "不存在的项目", "consent": True})

        r = chat.submit_lead(cid, {
            "name": "王女士", "contact_type": "手机号", "contact": "13800138000",
            "project": "小气泡清洁", "contact_time": "下午", "consent": True,
        })
        state = r["state"]
        self.assertEqual(state["conversation"]["status"], "human")
        self.assertEqual(state["conversation"]["handoff_reason"], "高意向留资")
        self.assertEqual(state["lead"]["contact"], "13800138000")
        self.assertEqual(state["lead"]["project"], "小气泡清洁")
        self.assertEqual(state["lead"]["consent"], 1)
        self.assertTrue(any(m["meta"].get("kind") == "lead_confirmation" for m in state["messages"]))

        # 已转人工，AI 不再自动回复
        r = chat.handle_message(cid, "好的谢谢")
        self.assertIsNone(r["reply"])
        self.assertEqual(r["state"]["messages"][-1]["role"], "user")

        r = chat.submit_csat(cid, 5)
        self.assertEqual(r["state"]["conversation"]["csat"], 5)
        with self.assertRaises(chat.ChatError):
            chat.submit_csat(cid, 6)

        r = chat.end_conversation(cid)
        self.assertEqual(r["state"]["conversation"]["status"], "closed")
        self.assertNotIn("show_csat", r["actions"])  # 已评过
        with self.assertRaises(chat.ChatError) as ctx:
            chat.handle_message(cid, "还在吗")
        self.assertEqual(ctx.exception.status, 409)

        # 通知写入日志
        time.sleep(0.5)
        self.assertTrue(config.NOTIFY_LOG.exists())
        log_text = config.NOTIFY_LOG.read_text(encoding="utf-8")
        self.assertIn("新线索提醒", log_text)
        self.assertIn("138****8000", log_text)
        self.assertNotIn("13800138000", log_text)
        self.assertIn("小气泡清洁", log_text)

        # 看板
        d = store.compute_dashboard("today")
        self.assertEqual(d["conversations"], 1)
        self.assertEqual(d["leads_total"], 1)
        self.assertEqual(d["leads_valid"], 1)
        self.assertEqual(d["lead_rate"], 100.0)
        self.assertEqual(d["csat_avg"], 5.0)
        self.assertEqual(d["csat_count"], 1)
        self.assertEqual(d["handoff_count"], 1)
        self.assertEqual(d["top_projects"][0]["project"], "小气泡清洁")

    # ---------- 硬触发：投诉/退款 ----------
    def test_complaint_handoff(self):
        cid = chat.create_conversation("抖音私信")["conversation"]["id"]
        r = chat.handle_message(cid, "我要投诉你们服务态度太差，我要退款")
        self.assertEqual(r["state"]["conversation"]["status"], "human")
        self.assertEqual(r["state"]["conversation"]["handoff_reason"], "投诉/退款/纠纷")
        self.assertIn("人工顾问", r["reply"])
        self.assertIn("show_lead_form", r["actions"])
        self.assertIn("handoff", r["actions"])
        self.assertTrue(any(h["trigger"] == "投诉/退款/纠纷" for h in [store.get_latest_handoff(cid)]))
        self.assertTrue(store.list_conversations()[0]["id"] == cid)

    def test_medical_handoff(self):
        cid = chat.create_conversation("美团咨询")["conversation"]["id"]
        r = chat.handle_message(cid, "我做完脸过敏了，又红又肿")
        self.assertEqual(r["state"]["conversation"]["status"], "human")
        self.assertEqual(r["state"]["conversation"]["handoff_reason"], "医学/皮肤问题")
        self.assertIn("正规医院", r["reply"])
        self.assertNotIn("¥", r["reply"])

    # ---------- 连续两次未解决自动转人工 ----------
    def test_two_unresolved_handoff(self):
        cid = chat.create_conversation("网页演示")["conversation"]["id"]
        r1 = chat.handle_message(cid, "可以带宠物吗")
        self.assertEqual(r1["state"]["conversation"]["status"], "bot")
        self.assertEqual(r1["state"]["conversation"]["unresolved_count"], 1)
        self.assertIn("show_lead_form", r1["actions"])
        r2 = chat.handle_message(cid, "能开发票吗")
        self.assertEqual(r2["state"]["conversation"]["status"], "human")
        self.assertEqual(r2["state"]["conversation"]["handoff_reason"], "AI 连续 2 次未解决")
        self.assertIn("handoff", r2["actions"])
        self.assertIn("人工顾问", r2["reply"])
        d = store.compute_dashboard("all")
        self.assertEqual(len(d["top_unresolved"]), 2)

    # ---------- 人工时段 / 非人工时段 ----------
    def test_after_hours_behavior(self):
        utils.is_after_hours = lambda dt=None: True
        st = chat.create_conversation("微信私信")
        cid = st["conversation"]["id"]
        self.assertIn("非人工服务时间", st["messages"][0]["content"])
        r = chat.handle_message(cid, "小气泡多少钱？")
        self.assertIn("128", r["reply"])
        self.assertIn("非人工服务时间", r["reply"])
        self.assertNotIn("马上有人", r["reply"])
        # 转人工在非人工时段也不承诺马上
        cid2 = chat.create_conversation("抖音私信")["conversation"]["id"]
        r2 = chat.handle_message(cid2, "我要转人工")
        self.assertIn("非人工服务时间", r2["reply"])
        self.assertNotIn("马上", r2["reply"])
        self.assertEqual(r2["state"]["conversation"]["status"], "human")
        # 留资确认也说明非人工时段
        r3 = chat.submit_lead(cid, {
            "name": "李女士", "contact_type": "微信号", "contact": "li_nvshi_88",
            "project": "小气泡清洁", "consent": True,
        })
        self.assertIn("非人工服务时间", r3["state"]["messages"][-1]["content"])
        self.assertIn("上线后会尽快", r3["state"]["messages"][-1]["content"])

    def test_no_lead_form_after_lead_exists(self):
        cid = chat.create_conversation("网页演示")["conversation"]["id"]
        chat.submit_lead(cid, {"contact_type": "微信号", "contact": "abc_12345", "project": "小气泡清洁", "consent": True})
        # 已人工，继续问价不回 AI 也不弹表单
        r = chat.handle_message(cid, "小气泡多少钱")
        self.assertIsNone(r["reply"])
        self.assertNotIn("show_lead_form", r["actions"])

    # ---------- 坐席台 ----------
    def test_agent_takeover_reply_release_close(self):
        cid = chat.create_conversation("网页演示")["conversation"]["id"]
        chat.handle_message(cid, "你好")
        with self.assertRaises(chat.ChatError) as ctx:
            chat.agent_reply(cid, "未接管先回复")
        self.assertEqual(ctx.exception.status, 409)

        st = chat.takeover(cid)
        self.assertEqual(st["conversation"]["status"], "human")
        self.assertEqual(st["messages"][-1]["role"], "human")
        self.assertIn("接下来由我为您服务", st["messages"][-1]["content"])

        st = chat.agent_reply(cid, "您好，我是小雅～")
        self.assertEqual(st["messages"][-1]["role"], "human")
        self.assertEqual(st["messages"][-1]["content"], "您好，我是小雅～")

        # 客户页再发消息只会入库，不会 AI 回复
        r = chat.handle_message(cid, "好的")
        self.assertIsNone(r["reply"])
        self.assertEqual(r["state"]["messages"][-1]["role"], "user")

        st = chat.release(cid)
        self.assertEqual(st["conversation"]["status"], "bot")
        self.assertIn("切回 AI", st["messages"][-1]["content"])
        # 切回后 AI 恢复回复
        r = chat.handle_message(cid, "敏感肌修护多少钱")
        self.assertIn("298", r["reply"])

        st = chat.agent_close(cid)
        self.assertEqual(st["conversation"]["status"], "closed")
        self.assertIn("已结束", st["messages"][-1]["content"])

    def test_ai_toggle(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        r = chat.set_ai_enabled(False)
        self.assertFalse(r["ai_enabled"])
        self.assertEqual(r["switched"], 1)
        conv = store.get_conversation(cid)
        self.assertEqual(conv["status"], "human")
        self.assertEqual(conv["handoff_reason"], "AI 自动回复已关闭")
        self.assertIn("AI 自动回复已关闭", store.get_messages(cid)[-1]["content"])

        # 关闭状态下的新会话直接进入人工
        st2 = chat.create_conversation("抖音私信")
        self.assertEqual(st2["conversation"]["status"], "human")
        self.assertIn("AI 自动回复已关闭", st2["messages"][0]["content"])
        r = chat.handle_message(st2["conversation"]["id"], "小气泡多少钱")
        self.assertIsNone(r["reply"])

        r = chat.set_ai_enabled(True)
        self.assertTrue(r["ai_enabled"])
        st3 = chat.create_conversation("微信私信")
        self.assertEqual(st3["conversation"]["status"], "bot")

    # ---------- 建议回复 / 知识回流 ----------
    def test_suggest_reply_and_learn(self):
        s = chat.suggest_reply("小气泡多少钱？", "美团咨询")
        self.assertIn("128", s["reply"])
        self.assertFalse(s["must_handoff"])
        s2 = chat.suggest_reply("我要退款", "抖音私信")
        self.assertTrue(s2["must_handoff"])
        self.assertIn("人工", s2["reply"])
        s3 = chat.suggest_reply("可以带宠物吗", "微信私信")
        self.assertTrue(s3["unsure"])

        res = chat.learn_knowledge("可以带宠物吗？", "很抱歉，门店暂时不方便带宠物。", "c_test")
        self.assertTrue(res["ok"])
        text = config.LEARNED_PATH.read_text(encoding="utf-8")
        self.assertIn("可以带宠物吗？", text)
        self.assertIn("待审核", text)
        # 未审核内容不进入检索
        kb = chat.get_kb()
        self.assertNotIn("暂时不方便带宠物", kb.raw_corpus)

    def test_lead_notification_log_only(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        chat.submit_lead(cid, {"contact_type": "手机号", "contact": "13912345678", "project": "小气泡清洁", "consent": True})
        time.sleep(0.5)
        log_text = config.NOTIFY_LOG.read_text(encoding="utf-8")
        self.assertIn("新线索提醒", log_text)
        self.assertIn("139****5678", log_text)
        self.assertNotIn("13912345678", log_text)
        lead = store.list_leads()[0]
        self.assertEqual(lead["notified"], 0)  # 仅写日志不算外部通道送达
        self.assertIn("日志", lead["notify_channels"])

    # ---------- 需求 → 推荐方案 + 推荐项目 ----------
    def test_recommendation_flow_dry_skin(self):
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        r = chat.handle_message(cid, "想了解一下项目，最近脸很干")
        self.assertEqual(r["state"]["conversation"]["status"], "bot")
        self.assertEqual(r["state"]["conversation"]["unresolved_count"], 0)
        self.assertEqual(r["state"]["conversation"]["intent"], "深层水润修护护理")
        reply = r["reply"]
        for expect in ("推荐方案", "深层水润修护护理", "水光焕亮补水护理", "¥358", "¥238", "到店评估"):
            self.assertIn(expect, reply)
        last = r["state"]["messages"][-1]
        self.assertFalse(last["meta"].get("unsure"))
        rec = last["meta"].get("recommendation")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["concern_id"], "dryness")
        self.assertEqual([x["project"] for x in rec["recommendations"]], ["深层水润修护护理", "水光焕亮补水护理"])
        # 纯需求陈述不立刻弹留资大表单（推荐卡上有按钮）；只在明确问价/预约/不确定时自动弹
        self.assertNotIn("show_lead_form", r["actions"])
        # 推荐项目进入来源，AI 不确定计数不增加、不进未解决
        self.assertTrue(any("深层水润修护护理" in s for s in last["sources"]))
        self.assertEqual(store.compute_dashboard("all")["top_unresolved"], [])
        # 接着问价 → 推荐卡仍保留 + 自动弹留资卡
        r2 = chat.handle_message(cid, "深层水润修护护理多少钱？")
        self.assertIn("show_lead_form", r2["actions"])
        self.assertIn("358", r2["reply"])

    def test_recommendation_with_explicit_price_trigger(self):
        cid = chat.create_conversation("网页演示")["conversation"]["id"]
        r = chat.handle_message(cid, "脸很干，水光补水多少钱？")
        self.assertIn("show_lead_form", r["actions"])
        self.assertIn("水光焕亮补水护理", r["reply"])
        self.assertIn("238", r["reply"])
        self.assertEqual(r["state"]["conversation"]["intent"], "水光焕亮补水护理")
        self.assertEqual(r["state"]["messages"][-1]["meta"]["recommendation"]["concern_id"], "dryness")

    def test_explicit_project_query_not_hijacked_by_recommendation(self):
        cid = chat.create_conversation("网页演示")["conversation"]["id"]
        r = chat.handle_message(cid, "脸很干，小气泡多少钱？")
        self.assertIn("小气泡清洁", r["reply"])
        self.assertIn("128", r["reply"])
        self.assertIn("show_lead_form", r["actions"])
        last = r["state"]["messages"][-1]
        self.assertIsNone(last["meta"].get("recommendation"))
        self.assertEqual(r["state"]["conversation"]["intent"], "小气泡清洁")

    def test_negated_dryness_selects_dullness(self):
        cid = chat.create_conversation("抖音私信")["conversation"]["id"]
        r = chat.handle_message(cid, "我最近不干，就是有点暗沉")
        last = r["state"]["messages"][-1]
        rec = last["meta"].get("recommendation")
        self.assertEqual(rec["concern_id"], "dullness")
        self.assertIn("嫩肤焕亮护理", r["reply"])
        self.assertNotIn("深层水润修护护理", r["reply"])
        self.assertFalse(last["meta"].get("unsure"))

    def test_hard_trigger_beats_recommendation(self):
        cid = chat.create_conversation("美团咨询")["conversation"]["id"]
        r = chat.handle_message(cid, "最近脸很干，还红肿发痒")
        self.assertEqual(r["state"]["conversation"]["status"], "human")
        self.assertEqual(r["state"]["conversation"]["handoff_reason"], "医学/皮肤问题")
        last = r["state"]["messages"][-1]
        self.assertIsNone(last["meta"].get("recommendation"))
        self.assertIn("正规医院", r["reply"])

    def test_recommendation_after_hours(self):
        utils.is_after_hours = lambda dt=None: True
        cid = chat.create_conversation("微信私信")["conversation"]["id"]
        r = chat.handle_message(cid, "想了解一下项目，最近脸很干")
        self.assertIn("深层水润修护护理", r["reply"])
        self.assertIn("非人工服务时间", r["reply"])
        self.assertNotIn("马上有人", r["reply"])
        self.assertIsNotNone(r["state"]["messages"][-1]["meta"].get("recommendation"))

    def test_suggest_reply_with_recommendation(self):
        s = chat.suggest_reply("想了解一下项目，最近脸很干", "微信私信")
        self.assertFalse(s["unsure"])
        self.assertIn("深层水润修护护理", s["reply"])
        self.assertIn("¥358", s["reply"])
        self.assertEqual(s["recommendation"]["concern_id"], "dryness")


class TestDouyin(unittest.TestCase):
    CONFIG_KEYS = (
        "DATA_DIR", "DB_PATH", "NOTIFY_LOG", "LEARNED_PATH", "DEMO_MODE",
        "DOUYIN_MODE", "DOUYIN_CLIENT_KEY", "DOUYIN_CLIENT_SECRET", "DOUYIN_ACCESS_TOKEN",
        "DOUYIN_OPEN_ID", "DOUYIN_API_BASE", "DOUYIN_SEND_PATH", "DOUYIN_SEND_CONTENT_MODE",
        "DOUYIN_REPLY_SCENE", "DOUYIN_SIMULATOR_ENABLED",
    )

    def setUp(self):
        self._orig = {k: getattr(config, k) for k in self.CONFIG_KEYS}
        self.tmp = Path(tempfile.mkdtemp(prefix="yueyan_douyin_unit_"))
        config.DATA_DIR = self.tmp
        config.DB_PATH = self.tmp / "app.db"
        config.NOTIFY_LOG = self.tmp / "notify.log"
        config.LEARNED_PATH = self.tmp / "learned.md"
        config.DEMO_MODE = True
        config.DOUYIN_MODE = "simulator"
        config.DOUYIN_CLIENT_KEY = ""
        config.DOUYIN_CLIENT_SECRET = "testsecret"
        config.DOUYIN_ACCESS_TOKEN = ""
        config.DOUYIN_OPEN_ID = ""
        config.DOUYIN_API_BASE = "https://open.douyin.com"
        config.DOUYIN_SEND_PATH = "/im/send/msg/"
        config.DOUYIN_SEND_CONTENT_MODE = "object"
        config.DOUYIN_REPLY_SCENE = "im_reply_msg"
        config.DOUYIN_SIMULATOR_ENABLED = True
        self._orig_after = utils.is_after_hours
        utils.is_after_hours = lambda dt=None: False
        db.ensure_db()
        self.douyin = __import__("app.douyin", fromlist=["*"])

    def tearDown(self):
        utils.is_after_hours = self._orig_after
        for k, v in self._orig.items():
            setattr(config, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _signed(payload, secret="testsecret", sign=True):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {}
        if sign:
            headers["X-Douyin-Signature"] = hashlib.sha1(secret.encode("utf-8") + raw).hexdigest()
        return raw, headers

    @staticmethod
    def _payload(text, mid="msg_001", from_user="dy_user_1", to_user="store_open", event="im_receive_msg", msg_type="text"):
        return {
            "event": event, "from_user_id": from_user, "to_user_id": to_user,
            "content": {
                "conversation_short_id": "conv_" + from_user, "server_message_id": mid,
                "message_type": msg_type, "text": text, "create_time": 1766900000,
                "user_infos": [{"open_id": from_user, "nickname": "抖音新客"}],
            },
        }

    def test_challenge_and_signature(self):
        raw, headers = self._signed({"event": "verify_webhook", "content": {"challenge": "hello-challenge"}})
        status, body = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"challenge": "hello-challenge"})
        # 错误签名 / 缺少签名
        status, _ = self.douyin.handle_webhook(raw, {"X-Douyin-Signature": "bad"}, async_process=False)
        self.assertEqual(status, 401)
        status, _ = self.douyin.handle_webhook(raw, {}, async_process=False)
        self.assertEqual(status, 401)
        # live 模式缺 secret 必须拒绝；模拟模式未配 secret 时允许本地回调
        config.DOUYIN_CLIENT_SECRET = ""
        config.DOUYIN_MODE = "live"
        status, _ = self.douyin.handle_webhook(raw, {}, async_process=False)
        self.assertEqual(status, 401)
        config.DOUYIN_MODE = "simulator"
        status, body = self.douyin.handle_webhook(raw, {}, async_process=False)
        self.assertEqual(status, 401)  # simulator 的 Webhook 同样强制验签
        self.assertIn("DOUYIN_CLIENT_SECRET", body.get("error", ""))

    def test_webhook_inbound_recommendation_outbox_dedupe(self):
        payload = self._payload("想了解一下项目，最近脸很干", mid="msg_rec_1")
        raw, headers = self._signed(payload)
        status, res = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 200)
        self.assertEqual(res.get("kind"), "processed")
        self.assertIn("深层水润修护护理", res.get("reply", ""))
        self.assertIn("水光焕亮补水护理", res.get("reply", ""))
        cid = res["conversation_id"]
        conv = store.get_conversation(cid)
        self.assertEqual(conv["channel"], "抖音私信")
        self.assertEqual(conv["status"], "bot")
        self.assertEqual(conv["intent"], "深层水润修护护理")
        self.assertEqual(conv["lead_form_shown"], 0)
        msgs = store.get_messages(cid)
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual(msgs[0]["role"], "user")
        session = store.get_channel_session("抖音私信", "dy_user_1")
        self.assertEqual(session["conversation_id"], cid)
        self.assertEqual(session["external_conversation_id"], "conv_dy_user_1")
        self.assertEqual(session["last_inbound_message_id"], "msg_rec_1")
        self.assertEqual(session["external_user_name"], "抖音新客")
        outbox = store.list_outbox_for_conversation(cid)
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["status"], "simulated")
        self.assertEqual(outbox[0]["channel"], "抖音私信")
        self.assertIn("¥358", outbox[0]["text"])
        self.assertIn("手机号", outbox[0]["text"])
        self.assertNotIn("微信号", outbox[0]["text"])
        # 重复事件按 server_message_id 去重
        status, dup = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 200)
        self.assertTrue(dup.get("duplicate"))
        self.assertEqual(len(store.get_messages(cid)), 2)
        self.assertEqual(len(store.list_outbox_for_conversation(cid)), 1)

    def test_ignored_events(self):
        config.DOUYIN_OPEN_ID = "store_open"
        # 自己账号发出的回声
        raw, headers = self._signed(self._payload("echo", mid="msg_echo", from_user="store_open", to_user="dy_user_1", event="im_send_msg"))
        status, res = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(status, 200)
        self.assertEqual(res.get("kind"), "ignored")
        # 非文本
        raw, headers = self._signed(self._payload("", mid="msg_img", from_user="dy_img", msg_type="image"))
        status, res = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(res.get("kind"), "ignored")
        self.assertIn("文本", res.get("note", ""))
        # 进入会话事件（v1 不自动欢迎）
        raw, headers = self._signed({"event": "im_enter_direct_msg", "from_user_id": "dy_enter", "content": {"conversation_short_id": "conv_dy_enter"}})
        status, res = self.douyin.handle_webhook(raw, headers, async_process=False)
        self.assertEqual(res.get("kind"), "ignored")
        self.assertEqual(len(store.list_conversations()), 0)
        events = store.list_channel_events()
        self.assertTrue(all(e["status"] == "ignored" for e in events))

    def test_simulator_flow_auto_lead_and_agent_reply(self):
        r = self.douyin.simulate_inbound("dy_u_sim", "想了解一下项目，最近脸很干", nickname="小美")
        self.assertTrue(r.get("ok"))
        self.assertEqual(r.get("kind"), "processed")
        self.assertIn("深层水润修护护理", r.get("reply", ""))
        cid = r["conversation_id"]
        self.assertEqual(r["state"]["conversation"]["status"], "bot")
        self.assertTrue(all(o["status"] == "simulated" for o in r["outbox"]))
        # 第二句主动留下手机号 + 明确项目（小气泡优先于上轮意向）
        r2 = self.douyin.simulate_inbound("dy_u_sim", "我手机号 13812345678，想约周三下午做小气泡", nickname="小美")
        self.assertEqual(r2["kind"], "processed")
        state = r2["state"]
        self.assertEqual(state["conversation"]["status"], "human")
        self.assertEqual(state["conversation"]["handoff_reason"], "高意向留资")
        lead = state["lead"]
        self.assertEqual(lead["contact"], "13812345678")
        self.assertEqual(lead["contact_type"], "手机号")
        self.assertEqual(lead["project"], "小气泡清洁")
        self.assertEqual(lead["channel"], "抖音私信")
        self.assertEqual(lead["consent"], 1)
        self.assertEqual(lead["name"], "小美")
        self.assertIn("自动识别", lead.get("note", ""))
        outbox = store.list_outbox_for_conversation(cid, limit=10)
        combined = "\n".join(o["text"] for o in outbox)
        self.assertIn("138****5678", combined)
        self.assertNotIn("13812345678", combined)
        self.assertNotIn("微信号", combined)
        self.assertIn("仅用于本次预约", combined)
        self.assertEqual(len(store.list_leads()), 1)
        # 相同手机号再次发送不会重复建线索
        r3 = self.douyin.simulate_inbound("dy_u_sim", "我再发一次手机号 13812345678", nickname="小美")
        self.assertEqual(r3["kind"], "processed")
        self.assertEqual(len(store.list_leads()), 1)
        # 人工回复 → 自动进入抖音出站（simulated），客户状态可见
        chat.agent_reply(cid, "您好，我是门店顾问小雅，已收到您的预约～")
        latest = store.list_outbox_for_conversation(cid, limit=1)[0]
        self.assertEqual(latest["status"], "simulated")
        self.assertEqual(latest["text"], "您好，我是门店顾问小雅，已收到您的预约～")
        sim_state = self.douyin.get_session_state("dy_u_sim")
        self.assertEqual(sim_state["messages"][-1]["role"], "human")
        self.assertIn("已收到您的预约", sim_state["messages"][-1]["content"])
        # Web 客户页的“抖音私信”演示渠道（无 channel_session）不应产生外部 outbox
        web = chat.create_conversation("抖音私信")["conversation"]["id"]
        chat.handle_message(web, "小气泡多少钱？")
        self.assertEqual(len(store.list_outbox_for_conversation(web)), 0)

    def test_outbound_sanitize_and_payload(self):
        text = "**推荐方案** 请联系 138****5678，或微信号 wxid_abc123，详情 https://example.com ，手机号或微信号（二选一即可）"
        out = self.douyin.prepare_outbound_text(text)
        self.assertNotIn("**推荐方案**", out)
        self.assertNotIn("**", out.replace("138****5678", ""))
        self.assertIn("推荐方案", out)
        self.assertIn("138****5678", out)
        self.assertNotIn("wxid_abc123", out)
        self.assertNotIn("http", out)
        self.assertNotIn("微信号", out)
        long_text = self.douyin.prepare_outbound_text("很长的内容" * 400)
        self.assertLessEqual(len(long_text), 1000)
        self.assertTrue(long_text.endswith("…"))
        entry = {"to_user_id": "u1", "conversation_ref": "conv1", "reply_msg_id": "msg1", "text": "您好"}
        payload = self.douyin.build_send_payload(entry)
        self.assertEqual(payload["to_user_id"], "u1")
        self.assertEqual(payload["conversation_id"], "conv1")
        self.assertEqual(payload["msg_id"], "msg1")
        self.assertEqual(payload["scene"], "im_reply_msg")
        self.assertEqual(payload["message_type"], "text")
        self.assertEqual(payload["content"], {"text": "您好"})
        config.DOUYIN_SEND_CONTENT_MODE = "string"
        payload2 = self.douyin.build_send_payload(entry)
        self.assertIsInstance(payload2["content"], str)
        self.assertEqual(json.loads(payload2["content"]), {"text": "您好"})

    def test_live_send_via_mocked_http(self):
        config.DOUYIN_MODE = "live"
        config.DOUYIN_ACCESS_TOKEN = "token_test"
        config.DOUYIN_OPEN_ID = "open_store"
        config.DOUYIN_CLIENT_SECRET = "secret_test"
        config.DOUYIN_SEND_CONTENT_MODE = "object"
        cid = store.create_conversation("抖音私信")
        oid = store.create_outbox_entry("抖音私信", cid, "dy_customer", "conv_123", "in_msg_456", "您好，这是测试回复")
        captured = {}

        class FakeResp:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({"data": {"error_code": 0, "description": "", "msg_id": "ext_msg_789"}}).encode("utf-8")

        def fake_urlopen(req, timeout=15):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeResp()

        orig = self.douyin.urllib.request.urlopen
        self.douyin.urllib.request.urlopen = fake_urlopen
        try:
            self.douyin.send_outbox_entry(oid)
        finally:
            self.douyin.urllib.request.urlopen = orig
        row = store.get_outbox_entry(oid)
        self.assertEqual(row["status"], "sent")
        self.assertEqual(row["external_message_id"], "ext_msg_789")
        self.assertIn("/im/send/msg/", captured["url"])
        self.assertIn("open_id=open_store", captured["url"])
        self.assertEqual(captured["headers"].get("access-token"), "token_test")
        self.assertEqual(captured["body"]["to_user_id"], "dy_customer")
        self.assertEqual(captured["body"]["conversation_id"], "conv_123")
        self.assertEqual(captured["body"]["msg_id"], "in_msg_456")
        self.assertEqual(captured["body"]["scene"], "im_reply_msg")
        self.assertEqual(captured["body"]["content"], {"text": "您好，这是测试回复"})
        # 缺少 live 配置时不发网络请求，outbox 标记失败
        config.DOUYIN_ACCESS_TOKEN = ""
        oid2 = store.create_outbox_entry("抖音私信", cid, "dy_customer", "conv_123", "in_msg_456", "第二条")
        self.douyin.send_outbox_entry(oid2)
        row2 = store.get_outbox_entry(oid2)
        self.assertEqual(row2["status"], "failed")
        self.assertIn("DOUYIN_ACCESS_TOKEN", row2["error"])

    def test_douyin_prompt_guidance_and_suggest(self):
        kb = chat.get_kb()
        conv = {"channel": "抖音私信", "intent": ""}
        system = chat._build_system_prompt(conv, {"confident": True, "chunks": []}, False, kb, False, None, real_douyin=True)
        for expect in ("【渠道适配：抖音私信】", "新客体验套餐 ¥99", "不发送任何链接、二维码、微信号", "不要输出 [[LEAD_FORM]]", "仅用于本次预约回电"):
            self.assertIn(expect, system)
        system_demo = chat._build_system_prompt(conv, {"confident": True, "chunks": []}, False, kb, False, None, real_douyin=False)
        self.assertIn("当前为演示渠道里的抖音私信场景", system_demo)
        s = chat.suggest_reply("抖音团购券能用吗？", "抖音私信")
        self.assertIn("抖音主页", s["reply"])
        self.assertIn("团购", s["reply"])
        self.assertIn("新客体验套餐", s["reply"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
