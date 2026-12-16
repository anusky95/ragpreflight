"""Unicode-correct word tokenisation.

Python's ``\\w`` does not match combining marks (Unicode categories Mn/Mc), so ``re.findall(r"\\w+")``
cuts Hindi, Bengali, Tamil... words apart at every vowel sign: "পরীক্ষামূলক" becomes
["পর", "ক", "ষ", "ম", "লক"]. Every check that counts or compares words uses WORD instead.
"""

from __future__ import annotations

import re
import unicodedata


def _mark_ranges() -> str:
    out = []
    start = prev = None
    for cp in range(0x0300, 0x10000):
        if unicodedata.category(chr(cp)) in ("Mn", "Mc", "Me"):
            if start is None:
                start = prev = cp
            elif cp == prev + 1:
                prev = cp
            else:
                out.append((start, prev))
                start = prev = cp
    if start is not None:
        out.append((start, prev))
    return "".join(f"\\u{a:04x}" if a == b else f"\\u{a:04x}-\\u{b:04x}" for a, b in out)


_MARKS = _mark_ranges()
# a word: letters/digits/marks, optionally joined by an apostrophe (don't, l'été) or ZWJ/ZWNJ (Indic, Persian)
WORD = re.compile(f"(?:[^\\W_]|[{_MARKS}])(?:[^\\W_]|[{_MARKS}\\u200c\\u200d])*(?:['’](?:[^\\W_]|[{_MARKS}])+)?")


def words(text: str) -> list[str]:
    return WORD.findall(text)


