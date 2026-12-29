"""无模型 / 模型失败时的本地演示回复：仅从知识库检索结果拼装，不编造。"""
from __future__ import annotations

import re

from .guardrails import FALLBACK_UNSURE_TEXT

_PUNCT = r"[\s!！。.,，~～?？、…]+"
_GREET = re.compile(r"^(?:你好|您好|hi|hello|哈喽|嗨|在吗|有人吗|客服在吗|老板在吗)(?:呀|啊|哈|～|~)?$", re.I)
_THANKS = re.compile(r"^(?:非常|十分)?(?:谢谢|感谢|多谢)(?:你|您)?(?:啦|了|哈|呀)?$|^辛苦了?$|^thanks?(?: you)?$", re.I)
_BYE = re.compile(
    r"^(?:好的?|好吧|行|嗯+|ok|okay|收到|知道了|明白了|没事了|没有了|先这样|再见|拜拜|回头见)"
    r"(?:[，,。\s]*(?:谢谢|感谢|你|您|啦|了))*$",
    re.I,
)

GREET_REPLY = "您好～我是悦颜美肌·皮肤管理的 AI 助手，很高兴为您服务。您是想了解项目价格、看看适合做什么护理，还是想预约到店呢？"
THANKS_REPLY = "不客气～能帮到您就好。如果还想了解项目或预约，随时告诉我。"
BYE_REPLY = "好的，祝您生活愉快～有需要随时找我。"


def _strip_punct(text: str) -> str:
    return re.sub(rf"^{_PUNCT}+|{_PUNCT}+$", "", (text or "").strip())


def smalltalk_reply(text: str) -> str | None:
    t = _strip_punct(text or "")
    if not t:
        return None
    if _GREET.fullmatch(t):
        return GREET_REPLY
    if _THANKS.fullmatch(t):
        return THANKS_REPLY
    if _BYE.fullmatch(t):
        return BYE_REPLY
    return None


def is_smalltalk(text: str) -> bool:
    return smalltalk_reply(text) is not None


def demo_reply(user_text: str, search: dict) -> dict:
    """返回 {text, unsure}。演示模式下只用检索到的知识库正文作答。"""
    st = smalltalk_reply(user_text)
    if st:
        return {"text": st, "unsure": False}
    chunks = search.get("chunks") or []
    if search.get("confident") and chunks:
        top = chunks[0]
        body = (top.get("body") or "").strip()
        if len(body) > 520:
            body = body[:520].rstrip() + "…"
        if body:
            return {"text": body, "unsure": False}
    return {"text": FALLBACK_UNSURE_TEXT, "unsure": True}
