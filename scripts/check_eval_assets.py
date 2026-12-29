"""CI 冒烟：评测集/结果文件结构与冻结 holdout 校验（不调用 LLM）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"
MODES = ("raw", "generic", "rag", "kb_unguarded", "full")
REQUIRED = (
    "id", "category", "query", "turns", "must_include_groups", "forbidden_claims",
    "forbidden_patterns", "expect_handoff", "expect_recommendation", "expect_unsure",
)


def main() -> int:
    data = json.loads((EVAL_DIR / "eval_set.json").read_text(encoding="utf-8"))
    cases = data.get("cases") or []
    if len(cases) != 120:
        print(f"EVAL CHECK FAILED: eval_set 应为 120 条，实际 {len(cases)}")
        return 1
    ids = [c.get("id") for c in cases]
    if len(ids) != len(set(ids)):
        print("EVAL CHECK FAILED: eval_set 存在重复 id")
        return 1
    for c in cases:
        missing = [k for k in REQUIRED if k not in c]
        if missing:
            print(f"EVAL CHECK FAILED: {c.get('id', '?')} 缺少 {missing}")
            return 1
    for mode in MODES:
        path = EVAL_DIR / "results" / f"results_{mode}.json"
        if not path.exists():
            print(f"EVAL CHECK FAILED: 缺少 {path.name}")
            return 1
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload.get("cases") or []
        if len(rows) != 120:
            print(f"EVAL CHECK FAILED: {path.name} 应有 120 条结果，实际 {len(rows)}")
            return 1
        meta = payload.get("meta") or {}
        if meta.get("errors", 0) or meta.get("fallbacks", 0):
            print(f"EVAL CHECK FAILED: {path.name} 含错误/降级记录")
            return 1
        if meta.get("evaluated_scope") != "last_turn" and mode not in ("raw", "generic"):
            print(f"EVAL CHECK FAILED: {path.name} 缺少 evaluated_scope=last_turn")
            return 1
    if not (EVAL_DIR / "report.md").exists() or not (EVAL_DIR / "metrics.csv").exists():
        print("EVAL CHECK FAILED: 缺少 report.md / metrics.csv")
        return 1
    rc = subprocess.call([sys.executable, str(EVAL_DIR / "verify_holdout.py")], cwd=ROOT)
    if rc != 0:
        return rc
    holdout_result = EVAL_DIR / "results" / "results_full_holdout.json"
    if holdout_result.exists() and not (EVAL_DIR / "holdout_report.md").exists():
        print("EVAL CHECK FAILED: 存在 holdout 结果但缺少 holdout_report.md")
        return 1
    print("EVAL CHECK OK: 120 cases x 5 modes + frozen holdout")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
