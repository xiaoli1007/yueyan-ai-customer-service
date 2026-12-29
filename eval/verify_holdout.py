"""冻结 holdout 的完整性校验：文件字节 SHA-256 + 结构/唯一 ID 检查。

用法：python eval/verify_holdout.py
修改 holdout 任何字符都会导致校验失败；确需升级请更新 manifest 的版本/校验值并在 CHANGELOG 记录。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REQUIRED = (
    "id", "category", "query", "turns", "must_include_groups", "forbidden_claims",
    "forbidden_patterns", "expect_handoff", "expect_recommendation", "expect_unsure",
)


def fail(message: str) -> int:
    print(f"HOLDOUT CHECK FAILED: {message}")
    return 1


def main() -> int:
    manifest_path = EVAL_DIR / "holdout_manifest.json"
    set_path = EVAL_DIR / "holdout_set.json"
    if not manifest_path.exists() or not set_path.exists():
        return fail("缺少 holdout_set.json 或 holdout_manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = set_path.read_bytes()
    # 统一按 LF 计算，避免 Windows(CRLF) 与 GitHub Actions(LF) checkout 产生不同哈希。
    actual = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
    expected = str(manifest.get("sha256", "")).lower()
    if actual != expected:
        return fail(f"SHA-256 不一致：manifest={expected} actual={actual}（holdout 冻结后不可静默修改）")
    data = json.loads(raw.decode("utf-8"))
    cases = data.get("cases") or []
    if len(cases) != int(manifest.get("case_count", 0)):
        return fail(f"case 数量不一致：manifest={manifest.get('case_count')} actual={len(cases)}")
    if len(cases) < 20:
        return fail("holdout 样本过少（要求至少 20 条）")
    ids = [c.get("id") for c in cases]
    if len(ids) != len(set(ids)):
        return fail("holdout 存在重复 id")
    for c in cases:
        missing = [k for k in REQUIRED if k not in c]
        if missing:
            return fail(f"{c.get('id', '?')} 缺少字段 {missing}")
        if not isinstance(c.get("turns"), list) or not c["turns"]:
            return fail(f"{c.get('id', '?')} turns 必须为非空列表")
        if c.get("channel") not in ("网页演示", "抖音私信"):
            return fail(f"{c.get('id', '?')} channel 非法：{c.get('channel')}")
    print(f"HOLDOUT OK: {len(cases)} cases, version={manifest.get('version')}, sha256={actual} (CRLF normalized to LF)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
