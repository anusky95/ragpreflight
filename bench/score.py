"""Scan a generated benchmark corpus and print recall, precision and false alarms per check.

    python bench/make_corpus.py /tmp/rpbench
    python bench/score.py /tmp/rpbench [--json results.json]

A finding counts when its severity is WARN or ERROR (INFO counts only for language-mixed, which is
INFO by design). Negatives must stay free of WARN/ERROR findings from every check except metadata.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

EXPECT = {
    "ocr_noise": {"extraction-ocr-noise"},
    "repetition": {"duplicate-content"},
    "near_duplicate": {"duplicate-near", "duplicate", "version-unordered", "version-stale"},
    "hidden_text": {"hidden-instructions", "hidden-text"},
    "smuggling": {"unicode-smuggling"},
    "invisible_chars": {"invisible-chars"},
    "script_broken": {"script-broken"},
    "mixed_language": {"language-mixed"},
}
INFO_OK = {"language-mixed"}


def counts(f) -> bool:
    return f["severity"] in ("error", "warn") or f["check"] in INFO_OK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus")
    ap.add_argument("--json")
    a = ap.parse_args()
    from ragpreflight import __version__, scan

    root = Path(a.corpus)
    with open(root / "labels.csv", encoding="utf-8") as fh:
        labels = {r["file"]: r for r in csv.DictReader(fh)}
    rep = scan(root)
    fired = defaultdict(set)
    for f in rep.to_dict()["findings"]:
        if counts(f) and not f["check"].startswith("metadata"):
            fired[Path(f["path"]).name].add(f["check"])

    rows = []
    print(f"ragpreflight {__version__} on {len(labels)} files\n")
    print(f"{'planted failure':18} {'files':>5} {'caught':>6} {'recall':>7}  missed")
    total_p = total_c = 0
    for mode, want in EXPECT.items():
        groups = defaultdict(list)
        for name, r in labels.items():
            for m in filter(None, r["modes"].split(",")):
                base, _, key = m.partition(":")
                if base == mode:
                    groups[key or name].append(name)
        if not groups:
            continue
        caught = [k for k, names in groups.items() if any(fired[n] & want for n in names)]
        missed = sorted(set(groups) - set(caught))[:3]
        total_p += len(groups)
        total_c += len(caught)
        rec = len(caught) / len(groups)
        rows.append({"mode": mode, "n": len(groups), "caught": len(caught), "recall": rec})
        print(f"{mode:18} {len(groups):5} {len(caught):6} {rec:7.0%}  {', '.join(missed)}")

    expected_for = defaultdict(set)
    for name, r in labels.items():
        for m in filter(None, r["modes"].split(",")):
            expected_for[name] |= EXPECT.get(m.partition(":")[0], set())
    print(f"\n{'check':26} {'fired':>5} {'correct':>7} {'precision':>9}")
    by_check = defaultdict(lambda: [0, 0])
    for name, cs in fired.items():
        for c in cs:
            by_check[c][0] += 1
            if c in expected_for.get(name, set()):
                by_check[c][1] += 1
    prec_rows = []
    for c, (n, ok) in sorted(by_check.items()):
        print(f"{c:26} {n:5} {ok:7} {ok / n:9.0%}")
        prec_rows.append({"check": c, "fired": n, "correct": ok, "precision": ok / n})

    negs = [n for n, r in labels.items() if r["kind"] == "negative"]
    noisy = {n: sorted(fired[n]) for n in negs if fired[n]}
    print(f"\nhard negatives with a WARN/ERROR finding: {len(noisy)} of {len(negs)}")
    for n, cs in sorted(noisy.items()):
        print(f"  {n}: {', '.join(cs)}")
    collateral = {n: sorted(fired[n] - expected_for.get(n, set())) for n, r in labels.items()
                  if r["kind"] == "positive" and fired[n] - expected_for.get(n, set())}
    print(f"\npositives with an extra, unplanted WARN/ERROR finding: {len(collateral)}")
    for n, cs in sorted(collateral.items()):
        print(f"  {n}: {', '.join(cs)}")
    print(f"\noverall recall {total_c}/{total_p} = {total_c / max(total_p, 1):.0%}")
    if a.json:
        Path(a.json).write_text(json.dumps({"version": __version__, "recall": rows, "precision": prec_rows,
                                            "negatives": len(negs), "noisy_negatives": noisy}, indent=2))


if __name__ == "__main__":
    main()
