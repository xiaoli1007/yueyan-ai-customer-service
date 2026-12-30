#!/usr/bin/env python
"""悦颜美肌·皮肤管理 AI 智能客服 —— 启动入口。

用法（在项目目录下）：
    python server.py
默认监听 http://127.0.0.1:8000 。仅依赖 Python 3.11+ 标准库。
"""
from __future__ import annotations

import logging
import sys

import argparse

from app import __version__, api, auth, chat, config, db, llm, notify
from app.knowledge import KnowledgeBase


def _setup_logging() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    file_handler = logging.FileHandler(config.SERVER_LOG, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    root.addHandler(stream_handler)
    # 轮询请求不记日志，避免刷屏
    logging.getLogger("yueyan.http").setLevel(logging.WARNING)


def main() -> int:
    parser = argparse.ArgumentParser(description=f"悦颜美肌 AI 智能客服 v{__version__}")
    parser.add_argument("--host", default=config.HOST, help="监听地址，默认读取 .env 的 HOST")
    parser.add_argument("--port", type=int, default=config.PORT, help="监听端口，默认读取 .env 的 PORT")
    parser.add_argument("--demo", action="store_true", help="强制使用本地演示模式，不调用 DeepSeek")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    if args.demo:
        config.DEMO_MODE = True

    _setup_logging()
    log = logging.getLogger("yueyan")

    try:
        auth.validate_security_config()
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        db.ensure_db()
        kb = chat.get_kb()
    except Exception:  # noqa: BLE001
        log.exception("初始化失败，请检查 knowledge/ 与 data/ 目录")
        return 1

    try:
        httpd = api.make_server(args.host, args.port)
    except OSError as exc:
        print(f"[启动失败] 无法监听 {args.host}:{args.port}：{exc}")
        print("可能端口被占用，可修改 .env 中的 PORT，或用 python server.py --port 8010 重试。")
        return 1

    mode = llm.get_mode()
    channels = notify.configured_channels()
    base = f"http://{args.host if args.host != '0.0.0.0' else '127.0.0.1'}:{args.port}"
    print("")
    print("  ┌─────────────────────────────────────────────────────────────┐")
    print(f"  │        悦颜美肌·皮肤管理  AI 智能客服 v{__version__} 已启动             │")
    print("  └─────────────────────────────────────────────────────────────┘")
    print(f"  客户对话页 : {base}/")
    print(f"  坐席工作台 : {base}/agent")
    print(f"  数据看板   : {base}/dashboard")
    print("")
    print(f"  模型       : {'DeepSeek · ' + config.DEEPSEEK_MODEL if mode == 'deepseek' else '本地演示模式（未调用 DeepSeek）'}")
    print(f"  通知通道   : {'、'.join(channels) if channels else '日志兜底（data/notify.log）'}")
    print(f"  知识库     : {len(kb.projects)} 个项目 / {len(kb.chunks)} 个检索片段")
    print(f"  数据文件   : data/app.db（SQLite）")
    print("  按 Ctrl+C 停止服务")
    print("")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务…")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
