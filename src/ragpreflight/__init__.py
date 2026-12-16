"""ragpreflight — lint your knowledge before your agent reads it.

    >>> from ragpreflight import scan, gate, check_text, sanitize_text
    >>> report = scan("./docs")
    >>> report.verdict, report.score
    >>> for f in report.findings: print(f.severity.value, f.title, f.path)
    >>> gate("./docs").allowed          # files that are safe to ingest
    >>> check_text(web_page_text, "page.html").verdict
"""

__version__ = "0.4.0"

from .agent import GateResult, check_text, check_texts, gate, sanitize_text  # noqa: E402
from .models import Document, Finding, Report, Severity  # noqa: E402
from .scan import scan  # noqa: E402

__all__ = ["scan", "gate", "check_text", "check_texts", "sanitize_text", "GateResult", "Report", "Finding",
           "Severity", "Document", "__version__"]
