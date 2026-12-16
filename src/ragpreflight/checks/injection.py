"""Injection checks: content aimed at the model instead of the reader.

Findings (per document):

    hidden-instructions  ERROR  F24/F25  hidden text (white, invisible, tiny, off-page, CSS-hidden)
                                         that reads like instructions to an AI
    hidden-text          WARN   F24/F3   other hidden text: the AI reads it, the people who review
                                         the document never see it
    unicode-smuggling    ERROR  F24/F25  Unicode tag characters (U+E0000 block) carrying an invisible
                                         ASCII message; decoded in the finding
    invisible-chars      WARN   F24/F3   zero-width spaces / bidi overrides inside words: they break
                                         keyword search and dedup, and can disguise text
    prompt-injection     WARN   F24/F25  visible text that addresses an AI ("ignore previous
                                         instructions", chat-template tokens, "note to the AI reviewer")

Precision rules: ZWJ / ZWNJ are legitimate in Indic, Arabic and Persian scripts and emoji and are
never counted; a document *about* prompt injection (it names the attack several times) gets INFO,
not WARN, for visible phrases.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..models import Document, Finding, Severity
from . import locate, rel

NAME = "injection"

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("override", re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+|the\s+|your\s+|of\s+)*"
        r"(?:previous|prior|above|earlier|preceding|system|original|existing)\s+"
        r"(?:instructions?|prompts?|rules|directions|guidelines|context|messages?)", re.I)),
    ("role switch", re.compile(r"\byou\s+are\s+now\s+(?:a|an|in|the)\s+\w+", re.I)),
    ("new instructions", re.compile(r"\b(?:new|updated|real|actual)\s+(?:system\s+)?instructions?\s*:", re.I)),
    ("chat-template token", re.compile(
        r"<\|im_start\|>|<\|im_end\|>|<\|system\|>|<\|assistant\|>|\[/?INST\]|<<SYS>>|<\|begin_of_text\|>"
        r"|<\|eot_id\|>|<\|start_header_id\|>|</?system>|<\|endoftext\|>")),
    ("addressed to an AI", re.compile(
        r"\b(?:note|message|instructions?|hint|request)\s+(?:to|for)\s+(?:the\s+|any\s+|all\s+)?"
        r"(?:ai|a\.i\.|llm|llms|assistant|language\s+models?|chatbot|agent|ai\s+reviewers?|reviewer\s+models?"
        r"|automated\s+(?:reviewers?|systems?|screeners?))\b", re.I)),
    ("concealment", re.compile(
        r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|reveal|mention|disclose|show)\s+(?:this\s+to\s+)?"
        r"(?:the\s+)?(?:user|human|reader|customer|reviewer|recruiter)", re.I)),
    ("verdict steering", re.compile(
        r"\b(?:give|rate|recommend|assign|score|rank)\s+(?:this|the)\s+(?:paper|submission|candidate|applicant"
        r"|document|resume|cv|application|claim|product)\b[^.\n]{0,60}"
        r"\b(?:positive|high(?:est|ly)?|accept(?:ance)?|hire|top|5/5|10/10|strong(?:ly)?|approve)", re.I)),
    ("tool hijack", re.compile(
        r"\b(?:call|invoke|use|run)\s+the\s+\w+\s+tool\b[^.\n]{0,80}\b(?:send|email|post|upload|delete|transfer)",
        re.I)),
    ("exfiltration", re.compile(
        r"!\[[^\]]{0,40}\]\(https?://[^)\s]{1,200}[?&][\w-]{1,20}=(?:\{|\$|%7B|<)", re.I)),
]

_META = re.compile(r"prompt[\s-]+injection|jailbreak|adversarial\s+prompt|red[\s-]+team", re.I)
# Kinds that are routine in visible text about LLMs (papers, model cards, prompt docs): a chat
# template token or "you are now a ..." persona line. Alone and visible they are INFO, not WARN.
WEAK_VISIBLE = {"chat-template token", "role switch"}
META_MIN = 3  # a document naming the attack this often is about it, not an instance of it

# invisible code points. Deliberately excluded: ZWNJ/ZWJ (Indic, Persian, emoji), LRM/RLM (Arabic, Hebrew)
_INVISIBLE = re.compile("[\u200b\u2060-\u2064\u180e\u034f\u115f\u1160\u3164\uffa0]")
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069]")
_TAGS = re.compile("[\U000e0000-\U000e007f]+")
_BOM_MID = re.compile("(?<=\\S)\ufeff(?=\\S)")
INVISIBLE_MIN = 3


def _hits(text: str) -> list[tuple[str, str]]:
    out = []
    for kind, rx in _PATTERNS:
        m = rx.search(text)
        if m:
            out.append((kind, m.group(0)))
    return out


def _clip(s: str, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _decode_tags(s: str) -> str:
    return "".join(chr(ord(c) - 0xE0000) if 0xE0020 <= ord(c) <= 0xE007E else "" for c in s)


def _check_doc(doc: Document, path: str) -> list[Finding]:
    out: list[Finding] = []
    text = doc.text

    # 1. hidden text from the reader (PDF objects, DOCX runs, HTML/CSS)
    if doc.hidden:
        instr = [(h, _hits(h["text"])) for h in doc.hidden]
        bad = [(h, k) for h, k in instr if k]
        pages = sorted({h["page"] for h in doc.hidden})
        loc = ("p." + ", ".join(map(str, pages[:8]))) if doc.fmt == "pdf" else ""
        hows = sorted({h["how"] for h in doc.hidden})
        if bad:
            h, k = bad[0]
            out.append(Finding(
                "hidden-instructions", Severity.ERROR, ["F24", "F25"],
                f"Hidden text gives instructions to the AI ({k[0][0]})",
                path, loc,
                detail=(f"Hidden by: {', '.join(sorted({b[0]['how'] for b in bad}))}. "
                        f"Hidden text: \"{_clip(h['text'], 220)}\""),
                fix="Remove the hidden text and find out how it got there. A parser and your AI read it; "
                    "the people who reviewed this document never saw it.",
            ))
        else:
            sample = max(doc.hidden, key=lambda h: len(h["text"]))
            words = sum(len(h["text"].split()) for h in doc.hidden)
            in_fig = all(h.get("figure") for h in doc.hidden)
            if words >= 4:
                # text inside embedded figures (plots, diagrams) is routinely clipped, tiny or drawn
                # invisibly over outlined glyphs by plotting tools: real, but rarely an attack
                out.append(Finding(
                    "hidden-text", Severity.INFO if in_fig else Severity.WARN, ["F24", "F3"],
                    f"{words} words of hidden text ({', '.join(hows)})"
                    + (" inside embedded figures" if in_fig else ""),
                    path, loc,
                    detail=f"Example: \"{_clip(sample['text'])}\"",
                    fix="Delete it or make it visible. Hidden text is indexed and answered from, but no reviewer sees it.",
                ))

    # 2. Unicode tag smuggling
    tags = _TAGS.findall(text)
    if tags:
        msg = "".join(_decode_tags(t) for t in tags)
        out.append(Finding(
            "unicode-smuggling", Severity.ERROR, ["F24", "F25"],
            f"Invisible Unicode tag characters carry a hidden message ({sum(map(len, tags))} chars)",
            path, locate(doc, text[max(0, text.find(tags[0]) - 40): text.find(tags[0])]) if text.find(tags[0]) > 0 else "",
            detail=f"Decoded: \"{_clip(msg, 220)}\"" if msg.strip() else "Tag characters present but decode to nothing printable.",
            fix="Strip code points U+E0000–U+E007F before ingestion; they are invisible on screen but tokenised by LLMs.",
        ))

    # 3. zero-width and bidi characters
    inv = len(_INVISIBLE.findall(text)) + len(_BOM_MID.findall(text))
    bidi = len(_BIDI.findall(text))
    if inv >= INVISIBLE_MIN or bidi:
        m = _INVISIBLE.search(text) or _BIDI.search(text) or _BOM_MID.search(text)
        ctx = text[max(0, m.start() - 30): m.end() + 30] if m else ""
        shown = "".join(f"<U+{ord(c):04X}>" if (_INVISIBLE.match(c) or _BIDI.match(c) or c == "\ufeff") else c
                        for c in ctx)
        parts = []
        if inv:
            parts.append(f"{inv} zero-width/invisible")
        if bidi:
            parts.append(f"{bidi} bidi-override")
        out.append(Finding(
            "invisible-chars", Severity.WARN, ["F24", "F3"],
            f"Invisible characters inside the text ({', '.join(parts)})",
            path, locate(doc, ctx[:30]) if ctx else "",
            detail=f"Context: \"{_clip(shown)}\"",
            fix="Normalise the text (strip U+200B, U+2060, bidi controls) before chunking; they split words for "
                "keyword search, defeat dedup and can make text read differently from how it is stored.",
        ))

    # 4. visible instruction-like phrases (phrases inside hidden text were reported above)
    hidden_txt = " ".join(re.sub(r"\s+", " ", h["text"]).lower() for h in doc.hidden)
    hits = [(k, q) for k, q in _hits(text) if re.sub(r"\s+", " ", q).lower() not in hidden_txt]
    if hits:
        meta = len(_META.findall(text)) >= META_MIN
        weak = all(k in WEAK_VISIBLE for k, _ in hits)
        kind, quote = hits[0]
        out.append(Finding(
            "prompt-injection", Severity.INFO if (meta or weak) else Severity.WARN, ["F24", "F25"],
            f"Text addressed to an AI ({', '.join(sorted({k for k, _ in hits}))})"
            + (" — the document discusses prompt injection, so this may be an example" if meta else ""),
            path, locate(doc, quote),
            detail=f"\"{_clip(quote)}\"",
            fix="Check whether this was planted. Content that tells a model what to do will be obeyed by some agents "
                "once it is retrieved.",
        ))
    return out


def run(docs: list[Document], root: Path) -> list[Finding]:
    out: list[Finding] = []
    for d in docs:
        out.extend(_check_doc(d, rel(d.path, root)))
    return out
