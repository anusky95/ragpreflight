# ragpreflight

**Lint your knowledge before your agent reads it.**

[![PyPI](https://img.shields.io/pypi/v/ragpreflight.svg)](https://pypi.org/project/ragpreflight/)
[![CI](https://github.com/anusky95/ragpreflight/actions/workflows/ci.yml/badge.svg)](https://github.com/anusky95/ragpreflight/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Paper](https://img.shields.io/badge/paper-ACL%20TrustNLP%202026-8a2be2.svg)](https://aclanthology.org/2026.trustnlp-main.27/)

Most "hallucinations" in RAG and agent systems start before the model ever runs: an old policy still sits next to the new one, two versions disagree, a scanned PDF has no text, a fee table turns into run-on numbers, a chunk boundary cuts "must be requested **before travel**" away from the rule it qualifies.

`ragpreflight` finds those problems in your documents **before** you embed them, compile them into an LLM wiki, or hand them to an agent. One command. Offline. No API keys. No vector database.

```bash
uvx ragpreflight demo          # see it catch a real-world failure in 2 seconds
uvx ragpreflight ./docs        # run it on your own folder
```

<p align="center"><img src="docs/demo.svg" alt="ragpreflight output on the demo knowledge base" width="820"></p>

> In 2024 an airline was ordered to pay a customer after its chatbot described a refund rule the airline's actual policy didn't allow. The demo reproduces that shape: a 2022 refund policy left next to the 2024 one, with opposite rules. ragpreflight flags the conflict, the stale file, and the chunk split that would hide the correct rule.

## What it checks

| Check | What it catches | Failure mode |
|---|---|---|
| **Version conflicts** | Two versions of a document that disagree: `90 days` vs `14 days`, `after travel` vs `before travel` | F14 · F1 |
| **Stale versions & duplicates** | Older copies still in the corpus; exact duplicates | F1 |
| **Period twins** | `10-K 2022` / `10-K 2023` style files that retrieval will confuse | F1 · F16 |
| **Scanned & empty files** | Pages with no text layer — invisible to your AI | F2 · F3 |
| **Garbled text & tables** | Mojibake, `(cid:12)` junk, tables that extract as run-on numbers | F3 · F4 |
| **Chunk splits** | Qualifiers (`not`, `unless`, `before`) cut away from their claim; orphaned headings; tables split across chunks | F7 |
| **PII & secrets** | Emails, phones, SSNs, card numbers, API keys, private keys — anything a user could get the bot to quote | F23 · F25 |
| **Missing metadata** | No date, no owner, placeholder titles — answers can't be dated or traced | F21 |
| **Hidden prompt injection** *(new)* | White-on-white, invisible, 0.5pt or off-page PDF text, CSS-hidden HTML, Word hidden runs, Unicode tag smuggling, zero-width characters, "note to the AI reviewer" | F24 · F25 |
| **OCR noise** *(new)* | `Universa1`, `inforrnation`, `c0mpany`: words corrupted by OCR confusions, found with the corpus as its own dictionary | F3 · F5 |
| **Repeated content** *(new)* | A page pasted twice, an export that emitted a layer twice, near-copies under different names | F7 · F11 |
| **Broken scripts & languages** *(new)* | Kruti Dev / Bijoy legacy-font gibberish, detached Indic vowel signs, glyphs with no Unicode value, mixed-language documents, a multilingual corpus profile | F3 · F8 |

Formats: PDF, DOCX, Markdown (with YAML frontmatter — LLM-wiki and [OKF](https://github.com/GoogleCloudPlatform/knowledge-catalog) friendly), TXT, HTML.

Every finding links to a failure mode (F1–F33) from *A Systematic Taxonomy of Failure Modes in Retrieval-Augmented Generation Systems* (Garani, ACL TrustNLP 2026). `ragpreflight coverage` shows which of the 33 are checked before ingestion and which belong to eval or tracing tools instead.

## Use it everywhere you ingest

**CLI**

```bash
pip install ragpreflight
ragpreflight ./kb                       # terminal report; exit 1 if there are errors
ragpreflight ./kb --out report.html     # plus a shareable HTML report
ragpreflight ./kb --format json         # for scripts and agents
ragpreflight ./kb --fail-on warn        # stricter CI gate
```

**Python** — gate your ingestion job

```python
from ragpreflight import scan

report = scan("./kb")
if report.verdict == "NOT READY":
    for f in report.findings:
        print(f.severity.value, f.title, f.path, f.fix)
    raise SystemExit(1)
```

**GitHub Action** — every PR that touches your knowledge base

```yaml
- uses: anusky95/ragpreflight@v0.4.0
  with:
    path: docs/
    fail-on: error
```

The report lands in the job summary.

**pre-commit**

```yaml
- repo: https://github.com/anusky95/ragpreflight
  rev: v0.4.0
  hooks:
    - id: ragpreflight
```

**MCP server** — give any agent a document-quality gate (Claude Code, Claude Desktop, Cursor, VS Code, Codex…)

```bash
claude mcp add ragpreflight -- uvx --from "ragpreflight[mcp]" ragpreflight mcp
```

```json
{ "mcpServers": { "ragpreflight": { "command": "uvx", "args": ["--from", "ragpreflight[mcp]", "ragpreflight", "mcp"] } } }
```

Four read-only tools: `scan_documents` (verdict, files to keep out of the index, findings), `check_text` (lint a web page, email or tool result before the agent stores it or acts on it), `sanitize_text` (strip invisible and smuggled characters), `explain_failure`.

**Inside a pipeline** — gate files, or lint text an agent is about to remember

```python
from ragpreflight import gate, check_text, sanitize_text

g = gate("./kb")                       # g.allowed: safe to ingest · g.blocked: {path: [findings]}
r = check_text(fetched_html, "page.html")
if r.verdict == "NOT READY": ...       # e.g. hidden-instructions, unicode-smuggling
clean, removed = sanitize_text(untrusted)
```

**LangChain / LlamaIndex / Haystack** — no wrapper classes; works on the documents you already have

```python
from ragpreflight.integrations import preflight, llamaindex_transform

docs, report = preflight(PyPDFDirectoryLoader("./kb").load())   # drops blocked files, tags the rest
pipeline = IngestionPipeline(transformations=[llamaindex_transform(), SentenceSplitter(), embed_model])
```

Kept documents carry `metadata["ragpreflight"] = {"verdict": ..., "findings": [...]}` so a retriever can filter on it.

**Code scanning** — `ragpreflight ./kb --format sarif -o ragpreflight.sarif`, then upload with `github/codeql-action/upload-sarif`. Findings show up inline in pull requests, with stable fingerprints.

**Claude Code skill** — copy [`skills/ragpreflight`](skills/ragpreflight/SKILL.md) into your agent's skills folder. Your coding agent will lint documents before it builds an index, and check sources first when you report a wrong answer.

**Stable output** — `--format json` follows a published [JSON Schema](src/ragpreflight/schema/report.schema.json) (`ragpreflight schema`), with a per-document verdict and a fingerprint on every finding.

## Design choices

- **Precision over recall.** A linter that cries wolf gets uninstalled. Checks are conservative and every finding carries its evidence.
- **Deterministic and offline.** Same input, same output, in CI, on a laptop, on an air-gapped server.
- **Architecture-neutral.** Vector RAG, agentic search, LLM wikis, long-context stuffing — they all read the same source files.
- **Every script, not just English.** Words are tokenised with Unicode marks kept, so Hindi, Bengali or Tamil copies are compared like English ones. Clean non-English text is never flagged; broken text is.
- **Proven, not promised.** `bench/` generates a license-clean corpus with planted failures *and* hard negatives (math, code, OCR'd scans, white-on-navy banners, legitimate ZWJ) and prints precision and recall per check. A mutation audit pins every false-alarm guard with a test.
- **Not an eval tool.** Ragas, DeepEval and friends score answers after the fact. ragpreflight scores the documents before. Use both.

## Commands

| Command | |
|---|---|
| `ragpreflight PATH` | Scan a folder or file (same as `ragpreflight scan PATH`) |
| `ragpreflight view FILE.pdf` | See one PDF with every problem highlighted on its pages (opens in your browser) |
| `ragpreflight demo` | Scan the bundled demo knowledge base (`--chat`: ask a support bot 5 questions before and after) |
| `ragpreflight chunks export.jsonl` | Lint the real chunks exported from your vector store: cut conditions, headers lost from tables, oversize chunks, duplicates, PII already in the index |
| `ragpreflight ab ./docs -q questions.json` | Ask the same questions before and after ragpreflight's fixes; side-by-side page with retrieved passages and Claude's answers |
| `ragpreflight explain F14` | Explain a failure mode |
| `ragpreflight coverage` | What is checked before ingestion, and what isn't |
| `ragpreflight mcp` | Run the MCP server (stdio) |
| `ragpreflight schema` | Print the JSON Schema of `--format json` |

Options: `--format text|json|md|html|sarif`, `--out FILE`, `--fail-on error|warn|never`, `--only versions,pii`, `--skip chunking`, `--all`.

Check families for `--only` / `--skip`: `versions`, `extraction`, `ocr`, `chunking`, `repetition`, `pii`, `injection`, `language`, `metadata`.

Chunk checks simulate a splitter. Match yours with `--chunker`: `langchain` (default: RecursiveCharacterTextSplitter, 4000 chars, 200 overlap), `llamaindex` (SentenceSplitter, 1024 tokens, 200 overlap), `openai` (800 tokens, 400 overlap), `tokens:SIZE[:OVERLAP]`, `words:SIZE[:OVERLAP]`, or `off`.

The HTML report (`--out report.html`) groups findings by who fixes them. It shows a network of document versions and a page heatmap. Every finding links to its source file at the exact page, with line numbers and masked evidence.

Exit codes: `0` clean (at the chosen level) · `1` findings at `--fail-on` level · `2` bad path or nothing to scan.

## Citation

```bibtex
@inproceedings{garani2026taxonomy,
  title     = {A Systematic Taxonomy of Failure Modes in Retrieval-Augmented Generation Systems},
  author    = {Garani, Anupama},
  booktitle = {Proceedings of the TrustNLP Workshop at ACL 2026},
  year      = {2026},
  url       = {https://aclanthology.org/2026.trustnlp-main.27/}
}
```

MIT licensed. Issues and check ideas welcome — especially real documents that fooled it.
