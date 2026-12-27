"""Sentences that tell somebody to change something.

The model is told to give no advice, and now and then it does. These are common wordings, so some
advice is missed, and now and then a plain fact is taken for advice. Nothing is stopped because of it.
"""

from __future__ import annotations

import re

# Words that are nothing else at the start of a sentence, and words that need something behind them: "Clean builds take
# 9 minutes" asks nobody to clean.
_PLAIN = (
    r"delete|remove|purge|wipe|rename|replace|swap|combine|collapse|overwrite|disable|deactivate|turn off|unset"
    r"|uninstall|retire|deprecate|nuke|trash|ditch|scrap|prune|throw|toss|rewrite|regenerate|rebuild|recreate"
    r"|get rid of|rip|take out|take down|comment out|tidy|consolidate|migrate|undo"
)
_DOUBLE = (
    r"drop|clean|clear|empty|move|merge|fold|switch|archive|kill|bin|strip|cut|split|change|edit|update|correct|fix|set"
    r"|reset|revert|bump|raise|lower|shorten|point"
)
_THING = (
    r"(?=\s+(?:the|a|an|that|this|these|those|your|both|all|any|every|each|one|it|them|its|their|out|up|off|everything"
    r"|old|unused|whatever|to)\b|\s+[`\"']|\s+(?-i:[A-Z][A-Z0-9_]+)\b|\s+[\w-]*[_/.(][\w./(]+)"
)
_SAID = rf"(?:(?:{_PLAIN})\b|(?:{_DOUBLE})\b{_THING})"
_CHANGE = rf"(?:{_PLAIN}|{_DOUBLE})"
_CHANGED = (
    r"(?:deleted|removed|dropped|cleaned|cleared|purged|wiped|emptied|moved|renamed|replaced|swapped|merged|combined"
    r"|collapsed|folded|overwritten|disabled|deactivated|switched|turned off|unset|uninstalled|archived|retired"
    r"|deprecated|killed|binned|trashed|ditched|scrapped|stripped|pruned|thrown|tossed|rewritten|regenerated|rebuilt"
    r"|recreated|ripped|taken out|taken down|cut|split|changed|edited|updated|corrected|fixed|reset|reverted|undone"
    r"|bumped|raised|lowered|shortened|tidied|consolidated|migrated)"
)
_CHANGING = (
    r"(?:delet|remov|dropp|clean|clear|purg|wip|empty|mov|renam|replac|swapp|merg|combin|collaps|fold|overwrit|disabl"
    r"|switch|turn|uninstall|archiv|retir|deprecat|kill|scrapp|stripp|prun|throw|rewrit|regenerat|rebuild|cutt|splitt"
    r"|chang|edit|updat|correct|fix|resett|revert|rais|lower|shorten|tidy|consolidat|migrat|gett(?=ing rid))ing"
)
_SOFT = r"(?:(?!not\b|never\b)[\w']+\s+){0,2}?"  # "safely", "all be", but never "not"
_ENGLISH = re.compile(
    "|".join(
        [
            # said to do it: where a sentence begins, or a part of it
            r"(?:^|[,;:.!?]\s+|\s[-\u2013\u2014]\s)(?:(?:and|or|so|but|then|just|please|also|now|simply|first|next|finally"
            rf"|instead|either|maybe|perhaps|go ahead and|feel free to|let's|let us|do)[\s,]+){{0,4}}{_SAID}",
            rf"\b(?:then|just|please|simply|go ahead and|feel free to|let's|let us)\s+{_SAID}",
            # you can, I would, it is safe to
            rf"\b(?:you|we|I|one)(?:'d|\s+(?:can|could|should|may|might|must|would|will want to|need to|have to|want to"
            rf"|ought to|had better))\s+{_SOFT}{_CHANGE}\b",
            rf"\b(?:safe|fine|free|okay|ok|better|best|easier|easiest|simpler|simplest|cleaner|time|worth it|enough"
            rf"|want|remember|forget|sense)\s+to\s+{_SOFT}{_CHANGE}\b",
            # it should be, it needs to go
            r"\b(?:should|can|could|may|must|ought to|needs? to|has to|have to|deserves? to|wants? to)\s+"
            rf"{_SOFT}(?:be|get)\s+{_SOFT}{_CHANGED}\b",
            r"\b(?:should|can|could|may|must|ought to|needs? to|has to|have to)\s+(?:(?!not\b|never\b)\w+\s+)?go\b"
            r"(?=\s*(?:[.,;!?]|$|as soon|once|when|too|now|away))",
            rf"\b(?:needs?|worth|suggest|recommend|consider|try|start by|how about|what about|propose|advise)\s+"
            rf"(?:(?!not\b)\w+\s+)?{_CHANGING}\b",
            rf"\b(?:suggest|recommend|propose)\s+(?:that\s+)?(?:you|we)\s+{_SOFT}{_CHANGE}\b",
            r"\b(?:candidate|safe|due|overdue|ready) for (?:removal|deletion|a clean-?up|a rewrite)\b",
            r"\bno (?:need|reason|point)\s+(?:to|in)\s+keep|\b(?:don't|do not|needn't|no longer)\s+(?:\w+\s+)?"
            r"(?:keep|need)\s+(?:both|two|the (?:old|second|other))\b",
        ]
    ),
    re.I,
)
_ZH = (
    r"(?:删|移除|去掉|去除|拿掉|清理|清空|清掉|清除|移走|移到|移开|挪|搬|改名|重命名|改成|改为|改回|改掉|改一下|改到|调成|调到|换成|换掉"
    r"|替换|覆盖|合并|合成|下线|下掉|下架|停掉|停用|停了|禁用|关掉|关闭|卸掉|卸载|摘掉|摘出|隐藏|归档|重建|重写|重新生成|撤掉|扔掉|丢掉|砍掉"
    r"|拆成|拆开|拆掉|缩短|精简|废弃|作废|注释掉|统一成|更新|改(?=\s*[`A-Za-z_/.]|这|那|配置|默认))"
)
_IN = r"[^，。；！？,;]"
_DONE = r"(?:的|过|了(?!吧|就|再|重|它|算))"
_CHINESE = re.compile(
    "|".join(
        [
            rf"(?<![不别])(?:可以|建议|应该|应当|需要|最好|记得|不如|干脆|直接|顺手|麻烦|尽快|不妨|请|得|该|要|(?<![^，。；！？,;\s])先)"
            rf"(?!{_IN}{{0,3}}(?:不|别|会)){_IN}{{0,30}}?{_ZH}(?!{_DONE})",
            rf"(?<!不)(?:可以|应该|得|该)(?:(?![不别会]){_IN}){{0,30}}?{_ZH}了(?=$|[，。；！？,;])",
            rf"(?:^|[，。；！？,;])(?:(?![会被已]){_IN}){{0,12}}把[^会被已，。；！？;]{{1,60}}?{_ZH}(?!{_DONE})",
            rf"{_ZH}(?:(?!会){_IN}){{0,60}}(?:吧|就行|就好|即可|就可以|就够|再说)",
            rf"(?:^|[，。；！？,;]\s*){_ZH}{_IN}{{0,20}}?(?:重新|会(?:更|清楚|干净|好|快|省|稳))",
            r"(?:可以|就)?不要了吧?(?=$|[，。；！？,;])|留着(?:也)?没(?:用|意义|必要)",
            r"没必要(?:再)?(?:留|保留|跑|存)|不用(?:再)?(?:留|保留)|不必(?:再)?留|留一份就够",
        ]
    )
)
_FACT = re.compile(r"(?:会|被|已经|已|从不|不会|没有|自动|默认|只|曾)[^，。；！？,;]{0,24}$")


def advises(sentence: str) -> bool:
    if _ENGLISH.search(sentence):
        return True
    return any(not _FACT.search(sentence[: hit.start()]) for hit in _CHINESE.finditer(sentence))
