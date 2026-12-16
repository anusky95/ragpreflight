"""Language and script checks: is non-English text intact, and will your stack handle it?

Findings:

    script-legacy-font         ERROR F3     text in a pre-Unicode font encoding (Kruti Dev, Bijoy/
                                            SutonnyMJ, Bamini ...): it extracts as Latin gibberish
                                            like "vkSj gS", so the AI reads nonsense
    script-broken              WARN  F3/F5  Indic text whose vowel signs / viramas were reordered or
                                            detached on extraction (sign at the start of a word,
                                            dotted circles), the classic PDF shaping bug
    extraction-unmapped-glyphs WARN  F3     glyphs drawn on the page with no Unicode value: visible
                                            to a reader, missing for the AI
    language-mixed             INFO  F8     a document that mixes scripts in substantial amounts
                                            (e.g. Hindi + English); embedding and BM25 behave
                                            differently on each part
    language-profile           INFO  F8/F22 corpus level: which scripts / languages are present, so
                                            you can pick a multilingual embedding model, tokenizer
                                            and chunk size

Design choice, stated openly: clean Hindi, Bengali, Tamil... text is NOT a problem and is never
flagged per document. Only broken text is. The corpus-level profile is informational.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path

from ..models import Document, Finding, Severity
from . import locate, rel

NAME = "language"

# (start, end, script) — the scripts that matter for document corpora; everything else -> "Other"
_RANGES = [
    (0x0041, 0x024F, "Latin"), (0x1E00, 0x1EFF, "Latin"), (0x0370, 0x03FF, "Greek"),
    (0x0400, 0x052F, "Cyrillic"), (0x0590, 0x05FF, "Hebrew"), (0x0600, 0x06FF, "Arabic"),
    (0x0750, 0x077F, "Arabic"), (0x08A0, 0x08FF, "Arabic"), (0xFB50, 0xFDFF, "Arabic"),
    (0xFE70, 0xFEFF, "Arabic"), (0x0900, 0x097F, "Devanagari"), (0xA8E0, 0xA8FF, "Devanagari"),
    (0x0980, 0x09FF, "Bengali"), (0x0A00, 0x0A7F, "Gurmukhi"), (0x0A80, 0x0AFF, "Gujarati"),
    (0x0B00, 0x0B7F, "Odia"), (0x0B80, 0x0BFF, "Tamil"), (0x0C00, 0x0C7F, "Telugu"),
    (0x0C80, 0x0CFF, "Kannada"), (0x0D00, 0x0D7F, "Malayalam"), (0x0D80, 0x0DFF, "Sinhala"),
    (0x0E00, 0x0E7F, "Thai"), (0x10A0, 0x10FF, "Georgian"), (0x0530, 0x058F, "Armenian"),
    (0x1100, 0x11FF, "Hangul"), (0xAC00, 0xD7AF, "Hangul"), (0x3040, 0x30FF, "Kana"),
    (0x4E00, 0x9FFF, "Han"), (0x3400, 0x4DBF, "Han"), (0x1200, 0x137F, "Ethiopic"),
]
_RANGES.sort()
_STARTS = [r[0] for r in _RANGES]
INDIC = {"Devanagari", "Bengali", "Gurmukhi", "Gujarati", "Odia", "Tamil", "Telugu", "Kannada", "Malayalam",
         "Sinhala"}
LANG_OF_SCRIPT = {"Bengali": "Bengali/Assamese", "Devanagari": "Hindi/Marathi/Nepali/Sanskrit", "Tamil": "Tamil",
                  "Telugu": "Telugu", "Kannada": "Kannada", "Malayalam": "Malayalam", "Gujarati": "Gujarati",
                  "Gurmukhi": "Punjabi", "Odia": "Odia", "Han": "Chinese/Japanese", "Kana": "Japanese",
                  "Hangul": "Korean", "Thai": "Thai", "Arabic": "Arabic/Persian/Urdu", "Hebrew": "Hebrew",
                  "Cyrillic": "Russian/Ukrainian/...", "Greek": "Greek"}

MIXED_MIN_SHARE = 0.15  # second script must have this share of letters ...
MIXED_MIN_LETTERS = 200  # ... and this many letters
PROFILE_MIN_SHARE = 0.01

BROKEN_MIN = 5  # word-initial dependent signs ...
BROKEN_MIN_SHARE = 0.02  # ... as a share of Indic words
DOTTED_CIRCLE_MIN = 3
UNMAPPED_MIN = 3  # unmapped glyphs per document
UNMAPPED_WARN_SHARE = 0.01  # WARN when this share of characters are unmapped; else INFO

# Legacy (pre-Unicode) Indic font encodings, as they come out of a text extractor.
# Kruti Dev / DevLys (Hindi): है=gS का=dk के=ds की=dh में=esa और=vkSj से=ls कि=fd यह=;g को=dks
_KRUTI = {"gS", "dk", "ds", "dh", "esa", "vkSj", "ls", "fd", ";g", "dks", "Fkk", "Fks", "rFkk", "gSa", "Hkh",
          "x;k", "dj", "bl", "mlds", "fy,", ",d", "gks", "tks", "ij", "rd", "ugha", "Hkkjr", "lkFk"}
# Bijoy / SutonnyMJ (Bengali): এবং=Ges হয়=nq করা=Kiv আছে=Av‡Q করে=K‡i হয়ে=n‡q থেকে=‡_‡K
_BIJOY = {"Ges", "nq", "Kiv", "Av‡Q", "K‡i", "n‡q", "‡_‡K", "Zvi", "we", "Rb¨", "ev", "‡h", "‡Kv‡bv", "Kv‡Q",
          "nq|", "Ki‡Z", "_vK‡e", "evsjv‡`k"}
# Bamini / TAM (Tamil): மற்றும்=kw;Wk; ஒரு=xU இந்த=,e;j
_BAMINI = {"kw;Wk;", "xU", ",e;j", "mtu;", "vd;W", "ehd;", "gw;wp", "jkpo;"}
LEGACY_MIN = 8
LEGACY_MIN_SHARE = 0.04

_WS = re.compile(r"\S+")


def script_of(ch: str) -> str | None:
    o = ord(ch)
    import bisect

    i = bisect.bisect_right(_STARTS, o) - 1
    if i >= 0 and _RANGES[i][0] <= o <= _RANGES[i][1]:
        return _RANGES[i][2]
    return None


def profile(text: str) -> Counter:
    """Letters per script (combining marks counted with their script)."""
    c: Counter = Counter()
    for ch in text:
        if ch.isalpha() or unicodedata.category(ch) in ("Mn", "Mc"):
            s = script_of(ch)
            if s:
                c[s] += 1
    return c


def _legacy(text: str) -> tuple[str, int, list[str]] | None:
    toks = _WS.findall(text)
    if not toks:
        return None
    for name, vocab, lang in (("Kruti Dev / DevLys", _KRUTI, "Hindi"), ("Bijoy / SutonnyMJ", _BIJOY, "Bengali"),
                              ("Bamini / TAM", _BAMINI, "Tamil")):
        hits = [t for t in toks if t.strip(".,|") in vocab]
        if len(hits) >= LEGACY_MIN and len(hits) / len(toks) >= LEGACY_MIN_SHARE:
            return f"{name} ({lang})", len(hits), hits[:6]
    return None


def _broken_indic(text: str) -> tuple[int, int, int, str]:
    """(word-initial dependent signs, Indic words, dotted circles, example)."""
    bad = 0
    words = 0
    example = ""
    for m in _WS.finditer(text):
        w = m.group(0).lstrip("\"'([{«“‘-–—")
        if not w:
            continue
        s0 = script_of(w[0])
        if s0 in INDIC or any(script_of(c) in INDIC for c in w[:3]):
            words += 1
            if unicodedata.category(w[0]) in ("Mn", "Mc") and s0 in INDIC:
                bad += 1
                if not example:
                    example = text[max(0, m.start() - 25): m.end() + 25]
    return bad, words, text.count("◌"), example


def _check_doc(doc: Document, path: str) -> list[Finding]:
    out: list[Finding] = []
    text = doc.text
    prof = profile(text)
    letters = sum(prof.values())

    leg = _legacy(text)
    if leg:
        name, n, ex = leg
        out.append(Finding(
            "script-legacy-font", Severity.ERROR, ["F3"],
            f"Text is in the legacy {name} font encoding, not Unicode",
            path, locate(doc, ex[0]),
            detail=f"{n} tokens match the encoding's commonest words, e.g. {', '.join(repr(x) for x in ex)}. "
                   "On screen it looks right; extracted, it is Latin gibberish to your AI and your search index.",
            fix="Convert the source to Unicode (e.g. a Kruti Dev→Unicode or Bijoy→Unicode converter) or re-export "
                "it with a Unicode font, then re-extract.",
        ))

    if any(prof.get(s, 0) for s in INDIC):
        bad, words, circles, ex = _broken_indic(text)
        if (bad >= BROKEN_MIN and words and bad / words >= BROKEN_MIN_SHARE) or circles >= DOTTED_CIRCLE_MIN:
            parts = []
            if bad:
                parts.append(f"{bad} words start with a detached vowel sign or virama ({bad / max(words, 1):.0%} of "
                             f"{words:,} Indic words)")
            if circles:
                parts.append(f"{circles} dotted circles (U+25CC)")
            out.append(Finding(
                "script-broken", Severity.WARN, ["F3", "F5"],
                "Indic text was damaged on extraction (vowel signs out of order)",
                path, locate(doc, ex[:30]) if ex else "",
                detail="; ".join(parts) + (f'. Example: "{" ".join(ex.split())}"' if ex else ""),
                fix="Re-extract with a shaping-aware tool (PDFium/pdfminer with ToUnicode fixes, or OCR with an Indic "
                    "model). As-is, words won't match queries typed correctly.",
            ))

    unmapped = sum(p.unmapped for p in doc.pages)
    if unmapped >= UNMAPPED_MIN:
        total = max(len(text), 1)
        pages = [p.number for p in doc.pages if p.unmapped]
        sev = Severity.WARN if unmapped / total >= UNMAPPED_WARN_SHARE else Severity.INFO
        out.append(Finding(
            "extraction-unmapped-glyphs", sev, ["F3"],
            f"{unmapped:,} characters on the page have no text value (font without a Unicode map)",
            path, ("p." + ", ".join(map(str, pages[:8]))) if doc.fmt == "pdf" else "",
            detail="These glyphs are drawn, so a reader may see them, but text extraction returns nothing for them.",
            fix="Re-export the PDF with embedded Unicode fonts (ToUnicode maps), or OCR the affected pages.",
        ))

    if letters >= MIXED_MIN_LETTERS and len(prof) >= 2:
        (s1, n1), (s2, n2) = prof.most_common(2)
        if n2 / letters >= MIXED_MIN_SHARE and n2 >= MIXED_MIN_LETTERS * MIXED_MIN_SHARE:
            out.append(Finding(
                "language-mixed", Severity.INFO, ["F8"],
                f"Mixed scripts: {s1} {n1 / letters:.0%}, {s2} {n2 / letters:.0%}",
                path, "",
                detail="Chunks will mix languages. English-only embedding models and BM25 tokenizers handle the "
                       f"{s2 if s1 == 'Latin' else s1} part poorly.",
                fix="Use a multilingual embedding model (e.g. BGE-M3, multilingual-e5) and a tokenizer that handles "
                    "both scripts; consider splitting by language before chunking.",
            ))
    return out


def run_corpus(docs: list[Document], root: Path) -> list[Finding]:
    by_script: Counter = Counter()
    docs_by: Counter = Counter()
    for d in docs:
        p = profile(d.text)
        tot = sum(p.values())
        if not tot:
            continue
        by_script.update(p)
        for s, n in p.items():
            if n / tot >= 0.2:
                docs_by[s] += 1
    total = sum(by_script.values())
    if not total:
        return []
    present = [(s, n) for s, n in by_script.most_common() if n / total >= PROFILE_MIN_SHARE]
    non_latin = [s for s, _ in present if s != "Latin"]
    if not non_latin:
        return []
    desc = ", ".join(f"{s} {n / total:.0%} ({docs_by[s]} docs; {LANG_OF_SCRIPT.get(s, s)})" for s, n in present)
    return [Finding(
        "language-profile", Severity.INFO, ["F8", "F22"],
        f"Corpus is multilingual: {', '.join(s for s, _ in present)}",
        "(corpus)", "",
        detail=f"Share of letters by script: {desc}.",
        fix="Check your embedding model, reranker and keyword tokenizer support every script listed. Token counts "
            "per character are 2–5x higher for Indic scripts in most LLM tokenizers, so size chunks in tokens.",
    )]


def run(docs: list[Document], root: Path) -> list[Finding]:
    out: list[Finding] = []
    for d in docs:
        out.extend(_check_doc(d, rel(d.path, root)))
    return out
