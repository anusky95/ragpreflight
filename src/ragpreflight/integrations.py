"""Drop-in hooks for LangChain, LlamaIndex, Haystack and anything that passes documents around.

No framework is imported here: the hooks work on any object with text + metadata
(LangChain ``Document.page_content``, LlamaIndex ``Document.text`` / ``Node.get_content()``,
Haystack ``Document.content``, or a plain dict).

LangChain::

    from ragpreflight.integrations import preflight
    docs = PyPDFDirectoryLoader("./kb").load()
    docs, report = preflight(docs)            # drops blocked docs, tags the rest
    vectorstore.add_documents(docs)

LlamaIndex (as a pipeline step)::

    from ragpreflight.integrations import llamaindex_transform
    pipeline = IngestionPipeline(transformations=[llamaindex_transform(), SentenceSplitter(), embed])

Every kept document gets ``metadata["ragpreflight"] = {"verdict": ..., "findings": [...]}`` so the
retriever can filter on it, or show provenance warnings next to an answer.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

SOURCE_KEYS = ("source", "file_path", "file_name", "filename", "path", "doc_id", "document_id", "url")


def _text(d: Any) -> str:
    for attr in ("page_content", "content", "text"):
        v = getattr(d, attr, None)
        if isinstance(v, str):
            return v
    if hasattr(d, "get_content"):
        try:
            return d.get_content()
        except Exception:  # noqa: BLE001
            pass
    if isinstance(d, dict):
        for k in ("page_content", "content", "text"):
            if isinstance(d.get(k), str):
                return d[k]
    return ""


def _meta(d: Any) -> dict:
    m = getattr(d, "metadata", None)
    if m is None and isinstance(d, dict):
        m = d.setdefault("metadata", {})
    return m if isinstance(m, dict) else {}


def _source(d: Any, i: int) -> str:
    m = _meta(d)
    for k in SOURCE_KEYS:
        if m.get(k):
            return str(m[k])
    return f"document-{i}"


def _ext(source: str) -> str:
    s = source.lower().split("?")[0]
    for e in (".html", ".htm", ".md", ".txt"):
        if s.endswith(e):
            return e
    return ".md" if not s.startswith("http") else ".html"


def preflight(docs: list, fail_on: str = "error", drop: bool = True,
              only: set[str] | None = None, skip: set[str] | None = None):
    """Check framework documents as one corpus. Returns (kept documents, Report).

    Pages/chunks that share a source are joined, so per-file checks (versions, duplicates,
    repetition) see whole files. Documents whose source is blocked at `fail_on` are dropped
    when `drop`, otherwise kept and tagged.
    """
    from .agent import check_texts, gate

    groups: OrderedDict[str, list[int]] = OrderedDict()
    for i, d in enumerate(docs):
        groups.setdefault(_source(d, i), []).append(i)
    names: dict[str, str] = {}
    texts: dict[str, str] = {}
    for n, (src, idx) in enumerate(groups.items()):
        safe = f"{n:05d}-" + "".join(c if c.isalnum() or c in "-_." else "_" for c in src.split("/")[-1])[:80]
        if not safe.lower().endswith((".md", ".txt", ".html", ".htm")):
            safe += _ext(src)
        names[safe] = src
        texts[safe] = "\n\n".join(_text(docs[i]) for i in idx)
    report = check_texts(texts, only, skip)
    g = gate(report, fail_on)
    by_src: dict[str, list] = {}
    for f in report.findings:
        src = names.get(f.path.split("/")[-1])
        if src is not None:
            by_src.setdefault(src, []).append(f)
    blocked_src = {names.get(p.split("/")[-1]) for p in g.blocked}
    kept = []
    for src, idx in groups.items():
        fs = by_src.get(src, [])
        sev = {f.severity.value for f in fs}
        verdict = "NOT READY" if "error" in sev else "REVIEW" if "warn" in sev else "READY"
        tag = {"verdict": verdict, "findings": [f"{f.severity.value}:{f.check}" for f in fs]}
        for i in idx:
            _meta(docs[i])["ragpreflight"] = tag
            if not (drop and src in blocked_src):
                kept.append(docs[i])
    return kept, report


def llamaindex_transform(fail_on: str = "error", drop: bool = True):
    """A LlamaIndex TransformComponent that runs preflight() inside an IngestionPipeline."""
    from llama_index.core.schema import TransformComponent

    class RagpreflightTransform(TransformComponent):
        def __call__(self, nodes, **kwargs):
            kept, _ = preflight(list(nodes), fail_on=fail_on, drop=drop)
            return kept

    return RagpreflightTransform()
