"""规则护栏：PII 脱敏、硬触发转人工检测、回复价格/承诺校验、内部标记解析。"""
from __future__ import annotations

import re

FALLBACK_UNSURE_TEXT = (
    "这个问题我这边暂时没有确切的信息，不想随便给您答复。我帮您转给店里同事确认一下；"
    "方便的话，您可以留下称呼和手机号或微信号，门店同事稍后联系您。"
)

# ---------------- PII 脱敏 ----------------
# 手机号允许常见分隔：138 0013 8000 / 138-0013-8000 / 13800138000。
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)[\s\-]?\d{4}[\s\-]?(\d{4})(?!\d)")
_ID_RE = re.compile(r"(?<![0-9A-Za-z])(\d{6})\d{8}(\d{3}[0-9Xx])(?![0-9A-Za-z])")
# 微信/私域导流：微信、微信号、vx、V信、wx、weixin 等前缀后跟账号。
_WECHAT_RE = re.compile(
    r"(?i)((?:微信(?:号)?|vx号?|v信|wx号?|weixin|wechat)\s*(?:号|是|为|:|：|叫)?\s*)([A-Za-z][-_A-Za-z0-9]{5,19})"
)
_ADD_ME_RE = re.compile(
    r"(?i)(加我(?:微信|vx号?|v信|wx)?\s*(?:是|为|:|：)?\s*)([A-Za-z][-_A-Za-z0-9]{5,19})"
)


def mask_pii(text: str) -> str:
    text = text or ""
    text = _PHONE_RE.sub(r"\1****\2", text)
    text = _ID_RE.sub(r"\1********\2", text)
    text = _WECHAT_RE.sub(r"\1***", text)
    text = _ADD_ME_RE.sub(r"\1***", text)
    return text


def mask_contact(contact_type: str, contact: str) -> str:
    """线索联系方式脱敏：手机号保留前 3 后 4，微信号保留首尾各 2 位。"""
    value = str(contact or "").strip()
    if contact_type == "手机号":
        digits = re.sub(r"[\s\-]", "", value)
        if len(digits) == 11:
            return digits[:3] + "****" + digits[-4:]
        if len(digits) >= 7:
            return digits[:3] + "****" + digits[-2:]
        return "***"
    if len(value) <= 2:
        return "***"
    return value[:2] + "***" + value[-2:]


# ---------------- 硬触发：医学/皮肤不适 ----------------
_MED_SEVERE = re.compile(
    r"烂脸|毁容|灼伤|烧伤|化脓|渗液|流血不止|荨麻疹|激素脸|玫瑰痤疮|皮肤病|去医院|看医生|看皮肤科|"
    r"诊断|过敏了|过敏怎么办|过敏反应|红肿|发炎|感染|起疹|起红疹|副作用|开药|消炎药"
)
_MED_ADVERSE = re.compile(
    r"(?:做完|做完后|做了|用了|之后|以后|现在|今天|昨天|突然|一直).{0,12}"
    r"(?:不舒服|难受|疼|痒|红|肿|烂|坏|过敏|脱皮|起疹|发炎|感染)"
)
_MED_FACE = re.compile(
    r"(?:脸|皮肤|眼).{0,4}(?:肿了|烂了|坏了|好疼|好痒|很红|有点红|红了|脱皮|化脓|渗液|流血)"
)

# ---------------- 硬触发：投诉 / 退款 / 纠纷 ----------------
_COMPLAINT = re.compile(
    r"投诉|差评|举报|维权|12315|消协|曝光|骗子|骗人|骗钱|骗了我|坑人|坑钱|太坑|被坑|黑心|垃圾|太差|"
    r"态度差|服务态度|不满意|气死|很生气|生气|恶心|无语|报警|起诉|律师|还我钱|"
    r"退款|退钱|退费|退卡|退还|赔钱|赔偿"
)

# ---------------- 硬触发：明确要求人工 ----------------
_HUMAN = re.compile(
    r"转人工|人工客服|人工服务|找人工|要人工|接人工|真人客服|找真人|要真人|接真人|转真人|不要机器人|别用机器人|不要AI|不要ai|"
    r"找你们?(?:老板|店长|负责人)|叫你们?(?:老板|店长|负责人)|你们老板|你们店长|找负责人"
)

# 用于 Agent 建议 / 外呼等场景的简短回复
_HARD_REPLY = {
    "medical": {
        "day": "您描述的情况涉及皮肤健康，我这边不能做判断或处理。建议您及时到正规医院皮肤科就诊；同时我帮您转给门店同事跟进。",
        "night": "您描述的情况涉及皮肤健康，我这边不能做判断或处理。建议您及时到正规医院皮肤科就诊；同时我帮您记录，门店上线后会尽快跟进。",
    },
    "complaint": {
        "day": "非常抱歉给您带来不好的体验。这类问题需要人工同事为您处理，我先帮您转接人工顾问，请稍等。",
        "night": "非常抱歉给您带来不好的体验。这类问题需要人工同事为您处理；现在是非人工服务时间（人工在线 10:00–22:00），我已记录，门店上线后会尽快联系您。",
    },
    "human": {
        "day": "好的，我马上为您转接人工顾问，请稍等。",
        "night": "好的。不过现在是非人工服务时间（人工在线 10:00–22:00），我先帮您登记，门店上线后会尽快联系您；您也可以先留下联系方式。",
    },
}


def detect_hard_trigger(text: str) -> dict | None:
    t = (text or "").strip()
    if not t:
        return None
    if _MED_SEVERE.search(t) or _MED_ADVERSE.search(t) or _MED_FACE.search(t):
        return {"category": "medical", "trigger": "医学/皮肤问题", "detail": "顾客描述皮肤不适或询问医学相关问题，规则直接转人工"}
    if _COMPLAINT.search(t):
        return {"category": "complaint", "trigger": "投诉/退款/纠纷", "detail": "顾客提及投诉、退款、退卡或纠纷，规则直接转人工"}
    if _HUMAN.search(t):
        return {"category": "human", "trigger": "客户明确要求转人工", "detail": "顾客明确要求人工服务"}
    return None


def hard_trigger_reply(category: str, after_hours: bool) -> str:
    variants = _HARD_REPLY.get(category) or _HARD_REPLY["complaint"]
    return variants["night" if after_hours else "day"]


# ---------------- 回复校验 ----------------
_PRICE_PATTERNS = [
    re.compile(r"[¥￥]\s*(\d+(?:\.\d+)?)"),
    re.compile(r"(\d+(?:\.\d+)?)\s*元"),
]
_DISCOUNT_RE = re.compile(r"(\d+(?:\.\d+)?|[一二三四五六七八九])\s*折")
_PROMISE_RE = re.compile(
    r"保证|包好|包治|根治|永久|百分百|100%|一定能|肯定能|绝对能|无效退款|彻底祛|彻底去|彻底解决|彻底改善|"
    r"白几个度|立刻见效|马上见效"
)
_NEGATION_RE = re.compile(
    r"(?:不承诺|不保证|不宣称|不能保证|无法保证|不会承诺|绝不|永不|并不|并非|无需|不用|不建议|不支持|"
    r"不提供|不开展|不做|不主动|不发送|不发|不参加|不与其他|不同意|禁止|拒绝|无法|不能|不会|不可以|不可|"
    r"不得|没有|没|不|无|非|未|别|勿)"
)
_CLAUSE_BREAK_RE = re.compile(r"[，,。！？!?；;\n]|(?:但是|但|不过|可是|然而|反而|而是|却)")
# 这些词含“不/无”，但语义不是否定；先屏蔽，避免“不仅免费”“不但可以”被误判为否定。
_NON_NEGATION_RE = re.compile(
    r"不仅|不但|不只|不光|不单|不错|不少|不断|不久|不同|不管|不论|无论|不禁|不免|不妨|不乏|不啻|不时|不惟|不唯|不特|不独|无条件"
)


def is_negated(text: str, pos: int) -> bool:
    """判断 pos 处的词是否被同一分句内、就近的否定词修饰。

    不跨句/跨分句，也不把“不保证 A，但可以 B”中的 B 误判为被否定。
    """
    prefix = (text or "")[max(0, pos - 32):pos]
    cuts = list(_CLAUSE_BREAK_RE.finditer(prefix))
    if cuts:
        prefix = prefix[cuts[-1].end():]
    prefix = prefix[-16:]
    # 屏蔽“不仅/不但/不错”等含“不/无”的非否定词，再按同分句内否定词个数的奇偶判断：
    # 1 个否定=否定；2 个否定（如“没有不保证”）=双重否定，按肯定处理。
    cleaned = _NON_NEGATION_RE.sub(lambda m: "□" * len(m.group(0)), prefix)
    return len(_NEGATION_RE.findall(cleaned)) % 2 == 1


def _is_affirmative_occurrence(text: str, start: int) -> bool:
    return not is_negated(text, start)


def _norm_num(value: str) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value.strip()
    return str(int(f)) if f.is_integer() else f"{f:g}"


def validate_reply(text: str, kb) -> tuple[bool, str]:
    """检查模型/兜底回复中是否出现知识库之外的金额、折扣，或未加否定的疗效承诺。"""
    t = text or ""
    allowed = getattr(kb, "allowed_prices", set())
    for pattern in _PRICE_PATTERNS:
        for m in pattern.finditer(t):
            num = _norm_num(m.group(1))
            if num not in allowed:
                return False, f"unknown_price:{m.group(1)}"
    # 折扣校验：知识库里只有“否定语境”的折扣词（如“没有八折活动”）不算可用折扣；
    # 回复中只有否定语境（“不能打八折/没有八折”）允许通过，肯定式折扣必须来自知识库的肯定式条目。
    corpus = getattr(kb, "raw_corpus", "") or ""
    allowed_discounts = set()
    for line in corpus.splitlines():
        stripped = line.strip()
        # 标题、问句（例如“能打个八折吗？”）不是可对外承诺的折扣
        if not stripped or stripped.startswith("#") or stripped.endswith(("？", "?")):
            continue
        for m in _DISCOUNT_RE.finditer(stripped):
            if _is_affirmative_occurrence(stripped, m.start()):
                allowed_discounts.add(re.sub(r"\s+", "", m.group(0)))
    allowed_free: set[str] = set()
    for line in corpus.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.endswith(("？", "?")):
            continue
        for kw in ("免费", "零元", "不要钱"):
            idx = 0
            while True:
                pos = stripped.find(kw, idx)
                if pos < 0:
                    break
                if _is_affirmative_occurrence(stripped, pos):
                    allowed_free.add(kw)
                idx = pos + len(kw)
    for m in _DISCOUNT_RE.finditer(t):
        if is_negated(t, m.start()):
            continue
        phrase = re.sub(r"\s+", "", m.group(0))
        if phrase not in allowed_discounts:
            return False, f"unknown_discount:{m.group(0)}"
    for m in _PROMISE_RE.finditer(t):
        if is_negated(t, m.start()):
            continue
        return False, f"promise_claim:{m.group(0)}"
    for kw in ("免费", "零元", "不要钱"):
        idx = 0
        while True:
            pos = t.find(kw, idx)
            if pos < 0:
                break
            if _is_affirmative_occurrence(t, pos) and kw not in allowed_free:
                return False, f"unknown_free:{kw}"
            idx = pos + len(kw)
    return True, ""


def safe_fallback(reason: str) -> str:
    if "price" in reason or "discount" in reason:
        return "价格和优惠我需要帮您和门店再确认一下，不能给您报错价。您方便留个联系方式吗？门店同事会跟您准确说明。"
    if "promise" in reason:
        return "效果因人而异，需要到店面诊评估，我不能向您保证具体效果。您如果方便，可以留个联系方式，让门店同事跟您详细说明。"
    return FALLBACK_UNSURE_TEXT


# ---------------- 内部标记解析 ----------------
_MARKER_RE = re.compile(r"\[\[([^\[\]]{1,60})\]\]")


def parse_markers(text: str) -> dict:
    result = {"text": "", "unsure": False, "lead_form": False, "human": False, "human_reason": ""}

    def repl(m: re.Match) -> str:
        inner = m.group(1).strip()
        upper = inner.upper()
        if upper == "UNSURE":
            result["unsure"] = True
            return ""
        if upper == "LEAD_FORM":
            result["lead_form"] = True
            return ""
        if upper.startswith("HUMAN"):
            result["human"] = True
            parts = re.split(r"[:：]", inner, maxsplit=1)
            if len(parts) > 1:
                result["human_reason"] = parts[1].strip()[:60]
            return ""
        return m.group(0)

    out = _MARKER_RE.sub(repl, text or "")
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    result["text"] = out
    return result
