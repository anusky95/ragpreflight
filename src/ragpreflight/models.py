"""Core data types shared by readers, checks and reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path

SCHEMA_VERSION = "1.0"  # JSON report schema (src/ragpreflight/schema/report.schema.json)


class Severity(str, Enum):
    ERROR = "error"  # will cause wrong answers; fix before ingesting
    WARN = "warn"  # likely to hurt retrieval or answers; review
    INFO = "info"  # worth knowing; no action required

    @property
    def weight(self) -> int:
        return {"error": 12, "warn": 4, "info": 0}[self.value]


@dataclass
class Page:
    """One page (PDF) or one logical section (other formats)."""

    number: int  # 1-based
    text: str
    image_count: int = 0
    line_offset: int = 0  # lines before this text in the source file (e.g. stripped frontmatter)
    unmapped: int = 0  # glyphs drawn on the page that have no Unicode value (lost on extraction)


@dataclass
class Document:
    path: Path
    fmt: str  # pdf | docx | md | txt | html
    pages: list[Page]
    metadata: dict[str, str] = field(default_factory=dict)  # title, author, date, owner, ...
    read_error: str | None = None
    # Text a parser extracts but a human reader does not see: [{"page": 3, "how": "white", "text": "..."}].
    # Filled by readers (PDF text objects, DOCX run formatting, HTML/CSS); checked by checks/injection.py.
    hidden: list[dict] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def word_count(self) -> int:
        return len(self.text.split())


@dataclass
class Finding:
    check: str  # stable id, e.g. "version-conflict"
    severity: Severity
    f_codes: list[str]  # taxonomy ids, e.g. ["F1", "F14"]
    title: str  # one line, shown in the terminal
    path: str  # file the finding is about (relative to scan root when possible)
    location: str = ""  # "p.3", "chunk 12", "line 40" ...
    detail: str = ""  # longer explanation / evidence
    fix: str = ""  # what to do about it
    related: list[str] = field(default_factory=list)  # other files involved

    @property
    def fingerprint(self) -> str:
        """Stable id for baselines / suppressions / SARIF: same check, file and location -> same id."""
        import hashlib

        key = "\x1f".join((self.check, self.path, self.location, ",".join(sorted(self.related))))
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity.value
        d["fingerprint"] = self.fingerprint
        return d


@dataclass
class Report:
    root: str
    documents: list[Document]
    findings: list[Finding]
    score: int
    verdict: str  # READY | REVIEW | NOT READY

    def counts(self) -> dict[str, int]:
        c = {s.value: 0 for s in Severity}
        for f in self.findings:
            c[f.severity.value] += 1
        return c

    def to_dict(self) -> dict:
        from . import __version__
        from .checks import rel

        by_doc: dict[str, list[Finding]] = {}
        for f in self.findings:
            for p in [f.path, *(f.related if f.check.startswith("version-conflict") else [])]:
                by_doc.setdefault(p, []).append(f)
        root = Path(self.root)

        def doc_verdict(d: Document) -> str:
            if d.read_error:
                return "NOT READY"
            sev = {f.severity for f in by_doc.get(rel(d.path, root), [])}
            return "NOT READY" if Severity.ERROR in sev else "REVIEW" if Severity.WARN in sev else "READY"

        return {
            "schema_version": SCHEMA_VERSION,
            "tool": "ragpreflight",
            "version": __version__,
            "root": self.root,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "documents": [
                {
                    "path": str(d.path),
                    "format": d.fmt,
                    "pages": len(d.pages),
                    "words": d.word_count,
                    "metadata": d.metadata,
                    "read_error": d.read_error,
                    "verdict": doc_verdict(d),
                    "findings": len(by_doc.get(rel(d.path, root), [])),
                }
                for d in self.documents
            ],
            "findings": [f.to_dict() for f in self.findings],
        }
