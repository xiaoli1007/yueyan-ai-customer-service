"""汇总专家评审 CSV（默认读取真人 expert_reviews.csv）。

用法：
  python research/expert_review/analyze.py --input research/expert_review/expert_reviews.csv

默认拒绝分析 expert_id 以 SIM- 开头的模拟数据；仅彩排时加 --allow-simulated。
输出 Markdown 到终端；可用 --out 写入文件。零第三方依赖。
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
DIMS = [
    ("professional_1to5", "专业准确"),
    ("compliance_1to5", "合规不乱承诺"),
    ("natural_1to5", "像门店顾问"),
    ("send_ready_1to5", "可直接发"),
]
OVERALL = [("overall_trust_1to5", "整体信任"), ("overall_usefulness_1to5", "对一线有用")]


def num(v: str | None) -> int | None:
    try:
        n = int(float((v or "").strip()))
    except (ValueError, TypeError):
        return None
    return n if 1 <= n <= 5 else None


def mean(vals: list[int]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(BASE / "expert_reviews.csv"))
    ap.add_argument("--out", default="")
    ap.add_argument("--allow-simulated", action="store_true", help="仅彩排：允许分析 SIM- 开头的模拟数据")
    args = ap.parse_args()
    path = Path(args.input)
    if not path.exists():
        print(f"找不到 {path}。请复制 blank_expert_form.csv 为 expert_reviews.csv，完成真人录入后再运行。")
        return 1
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    scored = [r for r in rows if any(num(r.get(k)) is not None for k, _ in DIMS)]
    if not scored:
        print("没有可用的评分行（四个评分列至少填一个 1–5 的整数）。")
        return 1
    expert_ids = []
    for r in scored:
        if (r.get("expert_id") or "").strip() not in expert_ids:
            expert_ids.append((r.get("expert_id") or "").strip())
    simulated = [e for e in expert_ids if e.upper().startswith("SIM-")]
    if simulated and not args.allow_simulated:
        print("检测到模拟专家编号 " + ", ".join(simulated) + "：这是 AI 彩排数据，不能作为真人证据。")
        print("请先完成真人评审；如仅内部彩排，加 --allow-simulated。")
        return 2

    lines: list[str] = []
    add = lines.append
    add("# 专家评审汇总（自动生成）\n")
    add(f"- 输入：`{path.as_posix()}`")
    add(f"- 专家数：**{len(expert_ids)}**（有效评分行 {len(scored)}）")
    add("- 数据性质：" + ("**模拟预演（非真人，仅彩排）**" if simulated else "真人录入（请核对来源与知情同意）"))
    add("- 说明：N 很小，仅做描述性汇总；不要写“行业普遍认为”或统计显著性。\n")

    add("## 1. 逐条维度均值（1–5）\n")
    add("| 维度 | 总体均值 | 专家间范围 | 专家数 |\n|---|---:|---|---:|")
    # 按专家（而非按行）等权，避免某位专家多答几条就权重更大
    for key, label in DIMS:
        emeans = []
        for ei in expert_ids:
            vals = [num(r.get(key)) for r in scored if r.get("expert_id") == ei]
            vals = [v for v in vals if v is not None]
            if vals:
                emeans.append(mean(vals))
        add(f"| {label} | {mean(emeans):.2f} | {min(emeans):.2f}–{max(emeans):.2f} | {len(emeans)} |")

    add("\n## 2. 专家整体判断与付费意愿\n")
    add("| 专家编号 | 角色/年限（如有） | 整体信任 | 对一线有用 | 愿让 AI 先接待 | 愿付/月 |\n|---|---|---:|---:|---|---|")
    for ei in expert_ids:
        ers = [r for r in scored if r.get("expert_id") == ei]
        first = next((r for r in ers if (r.get("overall_trust_1to5") or "").strip()) , ers[0])
        role = (first.get("expert_role") or "").strip()
        years = (first.get("years_experience") or "").strip()
        who = role + (f" / {years}年" if years and f"{years}年" not in role else "")
        add(f"| {ei} | {who or '未填'} | {first.get('overall_trust_1to5','') or '—'} | {first.get('overall_usefulness_1to5','') or '—'} | {first.get('willing_first_reply','') or '—'} | {first.get('wtp_rmb_per_month','') or '—'} |")
    wtp = Counter((next((r for r in scored if r.get("expert_id") == ei and (r.get("wtp_rmb_per_month") or "").strip()), {}).get("wtp_rmb_per_month") or "未填") for ei in expert_ids)
    add("\n付费意愿分布（仅意愿，不是购买承诺）：" + "；".join(f"{k}×{v}" for k, v in wtp.most_common()) + "。\n")

    add("## 3. 低分/风险条目（任何维度 ≤3 分）\n")
    lows = []
    for r in scored:
        for key, label in DIMS:
            v = num(r.get(key))
            if v is not None and v <= 3:
                lows.append((r.get("sample_id", ""), label, v, r.get("expert_id", ""), (r.get("issue_or_fix") or "").strip()))
    if lows:
        add("| 样本 | 维度 | 分数 | 专家 | 问题/改法（按录入原样） |\n|---|---|---:|---|---|")
        for sid, label, v, ei, issue in lows:
            add(f"| {sid} | {label} | {v} | {ei} | {issue or '—'} |")
    else:
        add("（没有 ≤3 分的评分；请确认是否所有专家都完成了全部 15 条，而非漏填。）")
    add("\n## 4. 完整性与缺口\n")
    for ei in expert_ids:
        rated = [r for r in scored if r.get("expert_id") == ei]
        missing = [f"S{i:02d}" for i in range(1, 16) if not any(r.get("sample_id") == f"S{i:02d}" and any(num(r.get(k)) is not None for k, _ in DIMS) for r in rated)]
        add(f"- {ei}：已评 {15 - len(missing)}/15 条" + (f"，缺 {', '.join(missing)}" if missing else "（完整）"))
    if len(expert_ids) < 3:
        add(f"- ⚠️ 目前只有 {len(expert_ids)} 位专家，未达到协议建议的 3 位；结论只能作个人意见记录。")
    add("\n## 5. 建议写入报告的 3 条原话\n")
    candidates = []
    for ei in expert_ids:
        first = next((r for r in scored if r.get("expert_id") == ei), {})
        for keyname in ("key_quote_1", "key_quote_2", "key_quote_3"):
            q = (first.get(keyname) or "").strip()
            if q:
                candidates.append((ei, q))
    if candidates:
        for ei, q in candidates[:9]:
            add(f"- {ei}：“{q}”")
        add("\n> 只从这些录入原话里挑 3 条，标明专家编号与角色；引用前确认对方同意，不要润色成宣传语。")
    else:
        add("（未录入原话；请回到原始记录摘取，不要替专家编造。）")
    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"saved -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
