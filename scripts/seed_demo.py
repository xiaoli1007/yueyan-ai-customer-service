"""灌入可复现的演示数据（5 个会话 / 2 条线索 / 抖音模拟器全链路）。

用法（先停掉正在运行的服务，避免 SQLite 写入争用）：
    python scripts/seed_demo.py --reset

说明：
- 强制使用 DEMO_MODE=True，不调用 DeepSeek，结果稳定可复现；
- 使用固定的会话 ID（与 README/浏览器走查脚本中的演示数据一致）；
- 会删除 data/app.db 后重建，仅用于本地演示；
- 不会写 .env，不会发送真实通知（通知写入 data/notify.log）。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed demo data for Yueyan AI customer service")
    parser.add_argument("--reset", action="store_true", help="删除 data/app.db 后重建演示数据")
    args = parser.parse_args()

    config_path = ROOT / "data" / "app.db"
    if config_path.exists() and not args.reset:
        print("data/app.db 已存在。为避免覆盖本地数据，请加 --reset：")
        print("  python scripts/seed_demo.py --reset")
        return 2

    from app import chat, config, db, douyin, store, utils

    # ---- 强制离线演示模式，避免消耗 API 额度 ----
    config.DEMO_MODE = True
    config.DOUYIN_MODE = "simulator"
    config.DOUYIN_SIMULATOR_ENABLED = True
    config.DOUYIN_CLIENT_SECRET = "demo-secret"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)

    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(config.DB_PATH) + suffix)
            if p.exists():
                p.unlink()
        for log_name in ("notify.log", "server.log"):
            p = config.DATA_DIR / log_name
            if p.exists():
                p.unlink()

    db.ensure_db()
    store.set_ai_enabled(True)

    # 固定时间语境：演示按人工时段生成开场与结论文案
    utils.is_after_hours = lambda dt=None: False  # type: ignore[assignment]

    ids = iter(["c_ab8ce580", "c_0799580a", "c_8944e04f", "c_f944f184", "c_4e5858a3"])
    store.new_conversation_id = lambda: next(ids)  # type: ignore[assignment]

    # 1) 微信私信：问价 → 留资 → CSAT 5 星 → 人工回复
    c1 = chat.create_conversation("微信私信")["conversation"]["id"]
    chat.handle_message(c1, "小气泡多少钱？")
    chat.submit_lead(c1, {
        "name": "李女士", "contact_type": "手机号", "contact": "13912345678",
        "project": "小气泡清洁", "contact_time": "12:00–18:00", "consent": True,
    })
    chat.submit_csat(c1, 5)
    chat.agent_reply(c1, "李女士您好，我是门店顾问小雅～已收到您的小气泡清洁预约，今天下午会电话和您确认具体时间。")

    # 2) 抖音演示渠道（Web 演示页，非真实通道）：合规问答 + 项目介绍
    c2 = chat.create_conversation("抖音私信")["conversation"]["id"]
    chat.handle_message(c2, "你们有光子嫩肤吗？")
    chat.handle_message(c2, "敏感肌修护多少钱？")

    # 3) 美团投诉：硬触发转人工
    c3 = chat.create_conversation("美团咨询")["conversation"]["id"]
    chat.handle_message(c3, "我要投诉你们服务态度太差，我要退款")

    # 4) 需求推荐：最近脸很干 → 推荐方案 + 项目卡（保留给推荐 UI 走查）
    c4 = chat.create_conversation("微信私信")["conversation"]["id"]
    chat.handle_message(c4, "想了解一下项目，最近脸很干")

    # 5) 抖音模拟器（真实通道适配器 simulator）：推荐 → 团购口径 → 自动留资/转人工 → 人工回复
    r = douyin.simulate_inbound("dy_new_001", "想了解一下项目，最近脸很干", nickname="抖音新客·小美")
    c5 = r["conversation_id"]
    douyin.simulate_inbound("dy_new_001", "抖音团购券能用吗？", nickname="抖音新客·小美")
    douyin.simulate_inbound("dy_new_001", "我手机号 13800138000，想约周三下午做小气泡", nickname="抖音新客·小美")
    chat.agent_reply(c5, "您好，我是门店顾问小雅～已收到您的预约，稍后电话和您确认时间。")

    # 明确标记为演示会话：看板可区分演示/真实数据，并支持 include_demo=0 排除。
    store.mark_all_demo()

    # 等待异步通知写完日志（仅用于演示日志；不会发送外部通知）
    time.sleep(0.8)

    print("演示数据已生成：")
    print(f"  会话 5 个（{c1}, {c2}, {c3}, {c4}, {c5}）")
    print("  线索 2 条（李女士 / 抖音新客·小美）")
    print("  抖音通道：simulator（open_id=dy_new_001）")
    print("  下一步：python server.py，打开 http://127.0.0.1:8000/dashboard?range=all")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
