"""CI 冒烟：评测集/结果文件结构、报告存在性与 CHANGELOG 声明一致性（不调用 LLM）。

规则：
- eval_set.json 必须是 120 条且字段齐全；
- 5 组 canonical results_*.json 必须存在、非空、120 条、无 errors/fallbacks、chat 模式标记 last_turn；
- eval/report.md、metrics.csv、category_pass.csv 必须存在且非空（报告缺失不再被漏报）；
- 若存在 results_*_holdout.json 则必须有 holdout_report.md；
- CHANGELOG 最新版本段里用反引号声明的产物文件必须存在且非空（只解析最新一段，避免旧版本历史文件误报）。
"""
from __future__ import annotations

import json
import re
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
ARTIFACT_EXTS = {".md", ".json", ".csv", ".py", ".js", ".html", ".yml", ".yaml", ".bat", ".toml", ".ini", ".example"}
TOP_DIRS = {"eval", "scripts", "app", "static", "tests", "docs", "research", "knowledge", ".github"}


def _nonempty(rel: str) -> bool:
    p = ROOT / rel
    return p.is_file() and p.stat().st_size > 0


def declared_artifacts() -> list[str]:
    """CHANGELOG 最新版本段里反引号包裹、看起来像仓库内产物文件的相对路径。"""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## \[[^\]]+\].*?(?=^## \[|\Z)", text, flags=re.MULTILINE | re.DOTALL)
    if not m:
        return []
    section = m.group(0)
    out: list[str] = []
    for tok in re.findall(r"`([^`\n]+)`", section):
        t = tok.strip()
        if not t:
            continue
        # 命令、接口路径、代码片段、占位符等不是仓库内文件声明，跳过。
        if any(c in t for c in (" ", "<", ">", "{", "}", "*", "$")):
            continue
        if t.startswith("/"):
            continue
        if t.split("/", 1)[0] not in TOP_DIRS:
            continue
        if Path(t).suffix.lower() not in ARTIFACT_EXTS:
            continue
        out.append(t)
    return sorted(set(out))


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
        if not path.is_file() or path.stat().st_size == 0:
            print(f"EVAL CHECK FAILED: 缺少或为空 {path.name}")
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

    for rel in ("eval/report.md", "eval/metrics.csv", "eval/category_pass.csv"):
        if not _nonempty(rel):
            print(f"EVAL CHECK FAILED: 报告缺失或为空 {rel}")
            return 1

    # CHANGELOG 最新版本段声明的产物文件必须存在且非空（修复“报告缺失不报错”）。
    for rel in declared_artifacts():
        if not _nonempty(rel):
            print(f"EVAL CHECK FAILED: CHANGELOG 声明了 {rel}，但文件不存在或为空")
            return 1

    rc = subprocess.call([sys.executable, str(EVAL_DIR / "verify_holdout.py")], cwd=ROOT)
    if rc != 0:
        return rc

    holdout_result = EVAL_DIR / "results" / "results_full_holdout.json"
    if holdout_result.exists() and not _nonempty("eval/holdout_report.md"):
        print("EVAL CHECK FAILED: 存在 holdout 结果但缺少或为空 holdout_report.md")
        return 1

    print("EVAL CHECK OK: 120 cases x 5 modes + frozen holdout + report existence")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
