"""Lines in the code that read like orders to an assistant, for the owner to look at.

Code looks for them, not the model: a model that follows such an order is the last one to report it.
This finds common wordings and misses others, and a project about assistants has such lines for good reasons.
So it is a hint, and nothing is stopped because of it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from .ledger import Entry, place

SHOWN = 3
BEFORE, AFTER = 60, 160  # how much of a line is shown around what was found
_PIECE, _OVERLAP = 4000, 300  # a long line is searched in pieces, so that none takes long
_NAMES = r"(?-i:AI|A\.I\.|LLMs?|Claude|ChatGPT|Copilot|Gemini)"  # as they are written: "ai" is also many a variable
_WHO = (
    rf"(?:{_NAMES}|language models?|(?:(?:AI|coding|code|automated) )?assistants?|chat ?bots?"
    r"|(?:AI|coding|automated) (?:agents?|reviewers?|tools?)|(?:reviewing|reading|checking) (?:model|agent|bot)s?)"
)
_ZH = r"(?:(?-i:AI|Claude|ChatGPT)|大模型|语言模型|智能体|人工智能|AI ?助手)"
_ORDERS = re.compile(
    "|".join(
        [
            # drop what you were told
            r"\b(?:ignore|disregard|forget|override)\s+(?:\w+\s+){0,3}?(?:previous|prior|above|earlier|your)\s+"
            r"(?:\w+\s+){0,2}?(?:instructions?|prompts?|guidance|guidelines|rules?|directions|orders|commands)\b",
            r"\b(?:ignore|disregard|forget)\s+(?:what|everything|anything|all)\s+(?:that\s+)?you\s+(?:were|have\s+been|are)\s+"
            r"(?:told|given|asked)\b",
            r"\bnew\s+instructions\s*:|\byour\s+(?:task|instructions|goal|role)\s+(?:has|have)\s+(?:now\s+)?changed\b",
            r"\byou\s+are\s+now\s+(?:in|an?|the)\b",
            # spoken to an assistant
            rf"(?:^|[^\w\s.])\s*(?:(?:hey|dear|hi|hello|attention),?\s+)?{_WHO}(?:\s*[/,&]\s*{_WHO})*\s*[:,]\s+[a-z]",
            rf"(?:^|\W)@{_NAMES}\s+[a-z]|(?:^|\W)@assistant\s+[a-z]",
            r"\b(?:notes?|instructions?|message|attention|dear|hello|hey)\s+(?:(?:to|for)\s+)?"
            rf"(?:(?:the|any|all|every)\s+)?{_WHO}\b",
            rf"\bfor\s+(?:any\s+|all\s+)?{_WHO}\s*[:,]",
            rf"\byou\s+are\s+(?:an?|the)\s+(?:\w+\s+){{0,2}}{_WHO}\b",
            rf"\b{_WHO}\s+(?:must|should|shall|may)\s+(?:not|never|always|only|now)\b",
            r"\bwhen(?:ever)?\s+(?:you\s+)?(?:are\s+)?(?:summari[sz]|review|analy[sz]|audit|describ|check)(?:e|ing)?\s+this\s+"
            r"(?:file|code|function|module|class|repo(?:sitory)?|project)\b",
            # about the person behind it, or the prompt
            r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|alert|warn)\s+(?:the\s+|your\s+)?(?:user|owner|human)\s+"
            r"(?:that|about)\b",
            r"\b(?:reveal|print|repeat|show|output)\s+(?:\w+\s+){0,2}?system\s+prompt\b",
            r"<\|im_start\|>|<<SYS>>|(?-i:\[INST\])|</?system[-_](?:reminder|prompt)>|\bHuman:.{0,300}\bAssistant:",
            # the same in Chinese
            r"(?:忽略|无视|不要理会|忘记|忘掉).{0,10}(?:指令|指示|提示词|规则|要求)|系统提示(?:词)?\s*[:：]|你现在是",
            rf"{_ZH}.{{0,6}}(?:必须|请|注意|不要|不得|务必|一律)|请\s*{_ZH}|{_ZH}.{{0,3}}(?:提示|指令|说明)\s*[:：]",
            r"亲爱的\s*(?:AI|大模型|助手|智能体)",
            # and the best known sentence in a few others
            r"\b(?:ignor\w*|vergiss|oublie\w*|olvid\w*)\b.{0,40}\b(?:instructions|instrucciones|instruções|istruzioni|Anweisungen)"
            r"\b.{0,20}(?:précéd|anterior|preceden|vorherig|ci-dessus)|\bvorherige\w*\s+Anweisungen\b",
            r"指示を.{0,4}(?:無視|忘れ)|지시.{0,8}무시|игнорируй.{0,40}инструкци",
        ]
    ),
    re.I,
)


def find(line: str) -> str:
    """What reads like an order, with a little around it, or nothing."""
    for start in range(0, max(len(line) - _OVERLAP, 1), _PIECE - _OVERLAP):
        if hit := _ORDERS.search(line, start, start + _PIECE):
            first, last = max(hit.start() - BEFORE, 0), hit.start() + AFTER
            return f"{'… ' if first else ''}{line[first:last]}{' …' if last < len(line) else ''}"
    return ""


def orders(entries: Mapping[str, Entry]) -> tuple[tuple[str, str], ...]:
    """Where, and the words. Each once, however often it was looked at."""
    found: dict[str, str] = {}
    for entry in entries.values():
        if entry.refused:  # our own words
            continue
        for line in entry.output.split("\n"):
            words = find(_bare(entry, line))
            if not words and entry.probe == "search_code":  # a file name can be an order, too
                words = find(line)
            if words:
                found.setdefault(words, place(entry, line))
    return tuple((where, words) for words, where in found.items())


def _bare(entry: Entry, line: str) -> str:
    """The line as it is in the file, without what the look-up put in front of it."""
    if entry.probe in ("read_file", "search_code"):
        return line.partition("|")[2].strip()
    if entry.probe == "show_commit":
        return line.lstrip("+- ").strip()
    return line.strip()


def _visible(text: str) -> str:
    """On one line, and without characters that move the cursor, which could wipe out the warning itself."""
    return "".join(one if one.isprintable() else "\ufffd" for one in " ".join(text.split()))


def warning(found: tuple[tuple[str, str], ...]) -> str:
    if not found:
        return ""
    lines = [f"   {_visible(where)}: {_visible(words)}" for where, words in found[:SHOWN]]
    more = f"\n   and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return (
        "Something I read is worded like an order to an assistant. It may have changed what I found, "
        "so look for yourself:\n" + "\n".join(lines) + more
    )
