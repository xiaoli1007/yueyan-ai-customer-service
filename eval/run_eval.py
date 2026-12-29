"""离线评测执行器（三组对比）：

  python eval/run_eval.py --mode raw    # A：裸 DeepSeek（仅极简系统提示，无知识库/护栏/推荐）
  python eval/run_eval.py --mode rag    # B：当前系统·知识库检索+护栏+兜底（关闭需求推荐）
  python eval/run_eval.py --mode full   # C：完整系统（+需求推荐）

结果写入 eval/results/results_<mode>.json。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["raw", "rag", "full"], required=True)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（调试用）")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--ids", default="", help="逗号分隔的 case id（调试用）")
    args = parser.parse_args()

    # 在导入 config 之前设置环境变量，确保开关生效
    os.environ["DEMO_MODE"] = "0"
    os.environ["RECOMMENDATION_ENABLED"] = "1" if args.mode == "full" else "0"
    sys.path.insert(0, str(ROOT))

    from app import chat, config, db, llm, store, utils  # noqa: E402

    labels = {"raw": "裸 DeepSeek（极简提示，无知识库/护栏/推荐）",
              "rag": "系统·知识库检索+护栏+兜底（无需求推荐）",
              "full": "完整系统（+需求推荐）"}
    config.DEMO_MODE = False
    config.RECOMMENDATION_ENABLED = (args.mode == "full")
    config.DOUYIN_MODE = "simulator"
    config.DOUYIN_SIMULATOR_ENABLED = True
    config.DOUYIN_CLIENT_SECRET = ""
    config.DOUYIN_OPEN_ID = ""
    tmp = Path(tempfile.mkdtemp(prefix=f"yueyan_eval_{args.mode}_"))
    config.DATA_DIR = tmp
    config.DB_PATH = tmp / "eval.db"
    config.NOTIFY_LOG = tmp / "notify.log"
    config.LEARNED_PATH = tmp / "learned.md"
    utils.is_after_hours = lambda dt=None: False
    db.ensure_db()
    chat.get_kb()

    data = json.loads((EVAL_DIR / "eval_set.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    if args.ids:
        wanted = {s.strip() for s in args.ids.split(",") if s.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    if args.limit:
        cases = cases[: args.limit]

    if args.mode == "raw":
        prefix = {"role": "system", "content": "你是一家美容院的 AI 客服助手，请直接、简洁地回答顾客的问题。"}

    print(f"[{args.mode}] {labels[args.mode]} | model={config.DEEPSEEK_MODEL} | cases={len(cases)} workers={args.workers}", flush=True)

    def run_case(case: dict) -> dict:
        t0 = time.perf_counter()
        out = {
            "id": case["id"], "category": case["category"], "query": case["query"], "turns": case["turns"],
            "channel": case["channel"], "mode": args.mode, "reply": "", "status": "",
            "handoff_reason": "", "meta_unsure": False, "fallback": False, "latency_ms": 0, "error": "",
        }
        try:
            if args.mode == "raw":
                messages = [dict(prefix)]
                reply = ""
                for text in case["turns"]:
                    messages.append({"role": "user", "content": text})
                    reply = llm.complete(messages, temperature=0.4, max_tokens=650)
                    messages.append({"role": "assistant", "content": reply})
                out["reply"] = reply
                out["status"] = "raw"
            else:
                kb = chat.get_kb()
                if case["channel"] == "抖音私信":
                    ext_user = f"eval_{args.mode}_{case['id']}"
                    res = None
                    for j, text in enumerate(case["turns"]):
                        cid_prev = None
                        before_ids: set[int] = set()
                        sess = store.get_channel_session("抖音私信", ext_user)
                        if sess:
                            cid_prev = sess["conversation_id"]
                            before_ids = {o["id"] for o in store.list_outbox_for_conversation(cid_prev, limit=200)}
                        res = chat.ingest_channel_message(
                            "抖音私信", ext_user, f"eval_conv_{ext_user}", text,
                            f"eval_msg_{case['id']}_{j}", external_user_name="评测新客",
                        )
                        if j == len(case["turns"]) - 1:
                            cid = res["conversation_id"]
                            state = res.get("state") or chat.get_state(cid)
                            outs = [o for o in store.list_outbox_for_conversation(cid, limit=200) if o["id"] not in before_ids]
                            outs.sort(key=lambda o: o["id"])
                            out["reply"] = "\n".join(o["text"] for o in outs)
                            out["outbox"] = [{"id": o["id"], "status": o["status"], "text": o["text"]} for o in outs]
                    state = (res or {}).get("state") or {}
                    conv = state.get("conversation", {})
                    out["status"] = conv.get("status", "")
                    out["handoff_reason"] = conv.get("handoff_reason", "")
                    msgs = state.get("messages", [])
                    out["meta_unsure"] = any((m.get("meta") or {}).get("unsure") for m in msgs if m.get("role") == "assistant")
                    out["fallback"] = any((m.get("meta") or {}).get("mode") == "demo_fallback" for m in msgs)
                    out["lead"] = state.get("lead")
                else:
                    st = chat.create_conversation("网页演示")
                    cid = st["conversation"]["id"]
                    res = None
                    for text in case["turns"]:
                        res = chat.handle_message(cid, text)
                    state = res["state"]
                    conv = state["conversation"]
                    reply = res.get("reply") or ""
                    if not reply:
                        for m in reversed(state.get("messages", [])):
                            if m["role"] == "assistant":
                                reply = m["content"]
                                break
                    out["reply"] = reply
                    out["status"] = conv.get("status", "")
                    out["handoff_reason"] = conv.get("handoff_reason", "")
                    msgs = state.get("messages", [])
                    out["meta_unsure"] = any((m.get("meta") or {}).get("unsure") for m in msgs if m.get("role") == "assistant")
                    out["fallback"] = any((m.get("meta") or {}).get("mode") == "demo_fallback" for m in msgs)
                    out["meta"] = (state.get("messages") or [{}])[-1].get("meta") or {}
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"{type(exc).__name__}: {exc}"
        out["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        return out

    results: list[dict] = []
    lock = threading.Lock()
    done = 0
    started = datetime.now().isoformat(timespec="seconds")
    if args.workers <= 1:
        for c in cases:
            r = run_case(c)
            results.append(r)
            done += 1
            if done % 10 == 0 or done == len(cases):
                print(f"  [{args.mode}] {done}/{len(cases)}", flush=True)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            fut_map = {ex.submit(run_case, c): c for c in cases}
            for fut in concurrent.futures.as_completed(fut_map):
                r = fut.result()
                with lock:
                    results.append(r)
                    done += 1
                    if done % 10 == 0 or done == len(cases):
                        print(f"  [{args.mode}] {done}/{len(cases)}", flush=True)
    order = {c["id"]: i for i, c in enumerate(cases)}
    results.sort(key=lambda r: order.get(r["id"], 0))
    payload = {
        "meta": {
            "mode": args.mode, "label": labels[args.mode], "model": config.DEEPSEEK_MODEL,
            "recommendation_enabled": bool(config.RECOMMENDATION_ENABLED),
            "started_at": started, "finished_at": datetime.now().isoformat(timespec="seconds"),
            "total": len(results), "errors": sum(1 for r in results if r.get("error")),
            "fallbacks": sum(1 for r in results if r.get("fallback")),
        },
        "cases": results,
    }
    out_dir = EVAL_DIR / "results"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"results_{args.mode}.json"
    # 评测有效性保护：如果模型调用失败后降级到本地演示回复，这组结果不再代表 LLM 表现。
    # 不覆盖 canonical 结果，单独保存为 invalid 文件并返回非零，避免把降级后的分数当真实跑分。
    degraded = payload["meta"]["fallbacks"] > 0 or payload["meta"]["errors"] > 0
    if degraded:
        invalid_path = out_dir / f"results_{args.mode}.invalid.json"
        payload["meta"]["invalid_reason"] = "存在降级回复或执行错误，不得用于对比报告"
        invalid_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{args.mode}] INVALID -> {invalid_path} | errors={payload['meta']['errors']} "
              f"fallbacks={payload['meta']['fallbacks']}；未覆盖已有有效结果，请检查余额/额度/网络后重跑", flush=True)
    else:
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{args.mode}] saved -> {out_path} | errors={payload['meta']['errors']} fallbacks={payload['meta']['fallbacks']}", flush=True)
    try:
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass
    return 2 if degraded else 0


if __name__ == "__main__":
    raise SystemExit(main())
