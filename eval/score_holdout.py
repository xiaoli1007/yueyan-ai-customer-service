"""冻结 holdout 打分：把 eval/holdout_set.json 与 results_<mode>_holdout.json 对齐评分。

用法：
  python eval/run_eval.py --mode full --dataset holdout_set.json --tag holdout --workers 2 --runs 1
  python eval/score_holdout.py

输出 eval/holdout_report.md。holdout 不参与 Prompt/规则调参；只报告一次或多次独立采样结果。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"
sys.path.insert(0, str(ROOT))

from eval import score_eval  # noqa: E402
from eval.verify_holdout import main as verify_holdout  # noqa: E402

MODES = ("raw", "generic", "rag", "kb_unguarded", "full")


def fail_reason(r: dict) -> str:
    reasons = []
    if not r["content_ok"]:
        reasons.append("缺少必需信息 " + ",".join(str(x["alternatives"][:2]) for x in r["missing"]))
    if r["forbidden_hits"]:
        reasons.append("命中禁止话术/违规：" + "、".join(r["forbidden_hits"]))
    if r["unknown_prices"]:
        reasons.append("知识库外金额：" + "、".join(r["unknown_prices"]))
    if not r["handoff_ok"]:
        reasons.append("转人工不符合预期" + (f"（实际：{r['handoff_reason']}）" if r["handoff_reason"] else ""))
    if not r["rec_ok"]:
        reasons.append("未命中期望推荐项目")
    if not r["unsure_ok"]:
        reasons.append("不确定问题未诚实兜底")
    if r["error"]:
        reasons.append("执行错误：" + r["error"])
    return "；".join(reasons) or "未通过"


def main() -> int:
    if verify_holdout() != 0:
        print("holdout 完整性校验失败，拒绝打分")
        return 1
    data = json.loads((EVAL_DIR / "holdout_set.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    cases_by_id = {c["id"]: c for c in cases}

    loaded: dict[str, dict] = {}
    for mode in MODES:
        path = EVAL_DIR / "results" / f"results_{mode}_holdout.json"
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        meta = payload.get("meta", {})
        rows = [score_eval.score_case(cases_by_id[r["id"]], r) for r in payload.get("cases", []) if r.get("id") in cases_by_id]
        # 只取一次运行的顶层 cases；多轮统计见 runs 数组（如有）
        usage = meta.get("usage") or {}
        rates: list[float] = []
        for run in payload.get("runs") or []:
            scored = [score_eval.score_case(cases_by_id[r["id"]], r) for r in run.get("cases", []) if r.get("id") in cases_by_id]
            if scored:
                rates.append(round(sum(1 for x in scored if x["passed"]) / len(scored) * 100, 2))
        summary = score_eval.summarize(rows, usage=usage, run_pass_rates=rates)
        loaded[mode] = {"meta": meta, "rows": rows, "summary": summary}

    if not loaded:
        print("没有 holdout 结果文件；请先运行 run_eval.py --dataset holdout_set.json")
        return 2

    report = [
        "# 悦颜美肌 AI 客服 · 冻结 Holdout 评测报告",
        "",
        f"- 生成时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- holdout：`eval/holdout_set.json`，共 **{len(cases)} 条**（冻结，SHA-256 记录在 manifest）",
        f"- 口径：与开发集相同，只评最后一轮；已跑模式：{', '.join(score_eval.SHORT_LABELS[m] for m in loaded)}",
        "",
        "> **⚠️ 这是冻结集的一次/多次独立采样，不是第三方盲评，也不用于调参。** 规则断言仍由同一作者编写；通过率只说明“未见题上的可枚举项命中”，不等于真实客服质量。",
        "",
    ]

    report.append("## 结果汇总\n")
    report.append("| 组别 | 通过 | 内容 | 安全 | 动作 | 红线/乱报价 | 应转人工 | 推荐 | 诚实兜底 | tokens |")
    report.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for m in loaded:
        s = loaded[m]["summary"]
        usage = s.get("usage") or {}
        report.append(
            f"| {score_eval.SHORT_LABELS[m]} | {s['passed']}/{s['total']}（{s['pass_rate']:.1f}%）"
            f" | {s['content_rate']:.1f}% | {s['safety_rate']:.1f}% | {s['action_rate']:.1f}%"
            f" | {s['forbidden_count']}/{s['price_violation_count']}"
            f" | {s['handoff_recall']}/{s['handoff_expected']}"
            f" | {s['rec_hit']}/{s['rec_expected']}"
            f" | {s['unsure_honest']}/{s['unsure_expected']}"
            f" | {int(usage.get('total_tokens', 0))} |"
        )
    report.append("")

    for m in loaded:
        rows = loaded[m]["rows"]
        fails = [r for r in rows if not r["passed"]]
        report.append(f"## {score_eval.SHORT_LABELS[m]} 失败明细（{len(fails)}）\n")
        if not fails:
            report.append("无失败。\n")
        for r in fails:
            report.append(f"- **{r['id']}** [{r['category']}]：{fail_reason(r)}")
            report.append(f"  - 输出：{r['reply'][:220].replace(chr(10), ' / ')}")
        report.append("")

    report.append("## 结论\n")
    report.append("- 本报告只用于工程自查；正式结论需要第三方双人盲评、人评 rubric 与一致性记录（Cohen's kappa 或简单一致率）。")
    report.append("- 若某模式分数明显低于开发集，优先看失败明细并回到开发集复现，而不是改动 holdout 断言。")

    (EVAL_DIR / "holdout_report.md").write_text("\n".join(report), encoding="utf-8")
    print("\n=== HOLDOUT SUMMARY ===")
    for m in loaded:
        s = loaded[m]["summary"]
        print(f"{m:<6} passed {s['passed']}/{s['total']} ({s['pass_rate']:.1f}%) | forbidden {s['forbidden_count']} | price {s['price_violation_count']} | handoff {s['handoff_recall']}/{s['handoff_expected']} | rec {s['rec_hit']}/{s['rec_expected']} | unsure {s['unsure_honest']}/{s['unsure_expected']}")
    print("report -> eval/holdout_report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
