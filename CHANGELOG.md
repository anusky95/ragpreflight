# Changelog

All notable changes to ragpreflight will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] — 2026-12-16

Built after testing 0.3.0 on a private 1,375-PDF corpus, where it missed injected OCR noise, repeated
paragraphs and everything in Indic text, and after a mutation audit of the test suite.

### Added
- **Hidden text and prompt injection** (`injection`): PDF text that is white-on-white, invisible (render
  mode 3), under 1pt, transparent or off the page (OCR text layers over scans and white text on dark boxes
  stay silent); CSS-hidden HTML; Word hidden runs; Unicode tag-character smuggling (decoded); zero-width and
  bidi characters; visible text addressed to an AI. Findings `hidden-instructions`, `hidden-text`,
  `unicode-smuggling`, `invisible-chars`, `prompt-injection`.
- **OCR noise** (`ocr`): `extraction-ocr-noise` finds `1/l`, `0/o`, `rn/m`, `cl/d`, `vv/w` confusions using
  the corpus as its own dictionary.
- **Repetition** (`repetition`): `duplicate-content` for passages repeated inside a file (exact-substring
  spans plus the Gopher duplicate-line ratio, running headers excluded).
- **Language and script** (`language`): `script-legacy-font` (Kruti Dev, Bijoy, Bamini), `script-broken`
  (detached Indic vowel signs, dotted circles), `extraction-unmapped-glyphs`, `language-mixed`, and a
  corpus-level `language-profile`.
- `duplicate-near` (near-copies that are not versions) and `version-unordered` (copies of one document with
  nothing to say which is current).
- **Agent surfaces:** `ragpreflight mcp` (MCP server, read-only tools `scan_documents`, `check_text`,
  `sanitize_text`, `explain_failure`); Python `gate()`, `check_text()`, `check_texts()`, `sanitize_text()`;
  `ragpreflight.integrations.preflight()` for LangChain / LlamaIndex / Haystack documents and
  `llamaindex_transform()`; `--format sarif`; a published JSON Schema (`ragpreflight schema`) with
  `schema_version`, per-document verdicts and finding fingerprints; Action input `sarif`.
- `bench/`: license-clean generated benchmark with planted failures and hard negatives; prints precision and
  recall per check.

### Fixed
- Hidden-text placement now maps objects inside Form XObjects (embedded figures) through the form matrix
  and uses the crop box. Without this, 28 of 50 real arXiv papers were wrongly flagged "placed off the page".
  Hidden text found only inside figures is INFO; a chat-template token or persona line alone in visible text
  is INFO (LLM papers quote them). See `docs/evaluation.md`.
- `chunks` garbled-text detection now shares the document check's patterns, so lost bullet glyphs no longer
  count as garbage.
- Version and duplicate detection tokenised words with `[a-z0-9]`, so documents in Hindi, Bengali, Chinese,
  Arabic etc. had no words and were never compared. Words are now Unicode-aware (combining marks kept).
- A family of undated copies with no conflicting statements produced no finding at all.
- The demo refund policies contained one paragraph pasted three times (caught by the new repetition check).
- README described a `fixed-512` default chunker; the default is LangChain's recursive splitter.

### Tests
- 15 precision guards that could be removed without any test failing (Luhn validation, number-row guard,
  contact threshold, qualifier window, policy density, orphan-heading window, heading length, control-char
  floor, stopword share, table share, single-line tables, shingle size, name-similarity floor) now each
  have a negative test.

## [0.3.0] — 2026-11-17

Complete rewrite. Same name, sharper job: lint the documents an AI system will read, before it reads them.

### Added
- `ragpreflight PATH` — one command, zero config; works with `uvx`/`pipx run`.
- **Version checks:** families of document versions, stale older copies, exact duplicates, period twins (e.g. yearly reports), and **conflicting statements across versions** (numbers and negations that disagree).
- **Extraction checks:** empty/unreadable files, scanned pages with no text layer, garbled text (tuned to ignore math and code), image-heavy pages, table-heavy content.
- **Chunk checks:** qualifiers split from their clause, orphaned headings, tables split across a chunk boundary.
- **PII & secrets:** emails, phones, SSNs, Luhn-valid card numbers, API keys, private keys; role mailboxes ignored; samples masked.
- **Metadata checks:** missing dates/owners (summarised at corpus level), placeholder metadata, very old documents. Reads YAML frontmatter (LLM-wiki / OKF style).
- `ragpreflight demo`, `explain`, `coverage`; JSON, Markdown and HTML reports; GitHub Action; pre-commit hook; Agent Skill.
- `ragpreflight view FILE.pdf`: an offline page viewer that draws each problem on the PDF itself. Conflicts are underlined, PII and secrets are highlighted with their real values (`--mask` blurs them for sharing), chunk cuts are marked with ✂, tables are outlined, and scanned pages are veiled.
- HTML report: findings grouped by who fixes them, a network of document versions, a page heatmap, and links to the source file at the exact page.
- Every finding gives page and line. PII, secret, conflict and chunk findings quote the exact (masked) text.
- Chunk checks run the splitters production stacks use. The default is LangChain `RecursiveCharacterTextSplitter` with its shipped defaults (4000 chars, 200 overlap), using the library when it is installed, otherwise a bundled port tested to match it exactly. `--chunker llamaindex|openai|langchain:SIZE:OVERLAP|tokens:SIZE:OVERLAP|off`.
- `ragpreflight chunks export.jsonl`: lint the real chunks from your index (no re-chunking).
- `ragpreflight view FILE.pdf -q questions.txt`: the page viewer plus an 'Ask the bot' panel with the same questions answered before and after the reported fixes, each linked to its source page; `--mask` also hides credential values in the answers.
- `ragpreflight ab ./docs -q questions.json` and `ragpreflight demo --chat`: the same questions before and after ragpreflight's fixes, side by side. Retrieval is BM25; answers come from Claude when credentials are available.

### Changed
- Findings lead; the 0–100 score is a per-document average and secondary. Verdict: READY / REVIEW / NOT READY.
- Dependencies cut to click, rich, pypdfium2 (fast PDF text, Apache/BSD), pypdf (fallback) and python-docx. No AGPL PDF library.
- Files are read in parallel processes, with a progress bar on large folders.

### Removed
- v0.2 commands (`audit`, `score`, `chunks`, `simulate`, `taxonomy`), profiles, PPTX/XLSX/CSV/IPYNB/SRT readers, SARIF output, and the LangChain/LlamaIndex loaders. Open an issue if you relied on one.


## [0.2.2] — 2026-10-07

### Changed

- **Scoring (behavior change):** a PDF where half or more of the pages have no usable text layer is now reported as CRITICAL and its score is capped at 50 (previously WARNING, uncapped — a 50%-image PDF scored 74). Such documents now fail the `standard` profile (min 60), so CI gates may start failing on partially scanned PDFs.
- **PII detection threshold lowered:** emails, SSNs, phone numbers and credit card numbers are flagged from the first hit (previously 3+). IP addresses still need 2 hits, since dotted version strings resemble IPs.
- **README rewritten** with real CLI output; **CONTRIBUTING.md** updated (correct `--slow` flag, ragpreflight naming).

### Fixed

- **Short text-only PDFs misreported as scanned:** a page with fewer than 10 words was counted as having no text, so a 1-page, 2-word PDF got "0% extractable … likely a scanned PDF" alongside "Near-empty page (2 words)". Sparse pages are now treated as scanned only when images cover at least half the page, so scans carrying page-number or Bates stamps are still caught. Blank pages (no text, no images) are reported as INFO and excluded from the extractable ratio.
- **Garbled table previews:** previews with reversed glyph order (e.g. `ehT | waL | lliw`) are no longer shown, and table previews moved out of the Location column.
- **Truncated fix text:** the Fix column no longer cuts suggestions off with `[...]`.
- **Pre-commit hooks ran on every file:** `types_or: [pdf, file]` matched all files, including source code; hooks now only match supported document extensions.

## [0.2.1] — 2026-10-01

### Changed

- **HTML report redesigned**: SVG circular gauge, expandable issue cards with taxonomy links, dark mode support, IBM Plex typography, pip install suggestions per issue category.
- **README revised per reviewer feedback**: olmOCR-bench section rewritten with Spearman rank correlation (ρ = 0.21 all categories, ρ = 0.60 excluding table_tests) and honest caveats about statistical power; removed "near-exact" claim and Match column; "first open-source tool" softened to "to our knowledge"; sample report fixed (0% extractable with OCR findings → 34% extractable with explanation); added "How scoring works" section documenting scoring weights and floor/ceiling rules; F7 coverage clarified as direct via `chunks`, risk signal via `scan`; comparison table scoped to pre-ingestion features; relative links replaced with absolute GitHub URLs.
- **Defensive language removed**: dropped "honest strength, not a weakness" and "a tool claiming 33/33 is lying" from taxonomy section.

### Added

- **Trusted publishing workflow** (`.github/workflows/publish.yml`): GitHub Actions OIDC-based PyPI publishing — no long-lived API tokens.
- **Benchmark reproducibility** (`scripts/olmocr_bench/`): sampling script, audit script, and full list of 175 PDF filenames (seed=42) for independent reproduction of the olmOCR-bench validation.
- **Pip install suggestions**: each issue card in HTML reports suggests relevant tools (pytesseract for OCR, camelot-py for tables, ftfy for encoding, etc.).

### Fixed

- **OCR issue card title overflow**: multi-line OCR messages no longer dump full details into the card summary; `_summary_line()` extracts the first line.
- **Sample report internal inconsistency** (M4): 0% extractable text now correctly shows 34% with explanation of OCR text layer.

## [0.2.0] — 2026-10-01

### Fixed

- **OCR false-positive elimination**: `broken_ligatures` regex matched every `f` and `i` in English; `mid_word_spaces` matched every space between lowercase words; `rn_m` matched legitimate words like "learning" and "government". All three now use dictionary-aware detection via a bundled 234K-word English wordlist (nltk corpus, gzipped). Only flags OCR artifacts when the corrected form IS a real word and the original IS NOT.
- **Score inflation for unextractable documents**: A scanned PDF with 0% extractable text could score 70 due to metadata/structure scores. Added floor/ceiling logic: 0% extractability caps score at 20, OCR error rate >10% caps at 40, empty documents score 0.
- **mid_word_space non-overlapping regex**: `re.finditer` consumed words greedily, missing adjacent broken words. Switched to token-pair iteration.
- **rn_m double replacement**: Words like "cornrnittee" with two rn sequences now try both single and all-occurrence replacement.

### Changed

- **JSON output redesigned**: `DocumentReport.to_dict()` now returns flat, CI-friendly format with `verdict` ("ingest_ready"/"needs_review"/"reject"), `counts` summary, `failure_modes` as flat F-code list, `summary` instead of verbose prose. Filepath is basename-only.
- **Class renames**: `RAGCheckLoader` → `RAGPreflightLoader`, `RAGCheckNodePostprocessor` → `RAGPreflightNodePostprocessor`. All docstrings updated from "RAGCheck" to "ragpreflight".

### Added

- **Dictionary-aware OCR detection** (`_wordlist.py`): Bundled gzipped English wordlist (234K words from nltk corpus). Falls back to nltk runtime, then to hardcoded common-word set.
- **Header/footer noise detection**: Compares first/last lines across pages, flags when >=60% share the same text (F3 proxy).
- **Page number artifact detection**: Regex matches "Page N of M", "- N -", standalone page numbers matching page position.
- **Enhanced table detection**: Per-table page number, dimensions (rows x cols), content preview of first cells.
- **GitHub Actions workflow example** in README for CI/CD integration with SARIF upload.
- **olmOCR-bench external validation**: 175 PDFs across 7 difficulty categories confirm ragpreflight scores correlate with known OCR model difficulty. Added to README.

## [0.1.0] — 2026-09-29

First public release. Grounded in Garani 2026 (doi:10.18653/v1/2026.trustnlp-main.27).

### Added

- **Document Scanner** (`ragpreflight scan`) — score individual documents 0–100 across 5 quality dimensions:
  - Text extractability (30%)
  - OCR cleanliness (25%)
  - Structural integrity (20%)
  - Metadata completeness (10%)
  - Content density (15%)

- **Supported formats**: PDF (text + scanned), DOCX, TXT, CSV/TSV, HTML, Markdown, XLSX, PPTX, IPYNB, SRT

- **Corpus Auditor** (`ragpreflight audit`) — scan entire directories with:
  - Near-duplicate detection via MinHash LSH (datasketch) or shingle Jaccard fallback
  - File-age freshness proxy (not a content-staleness guarantee — see F1)
  - Conflict candidate detection for human review (high embedding similarity pairs)
  - Format distribution statistics and worst-offender list

- **Chunk Diagnostics** (`ragpreflight chunks`) — analyse chunked text for:
  - Semantic coherence via sentence-transformers (optional; returns `None` not fake `1.0` when absent)
  - Structural break detection (tables, lists, code blocks)
  - Boundary quality (mid-sentence cuts)
  - Information density

- **Retrieval Simulation** (`ragpreflight simulate`) — synthetic query generation + similarity hit rate:
  - Named `synthetic_retrieval_hit_rate` (not `precision@k` — no labeled relevance)
  - Dead chunk rate, query failure rate
  - Optional LLM-powered query generation (`--use-llm`)

- **Garani 2026 Taxonomy** (`ragpreflight taxonomy`, `ragpreflight coverage`):
  - All 33 failure modes across 7 pipeline stages, loaded from YAML
  - Evidence levels: 9 Strong, 12 Moderate, 12 Limited
  - `detector_status` per mode: direct / proxy / risk_signal / runtime_required / unsupported
  - `TaxonomyReference` on every `Issue` linking findings to F1–F33

- **Quality Profiles**: `permissive`, `standard`, `strict`

- **Output Formats**: rich terminal tables, JSON (`--json`), self-contained HTML (`--format html`), SARIF (`--format sarif`)

- **CI/CD friendly**: `ragpreflight score <file>` prints only the score; exit code 1 on critical issues

- **Config file**: `.ragpreflight.toml` in project root or home directory

- **Zero telemetry**: no tracking, no API keys for core functionality, fully offline-capable

### Fixed (vs original ragcheck codebase)

- `coherence_score` fallback was returning fake `1.0` when sentence-transformers absent — now returns `None`
- `precision_at_k` renamed to `synthetic_retrieval_hit_rate` (no labeled relevance existed)
- Staleness message now says "file-age proxy" — filesystem mtime does not prove content outdated
- `_find_contradiction_candidates` renamed to `_find_conflict_candidates` — these are not confirmed contradictions
- `_scan_xlsx` docstring falsely claimed `.xls` support — openpyxl only handles `.xlsx`
- `[cloud]` extra removed — no connector module existed
- `scikit-learn` removed from `[full]` — was unused
- Python minimum bumped to `>=3.10` (3.9 EOL)

[Unreleased]: https://github.com/anusky95/ragpreflight/compare/v0.2.2...HEAD
[0.2.2]: https://github.com/anusky95/ragpreflight/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/anusky95/ragpreflight/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/anusky95/ragpreflight/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/anusky95/ragpreflight/releases/tag/v0.1.0
