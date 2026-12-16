"""OCR noise: character confusions that survive into the text layer.

Finding (per document, computed with corpus statistics):

    extraction-ocr-noise   WARN  F3/F5   words corrupted by classic OCR confusions:
                                         l→1 ("Universa1"), o→0 ("c0mpany"), m→rn ("inforrnation"),
                                         d→cl ("rnodel" / "dlear"), w→vv ("vvhen"), l→| ("|ike")

Why it matters: a corrupted word is a different token. Keyword search (BM25) never matches it,
embeddings drift, and the model quotes the garbage. Typical OCR word-error rates of 2–5% hit
hundreds of words per document.

Method — the corpus is its own dictionary. No word list, no model, any Latin-script language:
a token is flagged when undoing one confusion turns it into a word that appears, spelled
correctly, elsewhere in the corpus, while the token itself is rare. Example: "inforrnation"
(seen once) → "information" (seen 40 times). This is the noisy-channel idea behind OCR
post-correction (Kolak & Resnik 2002; ICDAR post-OCR competitions), reduced to its most
precise case. Identifiers such as "conv5", "fp16", "H100", "L1" are excluded by construction.
"""

from __future__ import annotations

import re
from collections import Counter
from itertools import product
from pathlib import Path

from ..models import Document, Finding, Severity
from . import locate, rel

NAME = "ocr"

MIN_LEN = 4
MIN_VARIANT_COUNT = 2  # the corrected word must appear at least this often, spelled correctly
VARIANT_RATIO = 3  # ... and this many times more often than the suspect token (letter-only confusions)
MIN_HITS = 5
MIN_SHARE = 0.003  # of the document's words
MAX_EXAMPLES = 8

_URLISH = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|\S+\.(?:com|org|net|edu|io|gov)\b\S*", re.I)
_TOKEN = re.compile(r"(?<![\w\\])[A-Za-z0-9|]+(?:['’][a-z]+)?(?![\w(])")
_WORD = re.compile(r"[A-Za-z]{3,}")

# substitutions that undo an OCR confusion: (seen, meant)
_DIGIT_SUBS = (("1", "l"), ("1", "i"), ("0", "o"), ("|", "l"), ("5", "s"))
_LETTER_SUBS = (("rn", "m"), ("cl", "d"), ("vv", "w"))


def _variants(tok: str) -> set[str]:
    """Spellings reachable by undoing up to two confusions."""
    low = tok.lower()
    sites: list[tuple[int, int, list[str]]] = []
    for i, ch in enumerate(low):
        opts = [m for s, m in _DIGIT_SUBS if s == ch]
        if ch == "5" and (i == 0 or i == len(low) - 1):
            opts = []  # "block5", "5th": a digit at a word edge is a number, not a lost s
        if opts:
            sites.append((i, i + 1, opts))
    for s, m in _LETTER_SUBS:
        for mm in re.finditer(s, low):
            sites.append((mm.start(), mm.end(), [m]))
    if not sites or len(sites) > 4:
        return set()
    out = set()
    sites.sort()
    for k in (1, 2):
        if k > len(sites):
            break
        for combo in _combos(sites, k):
            for picks in product(*[c[2] for c in combo]):
                s = low
                for (a, b, _), rep in sorted(zip(combo, picks, strict=True), key=lambda x: -x[0][0]):
                    s = s[:a] + rep + s[b:]
                out.add(s)
    return out


def _combos(sites, k):
    if k == 1:
        return [[s] for s in sites]
    return [[a, b] for i, a in enumerate(sites) for b in sites[i + 1:] if b[0] >= a[1]]


def _candidate(tok: str) -> bool:
    if len(tok) < MIN_LEN:
        return False
    letters = sum(c.isalpha() for c in tok)
    if letters < 3:
        return False
    if sum(c.isupper() for c in tok) >= 2:  # H100, GPT4o, COVID19, ReLU1 ...
        return False
    has_digit = any(c in "015|" for c in tok)
    if has_digit:
        # digits must sit inside letters or close a word that is mostly letters: "Universa1", "c0mpany"
        return letters >= len(tok) - 2 and not tok[0].isdigit()
    return bool(re.search("rn|cl|vv", tok.lower()))


def vocabulary(docs: list[Document]) -> Counter:
    v: Counter = Counter()
    for d in docs:
        v.update(w.lower() for w in _WORD.findall(_URLISH.sub(" ", d.text)))
    return v


def suspects(text: str, vocab: Counter) -> list[tuple[str, str]]:
    """[(suspect token, likely intended word)] in order of appearance."""
    out = []
    for m in _TOKEN.finditer(_URLISH.sub(" ", text)):
        tok = m.group(0)
        if not _candidate(tok):
            continue
        low = tok.lower()
        own = vocab.get(low, 0) if low.isalpha() else 0
        best = None
        for v in _variants(tok):
            if v == low or not v.isalpha():
                continue
            c = vocab.get(v, 0)
            if c >= MIN_VARIANT_COUNT and (own == 0 or c >= VARIANT_RATIO * own) and (not low.isalpha() or own <= 2):
                if best is None or c > best[1]:
                    best = (v, c)
        if best:
            out.append((tok, best[0]))
    return out


def _check_doc(doc: Document, path: str, vocab: Counter) -> list[Finding]:
    hits = suspects(doc.text, vocab)
    words = max(len(_WORD.findall(doc.text)), 1)
    if len(hits) < MIN_HITS or len(hits) / words < MIN_SHARE:
        return []
    pairs = Counter(hits)
    ex = ", ".join(f"\"{a}\"→\"{b}\"" for (a, b), _ in pairs.most_common(MAX_EXAMPLES))
    return [Finding(
        "extraction-ocr-noise", Severity.WARN, ["F3", "F5"],
        f"OCR errors: {len(hits)} words corrupted by character confusions ({len(hits) / words:.1%} of words)",
        path, locate(doc, hits[0][0]),
        detail=f"Examples: {ex}. Each is a word that appears spelled correctly elsewhere in the corpus.",
        fix="Re-run OCR with a better engine or language model, or apply post-OCR correction. Corrupted words never "
            "match a keyword search and blur embeddings.",
    )]


def run(docs: list[Document], root: Path) -> list[Finding]:
    vocab = vocabulary(docs)
    out: list[Finding] = []
    for d in docs:
        out.extend(_check_doc(d, rel(d.path, root), vocab))
    return out
