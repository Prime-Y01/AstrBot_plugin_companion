"""Conservative, local heuristics for selecting one Chinese chat statement."""

from __future__ import annotations

import re


# Keep the terminator with each sentence so questions can be discarded as a unit.
_SENTENCE = re.compile(r"((?:[^。！？!?；;\r\n.]|(?<=\d)\.(?=\d))+)([。！？!?；;.]*)")
_REMEMBER = re.compile(r"^(?:请|请你|帮我)?记住[：:，,\s]*")
_GREETING = re.compile(r"^(?:你好呀?|您好|早上好|晚上好|晚安|嗨|哈喽|谢谢你?)(?:[啊呀啦哦~～\s]*[，,]\s*)")
_QUESTION = re.compile(
    r"(?:[吗嘛呢么][呀啊哦]?$|是否|能否|可否|有无|为何|如何|为什么|怎么|怎样|什么|谁|哪里|哪儿|哪[个些位家天种本]|几[点时号岁个次天]|多少|多久|多大|多远|[哪啥几][呀啊哦]?$|"
    r"有没有|([\u3400-\u9fff])[不没]\1|可不可以|喜不喜欢|(?<!我)还是.+$)"
)
_DIRECTIVE = re.compile(
    r"^(?:[/／]|请(?!假)|麻烦|劳驾|拜托|(?:你们?|大家)?(?:先帮|帮我|给我|替我|记得|记住|不要|别|务必|必须|快点|赶紧)|"
    r"(?:告诉|提醒|教教|介绍|解释|分析|总结|列出|推荐|查查|查一下|说说|看看|试试|打开|关闭|删除|把|让)|"
    r"(?:你们?|大家)(?:先|来|去|把|说说|看看|试试|(?:能|可以)(?:帮|给|替|告诉))|如果|假如|要是|希望你)|[吧呗]$"
)
_COMMAND_SUBJECT = re.compile(r"^(?:说|写|找|查|看|选|挑|列|推荐|介绍|描述|比较|猜|解释|告诉)(?:一下|一说|一写|一找|一查|一看|一选|一猜|一讲|出|说|写|找|查|看|选|挑|猜|给我|一个|个|一份|一段)")
# These cues occur *after* an open-class subject or topic. Aspect particles
# also cover unfamiliar verbs, e.g. “院里的栀子开了三朵”.
_PREDICATE = re.compile(
    r"(?:是|有|在|叫|姓|属于|位于|喜欢|讨厌|偏爱|习惯|过敏|害怕|打算|计划|答应|约定|负责|擅长|需要|住|想|怕|爱|养|会|能|"
    r"每天|每晚|每周|经常|总是|正在|已经|很|特别|比较|不太|来自|搬到|毕业于|从事|工作于|读书|上班|下班|开花|开门|关门|吃|喝|"
    r"容易|常去|常|要|准备|戴|穿|留|长|喝|抽|做|用|"
    r"今年(?=[零一二两三四五六七八九十百\d]+岁)|[\u3400-\u9fff][了过着])"
)
_SUBJECT = re.compile(r"[\w·-]+(?:\s+[\w·-]+)*\Z")


def first_statement(text: str) -> str | None:
    """Return the first eligible sentence, preserving its wording without terminators."""
    for match in _SENTENCE.finditer(text):
        sentence, ending = match.groups()
        if '?' in ending or '？' in ending:
            continue
        sentence = _GREETING.sub('', sentence.strip(), count=1)
        if not sentence or len(sentence) > 240:
            continue
        remember = _REMEMBER.match(sentence)
        body = sentence[remember.end():].strip() if remember else sentence
        if _QUESTION.search(body) or _DIRECTIVE.search(body) or _COMMAND_SUBJECT.match(body):
            continue
        short = sum(char.isalnum() for char in body) < 4
        if remember and not short:
            return sentence
        for cue in _PREDICATE.finditer(body):
            subject = body[:cue.start()].strip()
            complement = body[cue.end():].strip()
            if not subject or not _SUBJECT.fullmatch(subject):
                continue
            if complement.startswith('的') or subject.startswith(('关于', '有关', '谢谢', '感谢', '祝你')):
                continue
            if short and (subject != '我' or not complement.isalnum()):
                continue
            if complement and any(char.isalnum() for char in complement):
                return sentence
            if not complement and (cue.group().endswith(('了', '过', '着', '过敏'))
                                   or cue.group() in ('上班', '下班', '读书', '开花', '开门', '关门')):
                return sentence
    return None
