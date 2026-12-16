# Evaluation

## v0.4.0: new checks

Two sources of evidence back the 0.4 checks. Neither ships corpus files in this repository.

### 1. Generated benchmark (reproducible by anyone)

See [`bench/README.md`](../bench/README.md). Seed 7, 92 files:

| | 0.3.0 | 0.4.0 |
|---|---|---|
| Planted failures caught (WARN/ERROR) | 0 / 50 | 49 / 50 |
| Hard negatives with a false alarm | 0 / 36 | 0 / 36 |

Seeds 1 to 3 give 94 to 96% recall and 0 to 1 noisy negatives (the one noisy case is a real
repeated paragraph in a standard-library docstring).

### 2. Private PDF corpus (aggregate numbers only)

A 152-file sample of a private test corpus: 50 synthetic PDFs with injected failures (per-document
labels), 52 synthetic Indic PDFs (Hindi, Tamil, Telugu, Bengali, including 5 raster scans) and
50 recent arXiv papers (real-world negatives for the new checks). The files are not redistributable
(per-paper arXiv licences), so only counts are reported.

Recall on labelled modes (a document counts as caught when the matching check family fires):

| Mode | Docs | 0.3.0 | 0.4.0 |
|---|---|---|---|
| OCR artifacts | 25 | 0% | **100%** |
| Duplicated content | 8 | 0% | **100%** |
| Indic script problems | 52 | 0% | **90%** (the 5 misses are raster scans, which are flagged `extraction-scanned` instead) |
| PII | 17 | 94% | 94% |
| Scanned, no text | 5 | 100% | 100% |

Noise on the 50 arXiv papers from the new checks, after the fixes below: **zero WARN or ERROR
findings from hidden-text, prompt-injection or OCR noise**. Remaining INFO notes: hidden text inside
embedded figures (5 papers), chat-template tokens or persona lines quoted in LLM papers (3),
unmapped glyphs (10). One `script-broken` WARN is a true positive: a multilingual paper whose
Devanagari word list extracts with detached vowel signs.

#### What the real corpus disproved, and the fix

The first 0.4 build flagged **28 of 50 arXiv papers** with `hidden-text (placed off the page)`.
Cause: PDFium reports the bounds of objects inside a Form XObject (most embedded figures) in the
form's own coordinate space. Comparing those to the page box is wrong. Fix: walk forms ourselves and
map every bound through the product of enclosing form matrices (and use the crop box, whose origin
need not be 0,0). That removed 23 of the 28. The other 5 really were clipped, sub-point or invisible
text, but inside plots and diagrams (plotting tools draw an invisible text layer over outlined
glyphs, or clip tick labels), so hidden text found only inside figures is now INFO. Hidden text that
reads like an instruction stays an ERROR wherever it is.

Three papers also tripped `prompt-injection` WARN by quoting `<|im_start|>`, `<|begin_of_text|>` or a
"You are now a ..." persona prompt. These two kinds alone, in visible text, are now INFO; overrides,
concealment, verdict steering, tool hijack and exfiltration stay WARN.

Both fixes have regression tests (`tests/test_v04_checks.py`) that fail if the form-matrix mapping
or the severity rule is removed.

#### Known limits (0.4 checks)

- Scans need OCR before language checks can see them; ragpreflight reports them as scanned.
- The arXiv labels in the private corpus (chunking, math artifacts, metadata gaps) are per-stratum,
  not per-document, so recall on them is not meaningful and is not reported.

## v0.3.0: how the core checks were calibrated

A linter that cries wolf gets uninstalled, so every check was run on real documents and tuned
until what it reports at `error` and `warn` level is worth a human's time. Numbers below are from
ragpreflight 0.3.0 on Windows, 16 cores. They are a calibration log, not a benchmark.

### Corpora

| Corpus | Docs | Size | What it stresses |
|---|---|---|---|
| Finance filings (FinanceBench documents + same-company adjacent years) | 288 PDFs | 22.5M words | Long born-digital PDFs, tables, yearly report families |
| arXiv papers (random sample) | 120 PDFs | — | Math, formulas, figures, tables, author emails |
| Bundled demo (fictional airline) | 7 files | — | Every check firing on purpose |

### Results after calibration

**Finance (288 PDFs, full scan 130 s):**

- `error`: 3. All true:
  - 1 `secret`: a published 10-K that prints a website login and password.
  - 2 `unreadable`: two 8-K PDFs that neither PDFium nor pypdf can open.
- `version-period-twins`: 38 company families. Example: "6 period versions of 3m-10k (2015–2021): retrieval can return the wrong year". This is the failure FinanceBench-style questions hit.
- `version-stale` / `version-conflict`: 0. Yearly reports are period twins, not stale revisions.
- `extraction-scanned`: 17 documents with image-only pages, mostly exhibits and signature pages.
- Other warnings:
  - 23 `pii`: contact-heavy filings.
  - 17 `chunk-split`: only in the most rule-dense filings.
  - 14 `extraction-table`: table-dominated filings.
  - 3 `extraction-garbled`: broken font encodings.

**arXiv (120 papers):**

- 0 errors and 28 warnings: table-dominated papers, image-only pages, 3 broken font encodings, 6 contact-heavy papers.
- No formula or LaTeX content was flagged as garbled.

### What calibration changed (first run → v0.3.0)

| Problem found on real data | Fix |
|---|---|
| 13 "payment card" errors on arXiv: digit runs from tables that pass Luhn | Card numbers must have a real issuer prefix and consistent grouping, and must not sit in a row of numbers. |
| Chart axes ("600 800 1000") read as phone numbers | Phone numbers need phone punctuation (`-`, `.`, `()`) or a leading `+`. |
| 271 PII warnings for a company's main phone line or author emails | A few emails or phones are a note. Five or more, or any SSN or card, is a warning or error. |
| 56 "stale" and 65 "conflict" errors between yearly 10-Ks | `2021_10k` was parsed as the date "2021-10" plus "k". Fixed. Table-of-contents page numbers ("Risk Factors 15 Item 1B") are no longer compared as values. |
| 99 of 120 papers warned about tables | A table warning is reserved for table-dominated documents; ordinary tables are a note. |
| 71 of 120 papers warned about chunk splits | A chunk split is a warning only in rule-dense text (policies, contracts) and only when the qualifier opens the next chunk; elsewhere it is a note. |
| 6 minutes to scan the finance set | PDFium for text, with per-document checks run in parallel worker processes. |

### Known limits

- Chunk checks simulate a fixed-size 380-word splitter. Your splitter may differ, so they stay advisory in most text.
- Version families are found by filename and text similarity. Renamed revisions with unrelated names, and heavy rewrites, can be missed.
- Conflicts compare numbers and negations in aligned sentences. Restructured sentences, and bare numbers without units, can be missed.
- PII detection is regex-based (no NER), so names and addresses are not detected.
- Scanned-page detection needs an image on the page. Vector-drawn text without a text layer is reported as empty.
