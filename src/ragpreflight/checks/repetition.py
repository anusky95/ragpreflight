"""Repetition inside one document.

Findings (per document):

    duplicate-content   WARN/INFO  F7/F11/F20  the same passage appears more than once in a file
                                               (a page pasted twice, an extraction that emitted a
                                               layer twice, a template block repeated)

Why it matters: every copy becomes its own chunk. Copies crowd the top-k so fewer distinct
passages reach the model, they over-weight whatever the repeated text says, and they cost
embedding and context tokens for nothing.

Method, from the pre-training data literature (it transfers directly to RAG corpora):

* exact-substring dedup (Lee et al. 2022, "Deduplicating Training Data Makes Language Models
  Better"): repeated spans found with a rolling hash over token windows, kept only when the span
  is long (here >= SPAN_MIN_TOKENS) so ordinary phrases never count;
* Gopher repetition filters (Rae et al. 2021, also used by FineWeb/FineWeb2/datatrove): share of
  characters in duplicated lines. Lines that repeat once per page (running headers, footers)
  are excluded, since every PDF has them.

Tokens are Unicode words, so Hindi, Bengali, Tamil etc. work. Scripts written without spaces
(Chinese, Japanese, Thai) fall back to characters.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from ..models import Document, Finding, Severity
from ..textutil import WORD
from . import locate, rel

NAME = "repetition"

WINDOW = 15  # tokens per hashed window
SPAN_MIN_TOKENS = 40  # a repeated span must be at least this long to count
SPAN_MIN_TOKENS_CJK = 120  # same, in characters, for unspaced scripts
WARN_SHARE = 0.15  # repeated share of the document for WARN ...
WARN_MIN_TOKENS = 80  # ... and at least this many repeated tokens
INFO_MIN_TOKENS = 150  # otherwise INFO when this many tokens repeat
LINE_MIN_CHARS = 15
LINE_WARN_SHARE = 0.30  # Gopher: duplicate-line character fraction
LINE_MIN_DUPS = 3

_WORD = WORD


def _tokens(text: str) -> tuple[list[tuple[str, int]], bool]:
    """[(token, char offset)], unspaced?"""
    toks = [(m.group(0).lower(), m.start()) for m in _WORD.finditer(text)]
    if toks and sum(len(t) for t, _ in toks) / len(toks) > 12:  # CJK / Thai: words are whole lines
        return [(c, i) for i, c in enumerate(text) if c.isalnum()], True
    return toks, False


def repeated_spans(toks: list[str], window: int = WINDOW, min_len: int = SPAN_MIN_TOKENS) -> list[tuple[int, int, int]]:
    """Later copies of earlier spans: [(copy_start, copy_end_exclusive, first_start)], token indices.

    A window counts as a copy when the same window occurred earlier and does not overlap it.
    Consecutive copy windows are merged; spans shorter than min_len are dropped.
    """
    n = len(toks)
    if n < window * 2:
        return []
    first: dict[int, int] = {}
    marks: list[int] = [-1] * n  # first-occurrence start for windows that are copies
    for i in range(n - window + 1):
        h = hash(tuple(toks[i:i + window]))
        j = first.get(h)
        if j is None:
            first[h] = i
        elif i - j >= window:
            marks[i] = j
    spans: list[tuple[int, int, int]] = []
    start = end = -1
    src = -1
    for i in range(n - window + 1):
        if marks[i] < 0:
            continue
        if i <= end:  # overlaps / touches the current span
            end = max(end, i + window)
        else:
            if end - start >= min_len:
                spans.append((start, end, src))
            start, end, src = i, i + window, marks[i]
    if start >= 0 and end - start >= min_len:
        spans.append((start, end, src))
    return spans


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _running_lines(doc: Document) -> set[str]:
    """Lines that recur on many pages (headers/footers)."""
    if len(doc.pages) < 3:
        return set()
    per_page = Counter()
    for p in doc.pages:
        for ln in {re.sub(r"\s+", " ", s).strip().lower() for s in p.text.splitlines()}:
            if ln:
                per_page[ln] += 1
    need = max(2, len(doc.pages) // 3)
    return {ln for ln, c in per_page.items() if c >= need}


def _dup_lines(doc: Document) -> tuple[float, int, str]:
    running = _running_lines(doc)
    seen: Counter = Counter()
    total = dup_chars = dups = 0
    example = ""
    for ln in doc.text.splitlines():
        s = re.sub(r"\s+", " ", ln).strip()
        if len(s) < LINE_MIN_CHARS or s.lower() in running:
            total += len(s)
            continue
        total += len(s)
        key = s.lower()
        if seen[key]:
            dup_chars += len(s)
            dups += 1
            example = example or s
        seen[key] += 1
    return (dup_chars / total if total else 0.0), dups, example


def _check_doc(doc: Document, path: str) -> list[Finding]:
    text = doc.text
    pairs, unspaced = _tokens(text)
    toks = [t for t, _ in pairs]
    spans = repeated_spans(toks, WINDOW, SPAN_MIN_TOKENS_CJK if unspaced else SPAN_MIN_TOKENS)
    rep = sum(e - s for s, e, _ in spans)
    share = rep / len(toks) if toks else 0.0
    line_share, line_dups, line_ex = _dup_lines(doc)
    unit = "characters" if unspaced else "words"

    if spans and (share >= WARN_SHARE and rep >= WARN_MIN_TOKENS or rep >= INFO_MIN_TOKENS):
        longest = max(spans, key=lambda s: s[1] - s[0])
        a, b = pairs[longest[0]][1], pairs[min(longest[1], len(pairs)) - 1][1]
        quote = text[a: min(b, a + 140)]
        loc_copy = locate(doc, quote)
        loc_first = locate(doc, text[pairs[longest[2]][1]: pairs[longest[2]][1] + 140])
        sev = Severity.WARN if share >= WARN_SHARE and rep >= WARN_MIN_TOKENS else Severity.INFO
        return [Finding(
            "duplicate-content", sev, ["F7", "F11", "F20"],
            f"{share:.0%} of the document is repeated text ({rep:,} {unit} in {len(spans)} passage(s))",
            path, loc_copy,
            detail=(f"Longest repeat: {longest[1] - longest[0]:,} {unit}, first seen at {loc_first or 'earlier'}. "
                    f"Starts: \"{_squash(quote)[:120]}…\""),
            fix="Remove the extra copies (or fix the export that duplicated them). Each copy becomes its own chunk "
                "and crowds other passages out of the top results.",
        )]
    if line_dups >= LINE_MIN_DUPS and line_share >= LINE_WARN_SHARE:
        return [Finding(
            "duplicate-content", Severity.WARN, ["F7", "F11", "F20"],
            f"{line_share:.0%} of the text is lines repeated within the document ({line_dups} repeated lines)",
            path, locate(doc, line_ex),
            detail=f"Example repeated line: \"{line_ex[:120]}\"",
            fix="Remove the repeated lines; repeated text over-weights what it says and wastes context.",
        )]
    return []


def run(docs: list[Document], root: Path) -> list[Finding]:
    out: list[Finding] = []
    for d in docs:
        out.extend(_check_doc(d, rel(d.path, root)))
    return out

