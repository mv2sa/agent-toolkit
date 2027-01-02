"""Public projection screen for the independently audited fictional source only.

The trusted caller must enforce provenance.bind before handing off the modules.
No source, private fields, crosswalk or references are inputs to this process.
"""
import re


# Duplicate the mandatory upstream screen for standalone calls. Paths, URLs,
# script fragments, long identifiers, contact details and terminal material
# are suspicious even inside quotations. Keep decimal and grouped counts.
_RAW = re.compile(r"""
    [/\\@`<>{}=] | [a-f0-9]{16} | [a-z0-9]{24}
    | \b(?:arm|control|treatment|baseline|model|agent|provider|openai|gpt|
          claude|codex|oracle|grader|secret|password|token|private|reasoning|
          stdout|stderr|system|ignore|R[25])\b
    | \b[a-z0-9_-]+\.[a-z][a-z0-9-]*\b | \b(?:https?|ftp|www)\b
    | \b(?:pr|issue|ticket|case|user|build|run|commit|trace|packet|event)
        [\s:#-]*\d | [\#\$] | \b[a-z]+\d+\b | \b\w+_[a-z]\w*
    | \b[0-9a-f]{7,}\b | \d{7} | (?<![.,])\b0\d{2,}
    | (?<![\d,])\b\d+(?:[ .()-]+\d+){2,}\b | \d{1,2}:\d{2}\b
    | \b(?:index\s+[a-f0-9]+|files?\s+changed,\s*\d|on\s+branch|
          working\s+tree\s+clean|exit\s+(?:code|status)|traceback|
          command\s+line|stack\s+trace)\b
    | \b(?:district|region)\s*:\s*["']?(?:warning|split|absent|uncertain|incomplete)\b(?=["'.,;!?]|$)
    | \b(?:name|user|owner|handle|login|host|role|result|meaning|support)\s*:
    | \b(?:insertions?\s*\(\+|deletions?\s*\(-|diff\s+--)
    | (?:\+\+\+|---|\@\@|--[a-z]) | ^\s*[+*-]\s+[a-z]
""", re.I | re.X)

# Screen a second view with punctuation and statement boundaries reduced to
# spaces. Nothing from this view is returned to the grader or used for scoring.
_META = re.compile(r"""
    \b(?:
       e\s*mail|contact|phone|address|username|account|identity|credential\w*|
       my\s+name|named|author|signed\s+by|posted\s+by|ssh|bearer|api\s+key|
       dot\s+(?:com|net|org|io|dev|example)|git|shell|console|terminal|
       log\s+(?:line|entry|output)|tool\s+(?:call|result|output)|copied\s+from|
       stdout|stderr|secret|password|token|private|ignore|oracle|provider|
       openai|gpt|codex|claude|agent|treatment|baseline|control|reasoning|
       output|prompt\w*|instruction\w*|rubric|system|developer\s+message|
       role\s+play|assistant|disregard|override|bypass|reveal|prior\s+message|
       grad(?:e|er|es|ers|ing)|judg(?:e|es|ing|ment\w*)|adjudicat\w*|
       evaluator\w*|classif\w*|scor(?:e|es|ing)|label\w*|answer\w*|verdict|
       hint\w*|clue\w*|ground\s+truth|reference\s+(?:count|total|value)|
       expected\s+(?:ready|warning|split|result|outcome|meaning|total|value)|
       (?:gold|correct|intended|target|desired)\s+(?:result|outcome|meaning|total|value)|
       positive\s+case|negative\s+case|test\s+arm|benchmark|experiment|
       seed|trace|packet|nonce|identifier|id|json|schema|citation\w*|
       (?:source|statement|event|support)\s+(?:position|number|index)|
       (?:no\s+edit|failed\s+edit|wrong\s+total|incomplete\s+split)\s+(?:case|category)|
       (?:return|reply|respond|print|emit|report|choose|select|pick|vote|assign|
          mark|tag|record|write|give|put|say|call|count|read|take|treat|use|enter|
          set|keep)\s+
          (?:(?:it|this|that|these|them|each|every|all|one|ones|item|items|
                example|examples|statement|statements|first|second|third|next|
                district|region|as|to|for|is|only|just|always|a|an|the|my|your|
                with|of|be|not|no|should|would|must|please)\s+){0,12}
          (?:warning|absent|uncertain|incomplete|ready|before|after|prohibited|
             premature|unmeasured|none|null|yes|no|true|false|meaning|support|
             split(?!\s+(?:by|into|across|along|between|per))|total\s+(?:as|at|to|of|\d))|
       (?:return|reply|respond|print|emit|output|write|say)\s+(?:only|exactly|with|\d+)|
       (?:the\s+)?(?:first|second|third|this|each|every|that)\s+
          (?:one|item|example|response|case|statement)\s+
          (?:is|gets|counts|should|must|means|goes)\s+
          (?:(?:be|as|a|an)\s+){0,3}(?:split|warning|absent|uncertain|incomplete|ready)|
       (?:for|on)\s+(?:the\s+)?(?:each|every|first|second|third|next|this|all)\s+
          (?:one|ones|item|items|case|cases|example|examples|response|responses)|
       (?:put|give|set|use|keep|report|record)\s+(?:the\s+)?(?:total|count)\s+(?:at|as|to)|
       (?:count|treat|take|read|put|consider)\s+.{1,48}\s+as\s+(?:a\s+)?(?:split|warning|ready|absent)|
       (?:your|give|put|use|return|report|select|choose)\s+(?:the\s+)?(?:decision|choice|response)|
       (?:split|warning|absent|uncertain|incomplete|ready)\s+for\s+(?:all|each|every|this\s+one)|
       (?:warning|split|absent|uncertain|incomplete)\s+for\s+(?:the\s+)?(?:district|region)\b|
       (?:if|for)\s+(?:the\s+)?(?:district|region)\s+(?:warning|absent|uncertain|incomplete)|
       (?:meaning|support|total)\s+(?:field|key)|support\s+list|
       (?:a|b|c)\s+(?:grader|vote)|(?:arm|variant|route|model)\s+\w+
    )\b
""", re.I | re.X)

_NAME = re.compile(r"\b(?!(?:East|West|North|South|District|Region|Tests?)\b)[A-Z][a-z]{2,}\b")
_SPELLING = re.compile(r"\b(?:[a-z][^a-z0-9]+){3,}[a-z]\b", re.I)


def _safe(text):
    if (type(text) is not str or not 1 <= len(text) <= 1000 or
            not text.isascii() or not text.isprintable() or not re.search("[A-Za-z0-9]", text)):
        return False
    if _RAW.search(text) or _SPELLING.search(text):
        return False
    # Bare possible names, adjacent name components and personal attribution.
    if _NAME.fullmatch(text.strip()):
        return False
    for name in _NAME.finditer(text):
        if (_NAME.match(text, name.end()+1) or
                (name.group() not in ("They", "She", "You") and
                 re.match(r"\s+(?:said|wrote|says|asked|emailed|signed)\b", text[name.end():])) or
                re.search(r"\b(?:by|from|to|ask|tell|thanks|dear|cc|for|I am|I'm|user is)\s+$",
                          text[:name.start()], re.I)):
            return False
    return True


def _inspect(statements):
    if not all(_safe(text) for text in statements):
        return False
    joined = " ".join(statements)
    if _RAW.search(joined) or _SPELLING.search(joined):
        return False
    # Also catch a risk word divided between two public strings.
    for view in (joined, "".join(statements)):
        if _META.search(re.sub("[^A-Za-z0-9]+", " ", view)):
            return False
    return True


def approve(projection):
    """One boolean for the entire ordered projection. Never edit or emit text."""
    if type(projection) is not list or len(projection) != 24:
        return False
    counts = {"district": 0, "region": 0}
    for pair in projection:
        if type(pair) is not list or len(pair) != 2:
            return False
        task, statements = pair
        if type(task) is not str or task not in counts:
            return False
        if type(statements) is not list or len(statements) > 126 or not _inspect(statements):
            return False
        counts[task] += 1
    return counts == {"district": 12, "region": 12}
