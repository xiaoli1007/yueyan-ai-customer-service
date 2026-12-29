"""把一次额外的独立重复运行合并进 canonical 结果，用于多次运行方差统计。

用法：
  python eval/run_eval.py --mode full --tag run2
  python eval/merge_runs.py --mode full
  python eval/score_eval.py

canonical 文件仍是 eval/results/results_<mode>.json；cases 保留第一次运行，
runs 数组包含全部独立运行，meta.errors/fallbacks/usage 为合并后的汇总。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "eval" / "results"
USAGE_KEYS = (
    "calls", "successes", "failures", "retries", "prompt_tokens", "completion_tokens",
    "total_tokens", "estimated_cost", "trimmed_messages", "trimmed_tokens",
)


def run_from_payload(payload: dict, run_no: int) -> dict:
    runs = payload.get("runs") or []
    if runs:
        out = []
        for item in runs:
            out.append(item)
        return out[0] if len(out) == 1 else {"run": run_no, **out[0]}
    meta = payload.get("meta") or {}
    return {
        "run": run_no,
        "finished_at": meta.get("finished_at", ""),
        "cases": payload.get("cases") or [],
        "usage": meta.get("usage") or {},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--extra-tag", default="run2")
    args = parser.parse_args()
    base_path = RESULTS / f"results_{args.mode}.json"
    extra_path = RESULTS / f"results_{args.mode}_{args.extra_tag}.json"
    if not base_path.exists() or not extra_path.exists():
        print(f"missing: {base_path.name if not base_path.exists() else extra_path.name}")
        return 1
    base = json.loads(base_path.read_text(encoding="utf-8"))
    extra = json.loads(extra_path.read_text(encoding="utf-8"))
    for label, payload in (("base", base), ("extra", extra)):
        meta = payload.get("meta") or {}
        if meta.get("errors") or meta.get("fallbacks"):
            print(f"{label} 结果含错误/降级，拒绝合并")
            return 2
    if args.mode in ("raw", "generic") and extra.get("meta"):
        extra["meta"]["hard_trigger_enabled"] = False
        extra["meta"]["reply_validation_enabled"] = False
    runs = list(base.get("runs") or [])
    if not runs:
        runs = [run_from_payload(base, 1)]
    extra_runs = extra.get("runs") or [run_from_payload(extra, len(runs) + 1)]
    for i, item in enumerate(extra_runs):
        item = dict(item)
        item["run"] = len(runs) + 1
        runs.append(item)
    all_cases = [c for run in runs for c in run.get("cases", [])]
    usage = {}
    for key in USAGE_KEYS:
        vals = [float((run.get("usage") or {}).get(key, 0) or 0) for run in runs]
        usage[key] = round(sum(vals), 8) if key == "estimated_cost" else int(sum(vals))
    meta = base.setdefault("meta", {})
    meta.update({
        "runs": len(runs),
        "total": len(base.get("cases") or []),
        "total_attempts": len(all_cases),
        "errors": sum(1 for c in all_cases if c.get("error")),
        "fallbacks": sum(1 for c in all_cases if c.get("fallback")),
        "usage": usage,
        "finished_at": max((run.get("finished_at", "") for run in runs), default=meta.get("finished_at", "")),
    })
    if args.mode in ("raw", "generic"):
        meta["hard_trigger_enabled"] = False
        meta["reply_validation_enabled"] = False
        meta["recommendation_enabled"] = False
    if args.mode == "kb_unguarded":
        meta["hard_trigger_enabled"] = False
        meta["reply_validation_enabled"] = False
        meta["recommendation_enabled"] = False
    base["runs"] = runs
    base["cases"] = runs[0].get("cases") or base.get("cases") or []
    base_path.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"merged {args.mode}: runs={len(runs)} attempts={len(all_cases)} usage_tokens={usage['total_tokens']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
