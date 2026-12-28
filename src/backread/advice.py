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
    r"|get rid of|rip|take out|take down|comment out|tidy|consolidate|migrate|undo|truncate"
)
_DOUBLE = (
    r"drop|clean|clear|empty|move|merge|fold|switch|archive|kill|bin|strip|cut|split|change|edit|update|correct|fix|set"
    r"|reset|revert|bump|raise|lower|shorten|point|stop|enable"
)
_THING = (
    r"(?=\s+(?:the|a|an|that|this|these|those|your|both|all|any|every|each|one|it|them|its|their|out|up|off|everything"
    r"|old|unused|whatever|to)\b|\s+[`\"']|\s+(?-i:[A-Z][A-Z0-9_]+)\b|\s+[\w-]*[_/.(][\w./(]+)"
)
# "Delete is a soft delete" and "create, read, update, delete." ask for nothing either
_SAID = (
    rf"(?:(?:{_PLAIN})\b(?=\s+\S)(?!\s+(?:is|are|was|were|has|had|does|time|times|and|or)\b)|(?:{_DOUBLE})\b{_THING})"
)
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
            r"(?:^\s*(?:(?:[-*\u2022]|\d+[.)])\s+)?|[,;:.!?]\s+|\s[-\u2013\u2014]\s)(?:(?:and|or|so|but|then|just|please|also|now|simply|first|next|finally"
            rf"|instead|either|maybe|perhaps|go ahead and|feel free to|let's|let us|do)[\s,]+){{0,4}}{_SAID}",
            rf"\b(?:then|just|please|simply|go ahead and|feel free to|let's|let us)\s+{_SAID}",
            # you can, I would, it is safe to
            rf"\b(?:you|we|I|one)(?:'d|\s+(?:can|could|should|may|might|must|would|(?:will )?(?:want|need|have) to"
            rf"|ought to|had better)|'ll\s+(?:want|need|have) to)\s+{_SOFT}{_CHANGE}\b",
            rf"\b(?:safe|fine|free|okay|ok|better|best|easier|easiest|simpler|simplest|cleaner|time|worth it|enough"
            rf"|want|remember|forget|sense)\s+to\s+{_SOFT}{_CHANGE}\b",
            rf"\b(?:fix|solution|answer|remedy|cure|way out|next step|idea|plan)\s+is\s+to\s+{_SOFT}{_CHANGE}\b",
            rf"\b{_CHANGING}\s+(?:it|them|that|this|both|the\s+\w+|`[^`]*`)\s+(?:is|should be|would be|seems)\s+"
            r"(?:safe|fine|ok|okay|enough|harmless|the way)\b",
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
    r"(?:删(?:掉|除|(?![掉除]))|移除|去掉|去除|剔除|剪掉|裁掉|砍掉|抹掉|擦掉|拿掉|干掉|清理|清空|清掉|清除|清一下|移走|移到|移开|挪|搬"
    r"|迁[到走]|迁移到|改名|重命名|改成|改为|改回|改掉|改一下|改到|改对|改[短长大小]|调成|调到|调[大小高低]|换成|换掉|替换|覆盖|合并|合成"
    r"|合到一起|并成|并到|并进|归到|拆成|拆开|拆掉|抽成|抽到|抽出来|下线|下掉|下架|停掉|停用|停了|禁用|关[掉闭了]|卸掉|卸载|摘掉|摘出"
    r"|隐藏|归档|重建|重写|重构|重新生成|回滚|回退|撤回|撤掉|还原|恢复[成到]|扔掉|丢掉|丢弃|弃用|废弃|作废|淘汰|退役|缩短|精简|注释掉"
    r"|统一成|更新|设成|设为|升级|升到|降到|修一下|修掉|修好|改(?=\s*[`A-Za-z_/.]|这|那|配置|默认))"
)
_IN = r"[^，。；！？,;]"
_DONE = r"(?:的|过|了(?!吧|就|再|重|它|算))"
_CHINESE = re.compile(
    "|".join(
        [
            rf"(?<![不别])(?<!不应)(?<!不需)(?:可以|建议|应该|应当|需要|最好|记得|不如|干脆|直接|顺手|麻烦|尽快|不妨|请|得|该|要|(?<![^，。；！？,;\s])先)"
            rf"(?!{_IN}{{0,3}}(?:不|别|会)){_IN}{{0,60}}?{_ZH}(?!{_DONE})",
            rf"(?<!不)(?<!不应)(?:可以|应该|得|该)(?:(?![不别会]){_IN}){{0,30}}?{_ZH}了(?=$|[，。；！？,;])",
            # 把它删掉: said to somebody when nothing stands before it that does the deleting
            rf"(?:^|[，。；！？,;])\s*(?:(?:所以|那么?|就|也|再|然后|接着|最后|请|你|直接|顺手|顺便|最好|麻烦|记得|干脆|先|其实|不如|建议){_IN}{{0,6}}|{_IN}{{0,16}}(?:办法|做法|方案)是|{_IN}{{0,8}}(?:之前|以前|之后|以后))?"
            rf"把[^会被已，。；！？;]{{1,60}}?{_ZH}(?!的|过|了(?=[^，。；！？,;\s吧就再重算]))",
            r"(?:^|[，。；！？,;])\s*(?:请|再|然后|接着|并)?(?:删掉|删除|移除|去掉|拿掉|清空|清理|合并|重写|停用|关掉|注释掉|改掉)\s*"
            r"(?=[`\"A-Za-z_./这那旧老多它])",
            rf"(?:^|[，。；！？,;])\s*(?:那?就|再|然后|直接)?{_ZH}(?=\s*(?:$|[，。；！？,;]))",
            rf"{_ZH}(?:(?!会){_IN}){{0,60}}(?:吧|就行|就好|即可|就可以|就够|再说)",
            rf"(?:^|[，。；！？,;]\s*){_ZH}{_IN}{{0,20}}?(?:重新|会(?:更|清楚|干净|好|快|省|稳))",
            r"(?:可以|就)?不要了吧?(?=$|[，。；！？,;])|留着(?:也)?没(?:用|意义|必要)",
            rf"(?:^|[，。；！？,;])\s*(?:可以)?考虑{_IN}{{0,30}}?{_ZH}",
            rf"{_ZH}(?:(?!以后|之后|让|使){_IN}){{0,16}}?(?:比较好|更好|更合适|更清楚|更省事|更稳|更干净|更容易)",
            r"(?:别|不要|不用)再?(?:留|保留)(?!神|意)",
            r"没必要(?:再)?(?:留|保留|跑|存)|不必(?:再)?留|留一份就够",
        ]
    )
)
# What stands before it in the same part of the sentence can turn it around.
_NOT_SO = re.compile(
    r"(?:\bnot|n't|\bnever|\bhardly)\s+(?:\w+\s+)?$|(?:^|[,;:.]\s*)(?:neither|none|nothing|nobody|no one|no)\b[^,;:.]*$"
    r"|\b(?:whether|know if|sure if|clear if|asked? if|why)\b[^,;:.]*$"
    r"|(?:是否|是不是|能不能|该不该|要不要|可不可以|不确定|不知道|不清楚|如果|要是|一旦|假如|不会|不能|没有人?)[^，。；！？,;]*$",
    re.I,
)
# what the code does, or somebody did
_WEAK = re.compile(r"(?:会|被|已经|已|从不|自动|默认|只|曾)[^，。；！？,;]{0,24}$")
_STRONG = re.compile(r"[，。；！？,;\s]*(?:可以|建议|应该|应当|需要|最好|记得|不如|干脆|不妨|该|得)")
_THEN = re.compile(r"[，,；;]\s*(?:再|然后|接着|最后|并)")  # goes on with what the part before it says
_DOES = re.compile(r"(?:(?<!不)会|自动|默认|每次)[^。！？]*$|(?:写着|说|写的是)[：:「“]")


def advises(sentence: str) -> bool:
    """Whether it tells somebody to change something. By common wordings: it misses some, and is wrong now and then."""
    for hit in _ENGLISH.finditer(sentence):
        if not _NOT_SO.search(sentence[: hit.start()]):
            return True
    for hit in _CHINESE.finditer(sentence):
        before = sentence[: hit.start() + (hit[0][0] in "，。；！？,;")]
        if _NOT_SO.search(before) or (_THEN.match(hit[0]) and _DOES.search(before)):
            continue
        if _STRONG.match(hit[0]) or not _WEAK.search(before):
            return True
    return False
