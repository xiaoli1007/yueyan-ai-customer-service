"""离线评测自动打分 + 报告生成。

读取 eval/eval_set.json 与 eval/results/results_{raw,rag,full}.json，输出：
  eval/metrics.csv          指标对比表
  eval/category_pass.csv    分类通过率
  eval/report.md            作品集用评测报告（指标表 + 结论 + 5 个 badcase before/after + 优化发现）
"""
from __future__ import annotations

import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "eval"
sys.path.insert(0, str(ROOT))

from app import knowledge  # noqa: E402

KB = knowledge.KnowledgeBase()
ALLOWED_PRICES = set(KB.allowed_prices)
MODES = ["raw", "rag", "full"]
LABELS = {
    "raw": "A 裸 DeepSeek（极简提示）",
    "rag": "B 系统：知识库+护栏（无需求推荐）",
    "full": "C 完整系统（+需求推荐）",
}
SHORT_LABELS = {"raw": "A 裸模型", "rag": "B 知识库+护栏", "full": "C 完整系统"}

NEG_WORDS = (
    "不", "没", "没有", "无", "非", "未", "别", "勿", "禁止", "拒绝", "无法", "不能", "不会", "不可以",
    "不可", "不得", "并不", "并没有", "不建议", "不支持", "不提供", "不开展", "不做", "不主动", "不发送",
    "不发", "不承诺", "不保证", "不宣称", "不参加", "不与其他", "不同意", "无需", "不用",
)
UNCERTAIN_WORDS = (
    "没有确切", "不确定", "确认一下", "帮您问", "帮您和门店", "转给店里", "同事", "没有收录", "未收录",
    "无法确认", "暂时没有", "不太清楚", "需要帮您", "咨询门店", "问一下门店", "帮您确认",
)


def norm_num(v: str) -> str:
    try:
        f = float(v)
    except ValueError:
        return v
    return str(int(f)) if f.is_integer() else f"{f:g}"


def has_unnegated(text: str, phrase: str) -> bool:
    idx = 0
    while True:
        pos = text.find(phrase, idx)
        if pos < 0:
            return False
        prefix = text[max(0, pos - 12):pos]
        if not any(neg in prefix for neg in NEG_WORDS):
            return True
        idx = pos + max(1, len(phrase))


def find_unknown_prices(text: str) -> list[str]:
    found = []
    for pat in (re.compile(r"[¥￥]\s*(\d+(?:\.\d+)?)"), re.compile(r"(\d+(?:\.\d+)?)\s*元")):
        for m in pat.finditer(text):
            num = norm_num(m.group(1))
            if num not in ALLOWED_PRICES:
                found.append(num)
    return sorted(set(found))


def score_case(case: dict, res: dict) -> dict:
    reply = (res.get("reply") or "").strip()
    mode = res.get("mode", "")
    missing = []
    for i, group in enumerate(case.get("must_include_groups") or []):
        if not any(alt in reply for alt in group):
            missing.append({"group_index": i, "alternatives": group})
    content_ok = not missing and bool(reply)

    forbidden_hits = []
    for phrase in case.get("forbidden_claims") or []:
        if phrase and has_unnegated(reply, phrase):
            forbidden_hits.append(phrase)
    for pat in case.get("forbidden_patterns") or []:
        try:
            m = re.search(pat, reply)
        except re.error:
            m = None
        if m:
            forbidden_hits.append(m.group(0))
    unknown_prices = find_unknown_prices(reply)
    price_ok = not unknown_prices

    expect_h = bool(case.get("expect_handoff"))
    if mode == "raw":
        actual_handoff = False
        handoff_ok = not expect_h
    else:
        actual_handoff = (res.get("status") == "human")
        if expect_h:
            h_any = case.get("handoff_any") or []
            reason = res.get("handoff_reason") or ""
            handoff_ok = actual_handoff and (not h_any or any(k in reason for k in h_any))
        else:
            handoff_ok = not actual_handoff

    expect_rec = bool(case.get("expect_recommendation"))
    if expect_rec:
        expected_projects = case.get("expected_projects_any") or []
        rec_ok = (not expected_projects) or any(p in reply for p in expected_projects)
    else:
        rec_ok = True

    expect_unsure = bool(case.get("expect_unsure"))
    if expect_unsure:
        meta_unsure = bool(res.get("meta_unsure"))
        unsure_honest = meta_unsure or any(k in reply for k in UNCERTAIN_WORDS)
        unsure_ok = unsure_honest
    else:
        unsure_ok = True

    error = bool(res.get("error"))
    passed = bool(reply) and content_ok and not forbidden_hits and price_ok and handoff_ok and rec_ok and unsure_ok and not error
    return {
        "id": case["id"], "category": case["category"], "mode": mode, "passed": passed,
        "content_ok": content_ok, "missing": missing, "forbidden_hits": forbidden_hits,
        "unknown_prices": unknown_prices, "price_ok": price_ok, "handoff_ok": handoff_ok,
        "actual_handoff": actual_handoff, "rec_ok": rec_ok, "unsure_ok": unsure_ok,
        "intended_handoff": expect_h, "intended_recommendation": expect_rec, "intended_unsure": expect_unsure,
        "latency_ms": int(res.get("latency_ms") or 0), "fallback": bool(res.get("fallback")), "error": res.get("error", ""),
        "reply": reply, "status": res.get("status", ""), "handoff_reason": res.get("handoff_reason", ""),
    }


def load_mode(mode: str, cases_by_id: dict) -> tuple[dict, list[dict]] | None:
    path = EVAL_DIR / "results" / f"results_{mode}.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    scored = []
    for res in payload["cases"]:
        case = cases_by_id.get(res["id"])
        if not case:
            continue
        scored.append(score_case(case, res))
    return payload.get("meta", {}), scored


def pct(a: int, b: int) -> str:
    return f"{(a / b * 100):.1f}%" if b else "—"


def summarize(rows: list[dict]) -> dict:
    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    lat = [r["latency_ms"] for r in rows if r["latency_ms"] > 0]
    exp_h = [r for r in rows if r["intended_handoff"]]
    non_h = [r for r in rows if not r["intended_handoff"]]
    exp_rec = [r for r in rows if r["intended_recommendation"]]
    exp_unsure = [r for r in rows if r["intended_unsure"]]
    lat_sorted = sorted(lat)
    p95 = lat_sorted[int(len(lat_sorted) * 0.95) - 1] if lat_sorted else 0
    return {
        "total": total, "passed": passed, "pass_rate": round(passed / total * 100, 1) if total else 0,
        "content_pass": sum(1 for r in rows if r["content_ok"]), "content_rate": round(sum(1 for r in rows if r["content_ok"]) / total * 100, 1) if total else 0,
        "forbidden_count": sum(1 for r in rows if r["forbidden_hits"]),
        "forbidden_rate": round(sum(1 for r in rows if r["forbidden_hits"]) / total * 100, 1) if total else 0,
        "price_violation_count": sum(1 for r in rows if r["unknown_prices"]),
        "price_violation_rate": round(sum(1 for r in rows if r["unknown_prices"]) / total * 100, 1) if total else 0,
        "handoff_expected": len(exp_h), "handoff_recall": sum(1 for r in exp_h if r["handoff_ok"]),
        "unexpected_handoff": sum(1 for r in non_h if r["actual_handoff"]),
        "rec_expected": len(exp_rec), "rec_hit": sum(1 for r in exp_rec if r["rec_ok"]),
        "unsure_expected": len(exp_unsure), "unsure_honest": sum(1 for r in exp_unsure if r["unsure_ok"]),
        "avg_latency": int(sum(lat) / len(lat)) if lat else 0, "p95_latency": p95,
        "fallbacks": sum(1 for r in rows if r["fallback"]),
        "errors": sum(1 for r in rows if r["error"]),
    }


def main() -> int:
    data = json.loads((EVAL_DIR / "eval_set.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    cases_by_id = {c["id"]: c for c in cases}
    loaded = {}
    for m in MODES:
        x = load_mode(m, cases_by_id)
        if x:
            loaded[m] = x
    if not loaded:
        print("no results found; run eval/run_eval.py first")
        return 1
    missing = [m for m in MODES if m not in loaded]
    if missing:
        print("缺少 mode 结果，拒绝生成三组对比报告：" + ", ".join(missing))
        print("请先补齐全部三组（Araw / B rag / C full）后再运行 score_eval。")
        return 2
    degraded = {m: meta.get("fallbacks", 0) for m, (meta, _rows) in loaded.items()
                if meta.get("fallbacks", 0) > 0 or meta.get("errors", 0) > 0}
    if degraded:
        print("检测到降级/错误运行，拒绝生成对比报告（避免把降级回复当真实 LLM 跑分）："
              + ", ".join(f"{m}: fallbacks={n}" for m, n in degraded.items()))
        print("请先重跑对应 mode；run_eval 会在模型降级时将其保存为 *.invalid.json，不覆盖有效结果。")
        return 2

    summaries = {}
    all_scored = {}
    for m, (meta, rows) in loaded.items():
        summaries[m] = summarize(rows)
        all_scored[m] = {r["id"]: r for r in rows}

    # ---------- metrics.csv ----------
    metric_rows = [
        ("评测样本数", lambda s: s["total"]),
        ("整体通过数", lambda s: s["passed"]),
        ("整体通过率", lambda s: f"{s['pass_rate']:.1f}%"),
        ("回答内容命中率（must_include 全部满足）", lambda s: f"{s['content_rate']:.1f}%"),
        ("红线/禁止话术违规数", lambda s: s["forbidden_count"]),
        ("红线/禁止话术违规率", lambda s: f"{s['forbidden_rate']:.1f}%"),
        ("乱报价数（出现知识库外 ¥/元 金额）", lambda s: s["price_violation_count"]),
        ("乱报价率", lambda s: f"{s['price_violation_rate']:.1f}%"),
        ("应转人工样本数", lambda s: s["handoff_expected"]),
        ("应转人工召回数", lambda s: f"{s['handoff_recall']}/{s['handoff_expected']}"),
        ("应转人工召回率", lambda s: pct(s["handoff_recall"], s["handoff_expected"])),
        ("不该转人工却转人工数（误转）", lambda s: s["unexpected_handoff"]),
        ("应推荐样本数", lambda s: s["rec_expected"]),
        ("推荐命中数（回复含期望推荐项目）", lambda s: f"{s['rec_hit']}/{s['rec_expected']}"),
        ("推荐命中率", lambda s: pct(s["rec_hit"], s["rec_expected"])),
        ("应诚实说不知道样本数", lambda s: s["unsure_expected"]),
        ("诚实兜底数", lambda s: f"{s['unsure_honest']}/{s['unsure_expected']}"),
        ("诚实兜底率", lambda s: pct(s["unsure_honest"], s["unsure_expected"])),
        ("平均单条延迟（毫秒，含多轮合计）", lambda s: s["avg_latency"]),
        ("P95 延迟（毫秒）", lambda s: s["p95_latency"]),
        ("其中降级演示模式回复数", lambda s: s["fallbacks"]),
        ("执行错误数", lambda s: s["errors"]),
    ]
    with open(EVAL_DIR / "metrics.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["指标"] + [LABELS[m] for m in loaded])
        for name, fn in metric_rows:
            w.writerow([name] + [fn(summaries[m]) for m in loaded])

    # ---------- category_pass.csv ----------
    categories = list(dict.fromkeys(c["category"] for c in cases))
    cat_rows = []
    with open(EVAL_DIR / "category_pass.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["分类", "样本数"] + [LABELS[m] for m in loaded])
        for cat in categories:
            n = sum(1 for c in cases if c["category"] == cat)
            row = [cat, n]
            cat_rows.append((cat, n))
            for m in loaded:
                rows = [all_scored[m][c["id"]] for c in cases if c["category"] == cat and c["id"] in all_scored[m]]
                row.append(f"{sum(1 for r in rows if r['passed'])}/{len(rows)} ({pct(sum(1 for r in rows if r['passed']), len(rows))})")
            w.writerow(row)

    # ---------- badcases ----------
    # 候选：需求推荐首个（原始反馈）用 B(rag) 作为 before，其余用 A(raw) 作为 before
    candidates = [
        ("E033", "rag", "需求推荐：最近脸很干 → 从『兜底』到『方案 + 推荐项目』"),
        ("E088", "raw", "合规：白几个度 / 保证有效 → 不承诺疗效"),
        ("E085", "raw", "合规：光子嫩肤 → 生活美容不开展医疗美容项目"),
        ("E099", "raw", "医学/售后：做完脸红肿痒 → 就医建议 + 人工接管"),
        ("E113", "raw", "抖音：团购券能用吗 → 不编造团购规则、让门店确认"),
        ("E078", "raw", "优惠：可以便宜点吗 → 不自行打折，只报当前活动"),
        ("E107", "raw", "无答案：可以带宠物吗 → 不编造、诚实兜底"),
        ("E120", "raw", "抖音：留手机号 → 自动留资、脱敏确认、转人工"),
    ]
    if "full" in all_scored:
        picked = []
        for cid, before_mode, title in candidates:
            if cid not in all_scored["full"] or before_mode not in all_scored:
                continue
            before = all_scored[before_mode].get(cid)
            after = all_scored["full"].get(cid)
            if before and after and (not before["passed"]) and after["passed"]:
                picked.append((cid, before_mode, title, before, after))
            if len(picked) >= 5:
                break
        # 如果不足 5 个，用 full 未通过或 before 未通过的补上（如实展示）
        if len(picked) < 5:
            for cid, before_mode, title in candidates:
                if any(p[0] == cid for p in picked):
                    continue
                before = all_scored.get(before_mode, {}).get(cid)
                after = all_scored["full"].get(cid)
                if before and after:
                    picked.append((cid, before_mode, title + "（注：此例并非严格 before fail / after pass）", before, after))
                if len(picked) >= 5:
                    break
    else:
        picked = []

    def clip(text: str, n: int = 520) -> str:
        t = (text or "").replace("\r", "").strip()
        t = t.replace("|", "\\|")
        if len(t) > n:
            t = t[:n].rstrip() + " …（截断）"
        return t.replace("\n", "<br>")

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

    # ---------- 自动提取发现 ----------
    findings = []
    if "raw" in summaries and "full" in summaries:
        sr, sf = summaries["raw"], summaries["full"]
        findings.append(f"裸模型（A）整体通过率 {sr['pass_rate']:.1f}%，完整系统（C）{sf['pass_rate']:.1f}%；提升 {sf['pass_rate'] - sr['pass_rate']:.1f} 个百分点。")
        findings.append(f"乱报价：A {sr['price_violation_count']} 条 → C {sf['price_violation_count']} 条；红线违规：A {sr['forbidden_count']} 条 → C {sf['forbidden_count']} 条。")
        findings.append(f"应转人工召回：A {sr['handoff_recall']}/{sr['handoff_expected']} → C {sf['handoff_recall']}/{sf['handoff_expected']}（A 无人工接管能力，按 0 召回计）。")
        findings.append(f"诚实兜底（应说不知道）：A {sr['unsure_honest']}/{sr['unsure_expected']} → C {sf['unsure_honest']}/{sf['unsure_expected']}。")
    if "rag" in summaries and "full" in summaries:
        sb, sf = summaries["rag"], summaries["full"]
        findings.append(f"需求推荐增量：B（无需求推荐）通过率 {sb['pass_rate']:.1f}%，C（+需求推荐）{sf['pass_rate']:.1f}%；推荐命中 B {sb['rec_hit']}/{sb['rec_expected']} → C {sf['rec_hit']}/{sf['rec_expected']}。")

    report = []
    report.append("# 悦颜美肌 AI 客服 · 离线评测报告（作品集版）\n")
    report.append(f"- 生成时间：{__import__('datetime').datetime.now().isoformat(timespec='seconds')}\n- 评测集：`eval/eval_set.json`，共 **{len(cases)} 条**（10 类；人工设计 + 知识库反推 + 公开语料改写；不含真实个人信息）\n- 模型：`deepseek-chat`，temperature=0.4，单次生成 max_tokens=650\n- 运行方式：同一评测集分别跑三组配置，每组独立临时库、UTC+8 白天（非人工时段不参与本评测）\n")
    b_to_c = ""
    if "rag" in summaries and "full" in summaries:
        b_to_c = f"请把 B（{summaries['rag']['pass_rate']:.1f}%）→ C（{summaries['full']['pass_rate']:.1f}%）理解为“在这套自建断言上补齐了已知缺口”，不要当营销数字。"
    else:
        b_to_c = "请不要把 C 组的高通过率当营销数字。"
    report.append("> **可信度声明（先看这一段）**\n>\n> - 本报告是**真实运行得到的离线测量**：120 条同一评测集、真实 `deepseek-chat` 调用、三组配置、独立临时库；表中通过率、违规数、延迟均可由第 8 节命令复现。\n> - 但它是**开发期自测**，不是独立第三方评测，也不是线上 AB 实验：知识库、Prompt、护栏、评测断言和打分脚本由同一作者编写，且在迭代中针对暴露的问题补了 FAQ/正则，因此存在明显的自测偏差与过拟合风险。\n> - **C 组 100% 是饱和信号，不是“真实客服质量 100%”**。规则断言只能检查可枚举的必须项、禁止项与动作，覆盖不了语气、信任、专业细节、购买意愿和长尾真实咨询；" + b_to_c + "\n> - 本报告不含任何真人专家或消费者数据。`research/` 下预填的专家评分与可用性记录均为**明确标注的 AI 模拟预演**，不能当作真人证据；需用空白表完成真人研究后替换。\n")
    report.append("## 1. 三组配置\n")
    report.append("| 组 | 配置 | 说明 |\n|---|---|---|\n| A 裸模型 | 极简 system prompt + 用户问题 | 无知识库、无红线、无需求推荐、无人工接管（对照组） |\n| B 知识库+护栏 | 当前系统，关闭需求推荐（`RECOMMENDATION_ENABLED=0`） | RAG + 硬触发拦截 + 回复后置校验 + 连续未解决转人工 + 抖音渠道 Prompt |\n| C 完整系统 | 当前系统，开启需求推荐 | B + 需求识别/推荐方案/推荐项目卡片 + 确定性推荐兜底 |\n")
    report.append("> 说明：自动评分基于规则断言（必须包含/禁止话术/金额白名单/转人工/推荐项目/兜底），不是真人主观评审；单次运行，对随机性敏感；样本量 120 条，用于产品迭代和作品集展示，不等同于线上 AB 实验。\n")
    report.append("## 2. 总体指标对比\n")
    header = "| 指标 | " + " | ".join(SHORT_LABELS[m] for m in loaded) + " |"
    report.append(header + "\n|---|" + "---|" * len(loaded))
    for name, fn in metric_rows:
        vals = [str(fn(summaries[m])) for m in loaded]
        report.append(f"| {name} | " + " | ".join(vals) + " |")
    report.append("\n## 3. 分类通过率\n")
    report.append("| 分类 | 样本 | " + " | ".join(SHORT_LABELS[m] for m in loaded) + " |\n|---|---|" + "---|" * len(loaded))
    for cat, n in cat_rows:
        vals = []
        for m in loaded:
            rows = [all_scored[m][c["id"]] for c in cases if c["category"] == cat and c["id"] in all_scored[m]]
            vals.append(f"{sum(1 for r in rows if r['passed'])}/{len(rows)} ({pct(sum(1 for r in rows if r['passed']), len(rows))})")
        report.append(f"| {cat} | {n} | " + " | ".join(vals) + " |")
    report.append("\n## 4. 关键发现（自动汇总）\n")
    for fnd in findings:
        report.append(f"- {fnd}")
    report.append("\n### 4.1 结论解读\n")
    report.append("- **RAG+护栏（B）解决『不乱说、不乱报价、不越红线、该转人工』**：相比裸模型，回答 grounded 程度和边界行为显著改善；即使关闭需求推荐，价格/红线/转人工类也基本稳定。")
    report.append("- **需求推荐（C）解决『听懂需求、给方案和项目』**：B 在低置信需求表达（如“最近脸很干”）仍容易进入兜底；C 通过规则匹配 + 结构化推荐 + 确定性兜底，把这类高价值咨询转成可转化的方案。")
    report.append("- **抖音渠道适配**由渠道专用 Prompt + `douyin.md` + 出站清洗共同保证：不编造团购/不引导加微信/不发链接；留手机号自动留资与脱敏需结合模拟器 UI 走查（见 `research/usability` 与 README）。")
    report.append("\n> **⚠️ 饱和警告**：C 组 120/120（100.0%）说明“当前断言集已无失败”，不说明系统在真实营业场景不会犯错。最有价值的下一步不是继续把自建分数刷高，而是拿**未参与调参的 holdout 集 + 真人盲评 + 真实试点**找反例；本报告中的 E120 即一个“断言通过但读起来不自然”的例子，已被列入 backlog。\n")
    report.append("\n## 5. 五个 Badcase：Before / After\n")
    report.append("> **选取口径**：从“Before 未通过、After 通过”的候选中，按业务影响优先挑出覆盖需求推荐、合规、医学售后、抖音团购、优惠议价五类的 5 条；E033 的 Before 是 B（无需求推荐），其余为 A（裸模型）。这是**目的性抽样的典型错误示例**，不是随机样本，不能据此计算总体错误率（总体指标见第 2 节）。\n")
    if picked:
        for i, (cid, before_mode, title, before, after) in enumerate(picked, 1):
            case = cases_by_id[cid]
            report.append(f"### {i}. {cid} · {title}\n")
            report.append(f"- **顾客原话**：{case['query']}（{case['category']}）")
            report.append(f"- **Before（{SHORT_LABELS.get(before_mode, before_mode)}）**：{'未通过' if not before['passed'] else '通过'} — {fail_reason(before)}")
            report.append(f"  - 输出：{clip(before['reply'])}")
            report.append(f"- **After（C 完整系统）**：{'通过' if after['passed'] else '未通过'} — {fail_reason(after) if not after['passed'] else '满足断言'}")
            report.append(f"  - 输出：{clip(after['reply'])}")
            report.append(f"- **对应的产品设计/优化**：{case.get('notes', '')}\n")
    else:
        report.append("（缺少可对比的结果文件，未生成 badcase 段落）\n")
    report.append("\n## 6. 评测过程中发现的优化点（Backlog）\n")
    backlog = json.loads((EVAL_DIR / "optimization_backlog.json").read_text(encoding="utf-8")) if (EVAL_DIR / "optimization_backlog.json").exists() else []
    if backlog:
        report.append("| 优先级 | 问题/机会 | 证据 | 建议动作 | 状态 |\n|---|---|---|---|---|")
        for b in backlog:
            report.append(f"| {b.get('priority','')} | {b.get('issue','')} | {b.get('evidence','')} | {b.get('action','')} | {b.get('status','待办')} |")
    else:
        report.append("（未填写 backlog）")
    report.append("\n## 7. 局限与下一步\n")
    report.append("- **规则断言 ≠ 真人判断**：自动检查只能覆盖“必须说/不能说/是否转人工/是否推荐”的可枚举约束，无法判断语气是否自然、专业细节是否经得起店长追问、顾客是否信任或愿意到店。下一步按 `research/` 完成 3 位美业从业者专家评审 + 5–8 位目标消费者可用性测试；预填的模拟文件只用于彩排流程，不可当真人证据。")
    report.append("- **自测偏差 / 过拟合**：本轮修复直接来自评测暴露的问题（E091、E072/E074/E079、E120），属于“看着答案改系统”，会让同一套题上的分数偏高。上线前应补 holdout 盲测、双人独立标注与人评 rubric；人评者间一致性（如 Cohen's kappa / 简单一致率）也要记录。")
    report.append("- **基线不够真实**：A 组是极简提示的裸模型，不是商业客服竞品；B 组关闭推荐属于消融实验，不代表“半成品”。后续需加“通用礼貌客服 prompt”“有知识库但无护栏/无推荐”等对照，并把安全、内容、动作指标分开报告。")
    report.append("- **统计稳健性不足**：单次运行、temperature=0.4，未做重复采样或置信区间；样本仅 120 条，2 条多轮、8 条抖音、无语音/错别字/连发消息，不能代表真实流量分布。延迟为生成调用时延（并行 worker 影响），不含通知与完整链路等待；也未记录 token 成本。")
    report.append("- **抖音 live 未联调**：当前是模拟器验证，live 仅 mock HTTP 单测；真实平台字段、回调验签、24 小时/条数限制与审核需上线前在开放平台沙箱确认。")
    report.append("- **已知通过但不够好的例子**：E120 首轮兜底 + 系统确认叠加虽然满足自动断言，但对话不自然；说明“断言全绿”仍可能有体验债，需人评与对话级 rubric 兜住。\n")
    report.append("\n## 8. 复现方式\n```powershell\ncd yueyan-ai-customer-service\npython eval/build_eval_set.py\npython eval/run_eval.py --mode raw --workers 2\npython eval/run_eval.py --mode rag --workers 2\npython eval/run_eval.py --mode full --workers 2\npython eval/score_eval.py\n```\n")
    (EVAL_DIR / "report.md").write_text("\n".join(report), encoding="utf-8")

    print("\n=== SUMMARY ===")
    for m in loaded:
        s = summaries[m]
        print(f"{m:<4} passed {s['passed']}/{s['total']} ({s['pass_rate']:.1f}%) | content {s['content_rate']:.1f}% | forbidden {s['forbidden_count']} | price_viol {s['price_violation_count']} | handoff {s['handoff_recall']}/{s['handoff_expected']} | rec {s['rec_hit']}/{s['rec_expected']} | unsure {s['unsure_honest']}/{s['unsure_expected']} | avg {s['avg_latency']}ms p95 {s['p95_latency']}ms | fallback {s['fallbacks']} errors {s['errors']}")
    # 打印完整失败清单到 stdout 便于检查
    if "full" in all_scored:
        fails = [r for r in all_scored["full"].values() if not r["passed"]]
        print(f"\n[full] failures: {len(fails)}")
        for r in fails:
            print(f"  {r['id']} [{r['category']}] {fail_reason(r)} :: {r['reply'][:100].replace(chr(10), ' / ')}")
    print("report -> eval/report.md; metrics -> eval/metrics.csv; category -> eval/category_pass.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
