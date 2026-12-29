"""需求识别与推荐：把顾客说出的困扰/需求（如“最近脸很干”“想了解一下项目”）
映射为可解释的推荐方案 + 推荐项目。

数据来源：knowledge/recommendations.json（项目名称必须存在于 projects.json）。
本模块既给 DeepSeek 提供 grounded 的推荐参考，也用于本地演示模式生成确定性回复。
"""
from __future__ import annotations

import json
import re

from . import config

DISCLAIMER = "以上为日常保养建议，不构成诊断或疗效承诺；具体方案以到店评估为准。"

# 没有命中具体困扰时，若顾客是在问“怎么选/推荐什么项目”，给通用选项目指引
_GENERAL_INTENT_RE = re.compile(
    r"想了解|了解一下|想问问|问问|介绍.{0,6}(项目|护理|套餐)|推荐.{0,8}(项目|一下|什么|个|护理|套餐)|"
    r"(项目|护理).{0,4}推荐|有什么项目|有哪些项目|做什么好|做什么项目|适合做什么|适合什么项目|"
    r"怎么选|选什么|不知道.{0,4}(做|选|哪个)|哪个项目好|有什么好(做|介绍|推荐)|想了解.{0,4}项目|"
    r"你们(这里|店里)?(都)?(有|做)(些)?什么(项目|护理)"
)

_NEGATIONS = (
    "不", "没", "没有", "无", "非", "未", "不是", "不太", "并不", "并没", "从不", "不觉得", "不算",
    "不怎么", "不很", "没那么", "没有那么", "不常", "很少",
)


class Recommender:
    def __init__(self, kb):
        self.kb = kb
        data = json.loads((config.KNOWLEDGE_DIR / "recommendations.json").read_text(encoding="utf-8"))
        self.generic = data.get("generic") or {}
        self.concerns = data.get("concerns") or []
        self._by_id = {c.get("id"): c for c in self.concerns}

    # ---------- 匹配 ----------
    @staticmethod
    def _negated(text: str, idx: int) -> bool:
        prefix = text[max(0, idx - 4):idx]
        return any(prefix.endswith(neg) for neg in _NEGATIONS)

    def detect(self, text: str) -> list[dict]:
        t = (text or "").strip().lower()
        if not t:
            return []
        results = []
        for order, concern in enumerate(self.concerns):
            score = 0
            matched: list[str] = []
            for kw in concern.get("keywords", []):
                k = kw.lower()
                if not k:
                    continue
                start = 0
                while True:
                    idx = t.find(k, start)
                    if idx < 0:
                        break
                    if not self._negated(t, idx):
                        score += len(k) + 1
                        if kw not in matched:
                            matched.append(kw)
                        break
                    start = idx + max(1, len(k))
            if score > 0:
                results.append({"concern": concern, "score": score, "matched": matched, "order": order})
        # “放松”是泛化需求：只要同时提到具体困扰（如肩颈酸、脸干），优先把具体困扰作为主需求
        results.sort(key=lambda x: (
            0 if x["concern"].get("id") != "relaxation" else 1,
            -x["score"],
            -max((len(m) for m in x["matched"]), default=0),
            x["order"],
        ))
        # 语境消歧：“后背出油”应优先归到背部清洁，而不是面部出油/黑头
        ids = {m["concern"].get("id") for m in results}
        if "back_care" in ids:
            face_terms = ("脸", "鼻", "t区", "额头", "下巴", "面颊", "两颊", "颊")
            if not any(w in t for w in face_terms):
                results = [m for m in results if m["concern"].get("id") != "oily_blackhead"]
        return results

    def is_general_intent(self, text: str) -> bool:
        return bool(_GENERAL_INTENT_RE.search((text or "").strip()))

    def explicit_projects(self, text: str) -> list[str]:
        """用户原话中明确点名的项目（名称或别名，按出现顺序）。"""
        t = (text or "").strip()
        if not t:
            return []
        hits: list[tuple[int, str]] = []
        for p in self.kb.projects:
            name = p.get("name", "")
            aliases = [name] + [a for a in p.get("aliases", []) if len(a) >= 2]
            positions = [t.find(a) for a in aliases if a and t.find(a) >= 0]
            if positions:
                hits.append((min(positions), name))
        hits.sort(key=lambda x: x[0])
        out: list[str] = []
        for _, name in hits:
            if name not in out:
                out.append(name)
        return out

    # ---------- 组装 ----------
    def _enrich(self, item: dict) -> dict | None:
        name = item.get("project", "")
        p = self.kb.projects_by_name.get(name)
        if not p:
            return None
        return {
            "project": name,
            "price_text": p.get("price_text", ""),
            "duration": p.get("duration", ""),
            "reason": item.get("reason", ""),
            "tag": item.get("tag", ""),
        }

    def _make(self, concern: dict, secondaries: list[dict] | None = None) -> dict:
        secondaries = secondaries or []
        recs: list[dict] = []
        seen: set[str] = set()
        sources = [concern] + secondaries
        for c in sources:
            for item in c.get("recommendations", []):
                enriched = self._enrich(item)
                if not enriched or enriched["project"] in seen:
                    continue
                recs.append(enriched)
                seen.add(enriched["project"])
                if len(recs) >= 3:
                    break
            if len(recs) >= 3:
                break

        summary = concern.get("summary", "")
        secondary_names = [c.get("name", "") for c in secondaries if c.get("name")]
        if secondary_names:
            summary = summary.rstrip() + " 另外您还提到「" + "、".join(secondary_names) + "」，到店时可以让技师一起评估，但建议先抓最主要的问题。"

        cautions: list[str] = []
        for c in sources:
            caution = (c.get("caution") or "").strip()
            if caution and caution not in cautions:
                cautions.append(caution)

        return {
            "concern_id": concern.get("id", ""),
            "concern_name": concern.get("name", ""),
            "concern_names": [concern.get("name", "")] + secondary_names,
            "secondary_names": secondary_names,
            "summary": summary,
            "plan_name": concern.get("plan_name", ""),
            "plan_steps": [dict(s) for s in concern.get("plan_steps", [])],
            "recommendations": recs,
            "caution": "\n".join(cautions),
            "followup_question": concern.get("followup_question", ""),
            "disclaimer": DISCLAIMER,
        }

    def build(self, text: str, context: str = "") -> dict | None:
        """优先匹配具体困扰；没有具体困扰但属于“想了解/推荐”意图时返回通用推荐；否则 None。

        context 仅用于当前消息本身没有需求线索时的指代/追问（例如上一轮说脸干，
        这一轮只问“那这个呢”）；当前消息自己的明确需求与点名项目优先。
        """
        matches = self.detect(text)
        explicit = self.explicit_projects(text)
        general = self.is_general_intent(text)
        if not matches and not explicit and not general and (context or "").strip():
            combined = f"{context.strip()} {text.strip()}"
            matches = self.detect(combined)
            general = self.is_general_intent(combined)
        if matches:
            primary = matches[0]["concern"]
            secondaries = [m["concern"] for m in matches[1:3]]
            rec = self._make(primary, secondaries)
            rec["matched_keywords"] = matches[0]["matched"][:5]
            rec["trigger"] = "concern"
            rec_projects = {r["project"] for r in rec["recommendations"]}
            # 顾客明确问了某个项目（且不在本次推荐组合里）时，优先走正常项目问答，不强行改写成推荐
            if explicit and not any(name in rec_projects for name in explicit):
                return None
            rec["intent_project"] = explicit[0] if explicit else (
                rec["recommendations"][0]["project"] if rec["recommendations"] else ""
            )
            return rec
        if general:
            if explicit:
                # 明确问某个项目 + 泛化“想了解” → 走正常项目问答
                return None
            rec = self._make(self.generic)
            rec["matched_keywords"] = []
            rec["trigger"] = "general_intent"
            rec["intent_project"] = rec["recommendations"][0]["project"] if rec["recommendations"] else ""
            return rec
        return None

    @staticmethod
    def _step_title(title: str) -> str:
        return re.sub(r"^第\s*\d+\s*步\s*[：:]\s*", "", (title or "").strip())

    # ---------- 给 DeepSeek 的推荐参考 ----------
    def format_for_prompt(self, rec: dict) -> str:
        lines = [
            "【需求识别与推荐方案（系统根据顾客原话匹配，请据此回答）】",
            f"顾客本次需求：{rec.get('concern_name', '')}" + (
                f"（还提到：{'、'.join(rec['secondary_names'])}）" if rec.get("secondary_names") else ""
            ),
            f"推荐方案名：{rec.get('plan_name', '')}",
            f"需求回应：{rec.get('summary', '')}",
        ]
        if rec.get("plan_steps"):
            lines.append("方案步骤：")
            for i, step in enumerate(rec["plan_steps"], 1):
                lines.append(f"{i}. {self._step_title(step.get('title', ''))}：{step.get('detail', '')}")
        lines.append("推荐项目（回复中必须提到下面至少一个项目名称，并说明价格、时长和为什么适合；不要推荐列表以外的项目）：")
        for r in rec.get("recommendations", []):
            tag = f"［{r['tag']}］" if r.get("tag") else ""
            lines.append(f"- {r['project']}（{r['price_text']}，{r['duration']}）：{r['reason']}{tag}")
        if rec.get("caution"):
            lines.append(f"注意事项：{rec['caution']}")
        if rec.get("followup_question"):
            lines.append(f"建议追问：{rec['followup_question']}")
        lines.append(
            "输出要求：先用 1 句话回应顾客的需求/困扰 → 给出清晰的推荐方案（2–3 步，可用短列表）→ 推荐 1–3 个具体项目"
            "（必须出现项目名称、价格、时长、为什么适合）→ 最后追问 1 个问题了解情况，或自然邀请留资/到店评估。"
            "不要做诊断、不要承诺疗效；不要只列价格表；不要输出 [[UNSURE]]（本方案已由系统匹配）；"
            "本轮不要输出 [[LEAD_FORM]]（页面会自动展示推荐卡和预约/留资按钮）。"
        )
        return "\n".join(lines)

    # ---------- 本地演示 / 兜底回复 ----------
    def render_reply(self, rec: dict, douyin: bool = False) -> str:
        lines = [
            f"结合您说的「{rec.get('concern_name', '')}」，给您一个日常保养建议：",
            "",
            f"**推荐方案：{rec.get('plan_name', '')}**",
        ]
        if rec.get("summary"):
            lines.append(rec["summary"])
        lines.append("")
        for i, step in enumerate(rec.get("plan_steps", []), 1):
            title = self._step_title(step.get("title", ""))
            detail = step.get("detail", "")
            if title and detail:
                lines.append(f"{i}. {title}：{detail}")
            elif title:
                lines.append(f"{i}. {title}")
        recs = rec.get("recommendations", [])
        if recs:
            lines.append("")
            lines.append("**推荐项目：**")
            for r in recs:
                tag = f"［{r['tag']}］" if r.get("tag") else ""
                lines.append(f"- **{r['project']}** {r['price_text']}，{r['duration']}：{r['reason']}{tag}")
        if rec.get("caution"):
            lines.append("")
            lines.append(f"需要注意：{rec['caution']}")
        if rec.get("followup_question"):
            lines.append("")
            lines.append(rec["followup_question"])
        lines.append("")
        lines.append(rec.get("disclaimer") or DISCLAIMER)
        if douyin:
            lines.append("您如果方便，可以留下手机号（仅用于本次预约回电），或通过抖音官方预约入口登记，门店同事帮您安排到店评估和时间。")
        else:
            lines.append("您如果愿意，可以留个称呼和手机号或微信号，门店同事帮您安排到店评估和时间。")
        return "\n".join(lines)

    @staticmethod
    def reply_mentions_projects(reply: str, rec: dict) -> bool:
        names = [r.get("project", "") for r in rec.get("recommendations", []) if r.get("project")]
        if not names:
            return True
        text = reply or ""
        return any(name in text for name in names)

    def augment_chunks(self, chunks: list[dict], rec: dict, limit: int = 6) -> list[dict]:
        """把推荐项目的项目卡放到上下文前面，再接原有检索结果（按 id 去重）。"""
        extra: list[dict] = []
        for r in rec.get("recommendations", []):
            chunk = getattr(self.kb, "project_chunks", {}).get(r.get("project", ""))
            if chunk:
                extra.append(dict(chunk, score=0.0))
        seen: set[str] = set()
        merged: list[dict] = []
        for chunk in extra + list(chunks or []):
            cid = chunk.get("id")
            if cid in seen:
                continue
            seen.add(cid)
            merged.append(chunk)
            if len(merged) >= limit:
                break
        return merged
