# Benchmark

A reproducible, license-clean benchmark for ragpreflight's checks. Nothing is downloaded and no
corpus is committed: base text is generated from the docstrings of the Python standard library on
your machine (PSF licence), Hindi from a small combinatorial grammar.

```bash
pip install -e ".[dev]"            # reportlab builds the PDF cases
python bench/make_corpus.py /tmp/rpbench --seed 7
python bench/score.py /tmp/rpbench
```

`labels.csv` says what was planted in each file. Positives: OCR confusions at 4% of eligible words,
half a document pasted again, near-copies under another name, hidden PDF text (white, invisible
render mode, 0.4pt, off-page), CSS-hidden HTML, Unicode tag smuggling, zero-width characters,
detached Hindi vowel signs, Hindi+English documents. Hard negatives: real API docs full of code and
identifiers, `conv5`/`fp16`/`H100`/`x1` style text, an OCR'd scan with an invisible text layer,
white text on a dark banner, multi-page PDFs with running headers, clean Hindi, Hindi with
legitimate ZWJ, and an article *about* prompt injection.

A finding counts at WARN or ERROR (INFO only for `language-mixed`). A negative fails if any
non-metadata check reaches WARN.

## Results (2026-12-16, seed 7, 92 files)

| | 0.3.0 | 0.4.0 |
|---|---|---|
| Planted failures caught | 0 / 50 | 49 / 50 |
| Hard negatives with a false alarm | 0 / 36 | 0 / 36 |

Seeds 1–3 give 94–96% recall and 0–1 noisy negatives. The misses are documents where too few
zero-width characters were planted to reach the threshold (3), and the only "false alarms" are
`duplicate-content` on standard-library docstrings that really do repeat 100+ words (`glob`,
`json`): true repetition, not planted.

Limits, stated plainly: this benchmark was written by the same team as the checks, so it measures
that each check does what it claims and stays quiet on the hard cases we know about, not that it
generalises. The legacy-font check (Kruti Dev / Bijoy) is tested by unit tests only, because no
license-clean converter is bundled. Real-corpus results are in `docs/evaluation.md`.
