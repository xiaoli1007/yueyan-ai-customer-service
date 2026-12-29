"""汇总消费者可用性测试 CSV（默认读取真人 usability_sessions.csv）。

用法：
  python research/usability/analyze.py --input research/usability/usability_sessions.csv

默认拒绝分析 participant_id 以 SIM- 开头的模拟数据；仅彩排时加 --allow-simulated。
输出 Markdown 到终端；可用 --out 写入文件。零第三方依赖。
"""
from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path

BASE = Path(__file__).resolve().parent
TASKS = [("T1", "T1 问价（小气泡）"), ("T2", "T2 需求推荐（脸干）"), ("T3", "T3 抖音团购券"), ("T4", "T4 留手机号/转人工（可选）")]
RATINGS = [("trust", "信任"), ("helpful", "有帮助"), ("pushiness", "推销感（越低越好）"), ("leave_phone", "愿留真实手机号"), ("visit_intent", "愿到店试 ¥99"), ("recommend", "愿推荐朋友")]
POSITIVE = {"trust", "helpful", "leave_phone", "visit_intent", "recommend"}


def num(v: str | None) -> float | None:
    try:
        x = float((v or "").strip())
    except (ValueError, TypeError):
        return None
    return x


def ms(v: list[float]) -> str:
    if not v:
        return "—"
    return f"{statistics.mean(v):.1f}（范围 {min(v):.0f}–{max(v):.0f}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(BASE / "usability_sessions.csv"))
    ap.add_argument("--out", default="")
    ap.add_argument("--allow-simulated", action="store_true", help="仅彩排：允许分析 SIM- 开头的模拟数据")
    args = ap.parse_args()
    path = Path(args.input)
    if not path.exists():
        print(f"找不到 {path}。请复制 blank_sessions.csv 为 usability_sessions.csv，完成真人录入后再运行。")
        return 1
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if any((v or "").strip() for k, v in r.items() if k != "participant_id")]
    if not rows:
        print("没有已填写的参与者行（只有编号不算完成）。")
        return 1
    sim = [r.get("participant_id", "") for r in rows if (r.get("participant_id") or "").upper().startswith("SIM-")]
    if sim and not args.allow_simulated:
        print("检测到模拟参与者编号 " + ", ".join(sim[:6]) + "：这是 AI 彩排数据，不能作为真人证据。")
        print("请先完成真人测试；如仅内部彩排，加 --allow-simulated。")
        return 2
    n = len(rows)
    lines: list[str] = []
    add = lines.append
    add("# 可用性测试汇总（自动生成）\n")
    add(f"- 输入：`{path.as_posix()}`")
    add(f"- 参与者：**{n} 位**")
    add("- 数据性质：" + ("**模拟预演（非真人，仅彩排）**" if sim else "真人录入（请核对知情同意与匿名化）"))
    add("- 说明：小样本形成性研究，仅做描述性统计；不能写“转化率提升”、显著性或代表全部目标客群。\n")

    add("## 1. 任务完成率与用时\n")
    add("| 任务 | 完成人数/已尝试 | 完成率（对全部参与者） | 完成者平均用时（秒，范围） |\n|---|---:|---:|---|")
    for tid, label in TASKS:
        done = [r for r in rows if (r.get(f"{tid}_done") or "").strip() == "1"]
        missing = [r for r in rows if not (r.get(f"{tid}_done") or "").strip()]
        attempted = n - len(missing)
        secs = [num(r.get(f"{tid}_seconds")) for r in done]
        secs = [x for x in secs if x is not None]
        rate = f"{len(done)}/{n} ({len(done)/n*100:.1f}%)"
        note = f"{len(done)}/{attempted}" if tid == "T4" else f"{len(done)}/{n}"
        if missing and tid == "T4":
            note += f"（未做 {len(missing)}）"
        add(f"| {label} | {note} | {rate} | {ms(secs)} |")
    core_done = sum(1 for r in rows if all((r.get(f"{t}_done") or "").strip() == "1" for t in ("T1", "T2", "T3")))
    add(f"\n核心三任务（T1+T2+T3）全部完成：**{core_done}/{n} ({core_done/n*100:.1f}%)**；按任务-人计：**{sum(1 for r in rows for t in ('T1','T2','T3') if (r.get(f'{t}_done') or '').strip()=='1')}/{n*3}**。\n")

    add("## 2. 态度量表（1–5）\n")
    add("| 维度 | 均值 | 逐人分数 |\n|---|---:|---|")
    for key, label in RATINGS:
        vals = [(r.get("participant_id", ""), num(r.get(key))) for r in rows]
        vals = [(pid, v) for pid, v in vals if v is not None]
        if vals:
            add(f"| {label} | {statistics.mean([v for _, v in vals]):.2f} | " + "、".join(f"{pid}={v:g}" for pid, v in vals) + " |")
        else:
            add(f"| {label} | — | 未填 |")

    add("\n## 3. 未完成任务与关键困惑\n")
    any_fail = False
    for r in rows:
        fails = []
        for tid, label in TASKS:
            d = (r.get(f"{tid}_done") or "").strip()
            if d == "0":
                fails.append(f"{tid}（{r.get(f'{tid}_notes','') or '未写原因'}）")
        if fails:
            any_fail = True
            add(f"- **{r.get('participant_id','')}**：" + "；".join(fails) + (f"。关键困惑：{r.get('key_confusion','')}" if r.get('key_confusion') else ""))
    if not any_fail:
        add("（没有记录为未完成的任务；请确认 T4 未做与“完成”是区分开的，不要把未做记成完成。）")

    add("\n## 4. 低分/风险信号\n")
    low = []
    for r in rows:
        pid = r.get("participant_id", "")
        for key, label in RATINGS:
            v = num(r.get(key))
            if v is None:
                continue
            if (key in POSITIVE and v <= 2) or (key == "pushiness" and v >= 4):
                low.append(f"- {pid} · {label} = {v:g}：{r.get('moderator_notes','') or r.get('key_confusion','') or '—'}")
    add("\n".join(low) if low else "（没有 ≤2 的正向评分或 ≥4 的推销感；请核对是否漏填。）")

    add("\n## 5. 可引用原话（建议挑 3 条）\n")
    quotes = []
    for r in rows:
        for i in (1, 2, 3):
            q = (r.get(f"quote_{i}") or "").strip()
            if q:
                quotes.append(f"- {r.get('participant_id','')}：“{q}”")
    add("\n".join(quotes) if quotes else "（未录入原话；请回原始记录摘取，不要编造。）")
    add("\n> 引用前确认参与者同意；保留匿名编号与必要语境（如“新客/老客、手机测试”），不要用“用户都说好”替代具体人数和限制。\n")

    add("## 6. 完整性与限制提醒\n")
    if n < 5:
        add(f"- ⚠️ 只有 {n} 位参与者，低于本计划建议的 5–8 位；只能当个人意见记录。")
    t4_missing = sum(1 for r in rows if not (r.get("T4_done") or "").strip())
    if t4_missing:
        add(f"- T4 为可选任务，{t4_missing} 位未做；报告中不要把未做算作完成或失败。")
    add("- 便利样本、主持人可能影响、本机/模拟器环境、演示价格与活动：写进报告限制。")
    add("- 若参与者全部来自甲方老客或全部是年轻/高学历人群，必须写明样本偏差。")
    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"saved -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
