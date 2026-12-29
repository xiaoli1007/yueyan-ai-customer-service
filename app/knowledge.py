"""知识库加载 + 轻量中文检索（字符二元组 BM25 + 项目别名加权）。

v1 设计目标：零第三方依赖、可解释、离线可用；后续知识量变大可替换为向量检索 + 重排。
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

from . import config

# 只过滤高频虚词二元组，避免把"价格/预约/项目"等业务词滤掉
STOP_TOKENS = {
    "多少", "少钱", "怎么", "么样", "可以", "以吗", "请问", "问一", "一下", "你好", "您好",
    "在吗", "我们", "你们", "我想", "想问", "问下", "这个", "那个", "有没", "没有", "是什",
    "什么", "哪个", "能不", "不能", "的话", "还是", "就是", "但是", "然后", "如果", "方便",
    "知道", "告诉", "一个", "有哪", "哪些", "谢谢", "好的", "麻烦", "想要", "需要", "是不",
    "不是", "有什", "咨询", "了解", "吗谢", "问了", "问一下",
    "能帮", "帮我", "我帮", "帮您", "帮你", "能告", "告诉", "诉我", "想看", "看看", "看下",
    "能问", "问吗", "下吗", "给我", "给你", "一些", "下我", "看我",
}
STOP_CHARS = set("的了吗呢啊呀吧哦嗯我你您他她它是和就都也还要会能请问好")

_CJK_RUN = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")
_HEADING = re.compile(r"(?m)^##\s+(.+?)\s*$")


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens: list[str] = []
    for m in _CJK_RUN.finditer(text):
        s = m.group(0)
        if "\u4e00" <= s[0] <= "\u9fff":
            if len(s) == 1:
                tokens.append(s)
            else:
                tokens.extend(s[i:i + 2] for i in range(len(s) - 1))
        else:
            tokens.append(s)
    return tokens


def query_tokens(text: str) -> list[str]:
    out = []
    for t in tokenize(text):
        if t in STOP_TOKENS:
            continue
        if len(t) == 1 and t in STOP_CHARS:
            continue
        out.append(t)
    return out


def _norm_num(value) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value).strip()
    return str(int(f)) if f.is_integer() else f"{f:g}"


def _clean_plain(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^答[：:]\s*", "", text)
    text = text.replace("**", "").replace("`", "")
    return text.strip()


class KnowledgeBase:
    def __init__(self) -> None:
        self.projects: list[dict] = []
        self.projects_by_name: dict[str, dict] = {}
        self.chunks: list[dict] = []
        self.redlines_text = ""
        self.brand_text = ""
        self.raw_corpus = ""
        self.allowed_prices: set[str] = set()
        self._load()

    # ---------- 加载 ----------
    def _load(self) -> None:
        kdir = config.KNOWLEDGE_DIR
        data = json.loads((kdir / "projects.json").read_text(encoding="utf-8"))
        self.projects = data.get("projects", [])
        self.projects_by_name = {p["name"]: p for p in self.projects}

        raw_texts: list[str] = []
        for p in self.projects:
            search_parts = [
                p.get("name", ""), p.get("category", ""), " ".join(p.get("aliases", [])),
                p.get("summary", ""), p.get("suitable", ""), " ".join(p.get("notes", [])),
                " ".join(f"{f.get('q','')} {f.get('a','')}" for f in p.get("faq", [])),
                p.get("answer", ""), p.get("price_text", ""),
            ]
            text = self._format_project(p)
            self.chunks.append({
                "id": f"project:{p['id']}",
                "type": "project",
                "project_id": p.get("id", ""),
                "project_name": p.get("name", ""),
                "title": f"项目｜{p.get('name', '')}",
                "source": "projects.json",
                "text": text,
                "body": p.get("answer") or p.get("summary", ""),
                "search_text": "\n".join(str(x) for x in search_parts if x),
            })
            raw_texts.append(text)

        for fname in ("brand.md", "faq.md", "promotions.md", "booking.md", "schedule.md", "douyin.md"):
            path = kdir / fname
            if not path.exists():
                continue
            raw = path.read_text(encoding="utf-8")
            raw_texts.append(raw)
            self._add_markdown_chunks(fname, raw)

        red_path = kdir / "redlines.md"
        self.redlines_text = red_path.read_text(encoding="utf-8").strip() if red_path.exists() else ""
        brand_path = kdir / "brand.md"
        self.brand_text = brand_path.read_text(encoding="utf-8").strip() if brand_path.exists() else ""
        self.raw_corpus = "\n".join(raw_texts) + "\n" + self.redlines_text + "\n" + self.brand_text

        # 项目名 → 项目卡 chunk（供需求推荐时补充上下文/来源）
        self.project_chunks = {
            c["project_name"]: dict(c) for c in self.chunks if c["type"] == "project"
        }

        # 允许出现的价格数字：只来自项目卡的结构化 price / original_price 字段。
        # 不扫描整份语料，避免 FAQ/红线里的示例数字、日期或“不要 888 元”被当成可报价。
        for p in self.projects:
            for field in ("price", "original_price"):
                if p.get(field) is not None:
                    self.allowed_prices.add(_norm_num(p[field]))

        # ---------- BM25 索引 ----------
        self.N = len(self.chunks)
        self.doc_tokens = [tokenize(c["title"] + " " + c["search_text"]) for c in self.chunks]
        self.doc_tf = [Counter(toks) for toks in self.doc_tokens]
        self.doc_len = [len(toks) for toks in self.doc_tokens]
        self.avgdl = (sum(self.doc_len) / self.N) if self.N else 0.0
        df: Counter = Counter()
        for tf in self.doc_tf:
            for tok in tf:
                df[tok] += 1
        self.idf = {
            tok: math.log(1 + (self.N - n + 0.5) / (n + 0.5))
            for tok, n in df.items()
        }

    def _format_project(self, p: dict) -> str:
        lines = [
            f"项目名称：{p.get('name', '')}",
            f"类别：{p.get('category', '')}",
            f"价格：{p.get('price_text', '')}",
            f"服务时长：{p.get('duration', '')}",
            f"简介：{p.get('summary', '')}",
            f"适合人群：{p.get('suitable', '')}",
            "注意事项：",
        ]
        lines += [f"- {n}" for n in p.get("notes", [])]
        if p.get("faq"):
            lines.append("常见问答：")
            lines += [f"问：{f.get('q', '')} 答：{f.get('a', '')}" for f in p.get("faq", [])]
        if p.get("answer"):
            lines.append(f"标准回答参考：{p.get('answer')}")
        return "\n".join(lines)

    def _add_markdown_chunks(self, fname: str, raw: str) -> None:
        matches = list(_HEADING.finditer(raw))
        if not matches:
            body = raw.strip()
            if body:
                self.chunks.append({
                    "id": f"{fname}#0", "type": "doc", "title": fname, "source": fname,
                    "text": body, "body": _clean_plain(body), "search_text": body,
                })
            return
        for i, m in enumerate(matches):
            title = m.group(1).strip()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
            body_raw = raw[start:end].strip()
            body_display = _clean_plain(body_raw)
            text = f"{title}\n{body_display}".strip() if fname == "faq.md" else f"{title}\n{body_raw}".strip()
            self.chunks.append({
                "id": f"{fname}#{i}", "type": "doc", "title": title, "source": fname,
                "text": text, "body": body_display or title, "search_text": f"{title}\n{body_raw}",
            })

    # ---------- 检索 ----------
    def search(self, query: str, intent: str | None = None, top_k: int = 4) -> dict:
        query = query or ""
        raw_query = query.strip()
        combined = f"{intent} {query}".strip() if intent else query
        qtoks = query_tokens(combined)
        empty = {
            "chunks": [], "confident": False, "top_score": 0.0, "coverage": 0.0,
            "alias_hit": False, "tokens": qtoks,
        }
        if not qtoks or not self.chunks:
            return empty

        qset = set(qtoks)
        k1, b = 1.5, 0.75
        scores = [0.0] * self.N
        for i in range(self.N):
            tf = self.doc_tf[i]
            dl = self.doc_len[i]
            if not dl or not self.avgdl:
                continue
            norm = k1 * (1 - b + b * dl / self.avgdl)
            score = 0.0
            for tok in qset:
                f = tf.get(tok, 0)
                if not f:
                    continue
                score += self.idf.get(tok, 0.0) * f * (k1 + 1) / (f + norm)
            scores[i] = score

        # 项目名/别名命中加权（只看当前用户输入，不看 intent）
        alias_hit = False
        for i, chunk in enumerate(self.chunks):
            if chunk["type"] != "project":
                continue
            p = self.projects_by_name.get(chunk["project_name"], {})
            names = [p.get("name", "")] + list(p.get("aliases", []))
            for alias in names:
                if not alias or len(alias) < 2:
                    continue
                # 只保留「完整别名出现在用户输入中」这一方向；
                # 反向包含（用户输入是别名的一部分）会把“气泡”等短词误判成明确项目。
                if alias in raw_query:
                    scores[i] += 5.0 + 0.5 * len(alias)
                    alias_hit = True
                    break

        order = sorted(range(self.N), key=lambda i: scores[i], reverse=True)
        top_idx = [i for i in order[: max(1, top_k)] if scores[i] > 0]
        top_chunks = [dict(self.chunks[i], score=round(scores[i], 3)) for i in top_idx]

        union: set[str] = set()
        for i in top_idx:
            union.update(self.doc_tokens[i])
        meaningful = set(qtoks)
        coverage = (sum(1 for t in meaningful if t in union) / len(meaningful)) if meaningful else 0.0
        top_score = scores[order[0]] if order else 0.0
        # alias_hit 只作为加分项，不能一票通过；仍要求检索覆盖与分数达到门槛。
        confident = (
            (coverage >= 0.5 and top_score >= 1.0)
            or (alias_hit and coverage >= 0.34 and top_score >= 1.0)
        )
        return {
            "chunks": top_chunks,
            "confident": confident,
            "top_score": round(top_score, 3),
            "coverage": round(coverage, 3),
            "alias_hit": alias_hit,
            "tokens": qtoks,
        }

    def stats(self) -> dict:
        return {
            "projects": len(self.projects),
            "chunks": len(self.chunks),
            "faq": sum(1 for c in self.chunks if c.get("source") == "faq.md"),
            "prices": len(self.allowed_prices),
        }

    @staticmethod
    def format_context(chunks: list[dict], max_chars_each: int = 1200) -> str:
        if not chunks:
            return "（本次未检索到相关条目）"
        parts = []
        for c in chunks:
            text = c["text"]
            if len(text) > max_chars_each:
                text = text[:max_chars_each] + "…"
            parts.append(f"【{c['title']}】（来源：{c['source']}）\n{text}")
        return "\n\n".join(parts)

    @staticmethod
    def source_titles(chunks: list[dict], limit: int = 3) -> list[str]:
        out: list[str] = []
        for c in chunks[:limit]:
            if c["title"] not in out:
                out.append(c["title"])
        return out
