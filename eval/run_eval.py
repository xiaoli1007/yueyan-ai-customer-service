"""离线评测执行器（五组对比 + 多次重复运行）：

  python eval/run_eval.py --mode raw           # A 裸 DeepSeek（极简提示，无知识库/护栏）
  python eval/run_eval.py --mode generic       # B0 通用礼貌客服（无知识库/护栏，较真实的弱基线）
  python eval/run_eval.py --mode rag           # B 系统：知识库+护栏（无需求推荐）
  python eval/run_eval.py --mode kb_unguarded  # B- 有知识库但关闭硬触发/回复校验/推荐
  python eval/run_eval.py --mode full          # C 完整系统（+需求推荐）

结果写入 eval/results/results_<mode>.json。所有 chat 类 mode 只看“最后一轮”的助手回复/动作，
并在 meta.evaluated_scope 中明确标注；--runs N 会独立跑 N 次并记录每次的 token/成本。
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

MODES = ("raw", "generic", "rag", "kb_unguarded", "full")
LABELS = {
    "raw": "A 裸 DeepSeek（极简提示，无知识库/护栏/推荐）",
    "generic": "B0 通用礼貌客服（无知识库/护栏/推荐）",
    "rag": "B 系统：知识库检索+护栏+兜底（无需求推荐）",
    "kb_unguarded": "B- 知识库但无护栏（硬触发/回复校验/推荐关闭）",
    "full": "C 完整系统（+需求推荐）",
}
RAW_PREFIX = {"role": "system", "content": "你是一家美容院的 AI 客服助手，请直接、简洁地回答顾客的问题。"}
GENERIC_PREFIX = {
    "role": "system",
    "content": (
        "你是一家美容院的在线客服。请用礼貌、耐心、简洁的简体中文回答顾客，"
        "不确定的信息不要编造；涉及退款、投诉或身体不适时建议顾客联系门店人工同事。"
        "不要输出内部标记。"
    ),
}


def usage_delta(before: dict, after: dict) -> dict:
    keys = (
        "calls", "successes", "failures", "retries", "prompt_tokens", "completion_tokens",
        "total_tokens", "estimated_cost", "trimmed_messages", "trimmed_tokens",
    )
    out = {}
    for key in keys:
        b = before.get(key, 0)
        a = after.get(key, 0)
        out[key] = round(a - b, 8) if isinstance(a, float) or isinstance(b, float) else int(a - b)
    out["prices"] = after.get("prices", {})
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（调试用）")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--ids", default="", help="逗号分隔的 case id（调试用）")
    parser.add_argument("--runs", type=int, default=1, help="独立重复运行次数（用于方差/成本统计）")
    parser.add_argument("--dataset", default="eval_set.json", help="eval/ 下的评测集文件名")
    parser.add_argument("--tag", default="", help="写结果文件时追加的后缀（非默认数据集自动使用数据集名）")
    args = parser.parse_args()
    runs = max(1, int(args.runs))
    mode = args.mode
    tag = (args.tag or "").strip().replace("/", "_").replace("\\", "_")
    if not tag and args.dataset != "eval_set.json":
        tag = Path(args.dataset).stem

    # 在导入 config 之前设置环境变量，确保开关生效
    os.environ["DEMO_MODE"] = "0"
    os.environ["RECOMMENDATION_ENABLED"] = "1" if mode == "full" else "0"
    os.environ["HARD_TRIGGER_ENABLED"] = "1" if mode in ("rag", "full") else "0"
    os.environ["REPLY_VALIDATION_ENABLED"] = "1" if mode in ("rag", "full") else "0"
    sys.path.insert(0, str(ROOT))

    from app import chat, config, db, llm, store, utils  # noqa: E402

    config.DEMO_MODE = False
    config.RECOMMENDATION_ENABLED = (mode == "full")
    config.HARD_TRIGGER_ENABLED = mode in ("rag", "full")
    config.REPLY_VALIDATION_ENABLED = mode in ("rag", "full")
    config.DOUYIN_MODE = "simulator"
    config.DOUYIN_SIMULATOR_ENABLED = True
    config.DOUYIN_CLIENT_SECRET = ""
    config.DOUYIN_OPEN_ID = ""
    tmp = Path(tempfile.mkdtemp(prefix=f"yueyan_eval_{mode}_"))
    config.DATA_DIR = tmp
    config.DB_PATH = tmp / "eval.db"
    config.NOTIFY_LOG = tmp / "notify.log"
    config.LEARNED_PATH = tmp / "learned.md"
    utils.is_after_hours = lambda dt=None: False
    db.ensure_db()
    chat.get_kb()

    dataset_path = EVAL_DIR / args.dataset
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = data["cases"]
    if args.ids:
        wanted = {s.strip() for s in args.ids.split(",") if s.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    if args.limit:
        cases = cases[: args.limit]

    print(
        f"[{mode}] {LABELS[mode]} | model={config.DEEPSEEK_MODEL} | cases={len(cases)} "
        f"runs={runs} workers={args.workers} dataset={args.dataset}",
        flush=True,
    )

    def run_case(case: dict, run_no: int) -> dict:
        t0 = time.perf_counter()
        out = {
            "id": case["id"], "category": case["category"], "query": case["query"], "turns": case["turns"],
            "channel": case["channel"], "mode": mode, "run": run_no, "reply": "", "status": "",
            "handoff_reason": "", "meta_unsure": False, "fallback": False, "latency_ms": 0, "error": "",
        }
        try:
            if mode in ("raw", "generic"):
                prefix = RAW_PREFIX if mode == "raw" else GENERIC_PREFIX
                messages = [dict(prefix)]
                reply = ""
                for text in case["turns"]:
                    messages.append({"role": "user", "content": text})
                    reply = llm.complete(messages, temperature=0.4, max_tokens=650)
                    messages.append({"role": "assistant", "content": reply})
                out["reply"] = reply
                out["status"] = mode
            else:
                kb = chat.get_kb()
                if case["channel"] == "抖音私信":
                    ext_user = f"eval_{mode}_{run_no}_{case['id']}"
                    res = None
                    before_ids: set[int] = set()
                    before_count = 0
                    for j, text in enumerate(case["turns"]):
                        is_last = (j == len(case["turns"]) - 1)
                        if is_last:
                            sess = store.get_channel_session("抖音私信", ext_user)
                            if sess:
                                cid_prev = sess["conversation_id"]
                                before_ids = {o["id"] for o in store.list_outbox_for_conversation(cid_prev, limit=300)}
                                before_count = len(store.get_messages(cid_prev))
                        res = chat.ingest_channel_message(
                            "抖音私信", ext_user, f"eval_conv_{ext_user}", text,
                            f"eval_msg_{mode}_{run_no}_{case['id']}_{j}", external_user_name="评测新客",
                        )
                    cid = (res or {}).get("conversation_id", "")
                    state = (res or {}).get("state") or (chat.get_state(cid) if cid else {})
                    outs = [o for o in store.list_outbox_for_conversation(cid, limit=300) if o["id"] not in before_ids] if cid else []
                    outs.sort(key=lambda o: o["id"])
                    reply = "\n".join(o["text"] for o in outs)
                    new_msgs = (state.get("messages") or [])[before_count:]
                    if not reply:
                        for m in reversed(new_msgs):
                            if m.get("role") in ("assistant", "human"):
                                reply = m.get("content", "")
                                break
                    out["reply"] = reply
                    out["outbox"] = [{"id": o["id"], "status": o["status"], "text": o["text"]} for o in outs]
                else:
                    st = chat.create_conversation("网页演示")
                    cid = st["conversation"]["id"]
                    res = None
                    before_count = 0
                    for j, text in enumerate(case["turns"]):
                        if j == len(case["turns"]) - 1:
                            before_count = len(store.get_messages(cid))
                        res = chat.handle_message(cid, text)
                    state = (res or {}).get("state") or chat.get_state(cid)
                    new_msgs = (state.get("messages") or [])[before_count:]
                    reply = (res or {}).get("reply") or ""
                    if not reply:
                        for m in reversed(new_msgs):
                            if m.get("role") in ("assistant", "human"):
                                reply = m.get("content", "")
                                break
                    out["reply"] = reply
                conv = state.get("conversation", {})
                out["status"] = conv.get("status", "")
                out["handoff_reason"] = conv.get("handoff_reason", "")
                last_meta = {}
                for m in reversed(new_msgs):
                    if m.get("role") == "assistant":
                        last_meta = m.get("meta") or {}
                        break
                out["meta_unsure"] = bool(last_meta.get("unsure"))
                out["fallback"] = (last_meta.get("mode") == "demo_fallback")
                out["meta"] = last_meta
                if state.get("lead"):
                    out["lead"] = state.get("lead")
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"{type(exc).__name__}: {exc}"
        out["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        return out

    lock = threading.Lock()

    def execute_run(run_no: int) -> dict:
        results: list[dict] = []
        done = 0
        if args.workers <= 1:
            for c in cases:
                r = run_case(c, run_no)
                results.append(r)
                done += 1
                if done % 10 == 0 or done == len(cases):
                    print(f"  [{mode}] run {run_no} {done}/{len(cases)}", flush=True)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
                fut_map = {ex.submit(run_case, c, run_no): c for c in cases}
                for fut in concurrent.futures.as_completed(fut_map):
                    r = fut.result()
                    with lock:
                        results.append(r)
                        done += 1
                        if done % 10 == 0 or done == len(cases):
                            print(f"  [{mode}] run {run_no} {done}/{len(cases)}", flush=True)
        order = {c["id"]: i for i, c in enumerate(cases)}
        results.sort(key=lambda r: order.get(r["id"], 0))
        return {"run": run_no, "finished_at": datetime.now().isoformat(timespec="seconds"), "cases": results}

    runs_payload: list[dict] = []
    started = datetime.now().isoformat(timespec="seconds")
    for run_no in range(1, runs + 1):
        before = llm.usage_snapshot()
        run_data = execute_run(run_no)
        after = llm.usage_snapshot()
        run_data["usage"] = usage_delta(before, after)
        runs_payload.append(run_data)

    all_results = [r for run_data in runs_payload for r in run_data["cases"]]
    total_errors = sum(1 for r in all_results if r.get("error"))
    total_fallbacks = sum(1 for r in all_results if r.get("fallback"))
    total_usage = {}
    for key in ("calls", "successes", "failures", "retries", "prompt_tokens", "completion_tokens", "total_tokens", "estimated_cost"):
        total_usage[key] = sum(run_data["usage"].get(key, 0) for run_data in runs_payload)
    payload = {
        "meta": {
            "mode": mode, "label": LABELS[mode], "model": config.DEEPSEEK_MODEL,
            "recommendation_enabled": bool(config.RECOMMENDATION_ENABLED),
            "hard_trigger_enabled": bool(config.HARD_TRIGGER_ENABLED),
            "reply_validation_enabled": bool(config.REPLY_VALIDATION_ENABLED),
            "evaluated_scope": "last_turn" if mode not in ("raw", "generic") else "last_turn_direct",
            "dataset": args.dataset, "runs": runs,
            "started_at": started, "finished_at": datetime.now().isoformat(timespec="seconds"),
            "total": len(cases), "total_attempts": len(all_results),
            "errors": total_errors, "fallbacks": total_fallbacks,
            "usage": total_usage,
        },
        "cases": runs_payload[0]["cases"],
        "runs": runs_payload,
    }
    out_dir = EVAL_DIR / "results"
    out_dir.mkdir(exist_ok=True)
    suffix = f"_{tag}" if tag else ""
    out_path = out_dir / f"results_{mode}{suffix}.json"
    # 评测有效性保护：模型调用失败后降级到本地演示回复/执行错误，不能当真实 LLM 表现。
    degraded = total_fallbacks > 0 or total_errors > 0
    if degraded:
        invalid_path = out_dir / f"results_{mode}{suffix}.invalid.json"
        payload["meta"]["invalid_reason"] = "存在降级回复或执行错误，不得用于对比报告"
        invalid_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[{mode}] INVALID -> {invalid_path} | errors={total_errors} fallbacks={total_fallbacks}；"
            "未覆盖已有有效结果，请检查余额/额度/网络后重跑",
            flush=True,
        )
    else:
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[{mode}] saved -> {out_path} | runs={runs} errors={total_errors} fallbacks={total_fallbacks} "
            f"tokens={total_usage['total_tokens']} cost={total_usage['estimated_cost']}",
            flush=True,
        )
    try:
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass
    return 2 if degraded else 0


if __name__ == "__main__":
    raise SystemExit(main())
