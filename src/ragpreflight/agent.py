"""Small, stable API for pipelines and agents.

    from ragpreflight import check_text, gate, sanitize_text

    r = check_text(page_text, name="from-web.html")       # lint a string before it enters memory / an index
    g = gate("./kb")                                       # which files are safe to ingest
    ingest(g.allowed); quarantine(g.blocked)
    clean, removed = sanitize_text(untrusted_text)         # strip invisible / smuggled characters

Everything is offline and deterministic. Results are plain dataclasses with ``to_dict()``, so they
serialise straight into JSON tool results, logs or vector-store metadata.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .models import Document, Finding, Page, Report, Severity

_RANK = {"never": 99, "error": 0, "warn": 1, "info": 2}
_SEV_RANK = {Severity.ERROR: 0, Severity.WARN: 1, Severity.INFO: 2}


def _doc_from_text(text: str, name: str) -> Document:
    from .readers import _HTMLText, parse_frontmatter

    p = Path(name)
    suffix = p.suffix.lower()
    if suffix in (".html", ".htm"):
        h = _HTMLText()
        h.feed(text)
        body = re.sub(r"[ \t]+", " ", "".join(h.out)).strip()
        hidden = [{"page": 1, "how": k, "text": " ".join(v)[:2000]} for k, v in h.hidden.items()]
        return Document(p, "html", [Page(1, body)], dict(h.meta), hidden=hidden)
    if suffix in (".md", ".markdown", ""):
        meta, body = parse_frontmatter(text)
        offset = text[: len(text) - len(body)].count("\n")
        return Document(p, "md", [Page(1, body, line_offset=offset)], meta)
    return Document(p, "txt", [Page(1, text)], {})


def check_text(text: str, name: str = "text.md", only: set[str] | None = None,
               skip: set[str] | None = None) -> Report:
    """Lint one in-memory text (Markdown, plain text or HTML, chosen by `name`'s extension)."""
    from .checks import run_all
    from .scan import IMPACT, ORDER, score, verdict

    doc = _doc_from_text(text, name)
    root = Path(".")
    findings = run_all([doc], root, only, skip)
    if text.strip():  # a short snippet is not an "empty file"
        findings = [f for f in findings if f.check != "extraction-empty"]
    rank = {c: i for i, c in enumerate(IMPACT)}
    findings.sort(key=lambda f: (ORDER[f.severity], rank.get(f.check, len(IMPACT)), f.check))
    v = verdict(findings)
    return Report(name, [doc], findings, score([doc], findings, root), v)


def check_texts(texts: dict[str, str], only: set[str] | None = None, skip: set[str] | None = None) -> Report:
    """Lint several in-memory texts as one corpus ({name: text}), so versions/duplicates are compared."""
    from .scan import scan

    with tempfile.TemporaryDirectory(prefix="ragpreflight-") as tmp:
        for name, text in texts.items():
            target = Path(tmp) / Path(name).name
            target.write_text(text, encoding="utf-8")
        return scan(tmp, only, skip)  # root and paths name a temporary folder that is gone afterwards


@dataclass
class GateResult:
    """Which documents pass at a severity threshold. `blocked` maps path -> blocking findings."""

    allowed: list[str] = field(default_factory=list)
    blocked: dict[str, list[Finding]] = field(default_factory=dict)
    report: Report | None = None

    @property
    def ok(self) -> bool:
        return not self.blocked

    def to_dict(self) -> dict:
        return {"ok": self.ok, "allowed": self.allowed,
                "blocked": {p: [f.to_dict() for f in fs] for p, fs in self.blocked.items()},
                "verdict": self.report.verdict if self.report else None}


def gate(path: str | Path | Report, fail_on: str = "error", only: set[str] | None = None,
         skip: set[str] | None = None) -> GateResult:
    """Scan (or take a Report) and split documents into allowed / blocked at `fail_on` severity."""
    from .checks import rel
    from .scan import scan

    report = path if isinstance(path, Report) else scan(path, only, skip)
    limit = _RANK[fail_on]
    root = Path(report.root)
    blocked: dict[str, list[Finding]] = {}
    for f in report.findings:
        if _SEV_RANK[f.severity] > limit:
            continue
        targets = [f.path] + (f.related if f.check == "version-conflict" else [])
        for t in targets:
            if t and t != "(corpus)":
                blocked.setdefault(t, []).append(f)
    allowed = []
    for d in report.documents:
        r = rel(d.path, root) if root.exists() else d.path.as_posix()
        if r not in blocked:
            allowed.append(r)
    return GateResult(allowed, blocked, report)


_STRIP = re.compile("[​⁠-⁤᠎͏‪-‮⁦-⁩\U000e0000-\U000e007f﻿]")


def sanitize_text(text: str) -> tuple[str, dict[str, int]]:
    """Remove invisible and smuggled characters an attacker can use to hide instructions.

    Keeps ZWJ/ZWNJ (needed by Indic, Persian and emoji) and LRM/RLM (Arabic, Hebrew). Returns the
    cleaned text and counts of what was removed.
    """
    removed: dict[str, int] = {}
    for ch in _STRIP.findall(text):
        o = ord(ch)
        kind = ("unicode-tag" if o >= 0xE0000 else "bidi-control" if 0x202A <= o <= 0x2069 and o not in
                range(0x2060, 0x2065) else "zero-width")
        removed[kind] = removed.get(kind, 0) + 1
    return _STRIP.sub("", text), removed
