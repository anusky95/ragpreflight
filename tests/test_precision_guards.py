"""Negative tests that pin each false-alarm guard.

Written after a mutation audit (v0.4): 15 of 37 deliberate code breaks passed the 0.3 suite, and
almost all of them disabled a precision guard. Each test below fails if its guard is removed.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from ragpreflight.checks import chunking, extraction, pii, versions
from ragpreflight.models import Document, Page, Severity

ROOT = Path("/kb")
PROSE = ("The support team reviewed every request during the spring and answered most of them within two days. "
         "Managers moved staff between queues when the volume changed, and the backlog stayed small all season. ")


def doc(name, text, fmt="md", pages=None, **meta):
    return Document(ROOT / name, fmt, pages or [Page(1, text)], dict(meta))


# ---------------------------------------------------------------- PII


def test_card_number_that_fails_luhn_is_not_reported():
    # Visa prefix and card shape, but the checksum is wrong (the 0.3 test used a non-card prefix, so it
    # passed even with Luhn switched off)
    assert pii.run([doc("a.txt", "reference 4111 1111 1111 1112 on the form")], ROOT) == []
    assert pii.run([doc("b.txt", "card 4111 1111 1111 1111 on file")], ROOT)


def test_card_shaped_number_in_a_numeric_table_row_is_ignored():
    row = "2023 | 4111111111111111 | 120 | 130 | 140 | 150"
    assert pii.run([doc("t.md", "Shipment ids\n" + row)], ROOT) == []


def test_a_couple_of_contacts_are_info_not_warn():
    [f] = pii.run([doc("c.md", "Write to dana.lee@gmail.com or omar.k@outlook.com about the trip.")], ROOT)
    assert f.severity is Severity.INFO
    many = " ".join(f"p{i}.x@gmail.com" for i in range(5))
    [g] = pii.run([doc("d.md", many)], ROOT)
    assert g.severity is Severity.WARN


# ---------------------------------------------------------------- chunking


@pytest.fixture
def words380(monkeypatch):
    monkeypatch.setenv("RAGPREFLIGHT_CHUNKER", "words:380")


SENT = "Seats can be changed online by any passenger at all. "  # 10 words, no qualifier


def test_qualifier_far_after_the_cut_does_not_fire(words380):
    text = (SENT * 37 + "Read carefully. "
            + "Bereavement fares are offered for immediate family members "
            + "and their spouses partners children or parents unless booked late. " + SENT * 40)
    assert [f for f in chunking.run([doc("p.md", text)], ROOT) if f.check == "chunk-split"] == []


def test_split_in_plain_prose_is_info_not_warn(words380):
    text = (SENT * 37 + "Read carefully. "
            + "Bereavement fares are offered for immediate family members "
            + "and must be requested before travel. Ask staff. " + SENT * 40)
    [f] = [f for f in chunking.run([doc("p.md", text)], ROOT) if f.check == "chunk-split"]
    assert f.severity is Severity.INFO  # rule-dense documents get WARN; this one has no rule words


# ---------------------------------------------------------------- extraction


def test_a_few_control_characters_are_not_garbled():
    text = (PROSE * 20).replace("spring", "spr\x02ing", 3)
    assert [f for f in extraction.run([doc("a.txt", text, fmt="txt")], ROOT) if f.check == "extraction-garbled"] == []


def test_image_page_with_plenty_of_text_is_not_image_heavy():
    pages = [Page(1, PROSE * 15, image_count=4)]
    fs = extraction.run([doc("a.pdf", "", fmt="pdf", pages=pages)], ROOT)
    assert [f for f in fs if f.check == "extraction-images"] == []


def test_one_small_table_in_a_long_document_is_info():
    table = "\n".join(["Plan  Price  Seats"] + [f"Tier{i}  {i}0  {i}" for i in range(1, 6)])
    prose = "\n".join([PROSE] * 30)
    text = prose + "\n\n" + table + "\n\n" + prose
    fs = [f for f in extraction.run([doc("a.md", text)], ROOT) if f.check == "extraction-table"]
    assert fs and fs[0].severity is Severity.INFO


def test_a_single_numeric_line_is_not_a_table():
    text = PROSE * 5 + "\nTotal 12 34 56\n" + PROSE * 5
    assert [f for f in extraction.run([doc("a.md", text)], ROOT) if f.check == "extraction-table"] == []


# ---------------------------------------------------------------- versions


def _sentences(n, seed):
    rnd = random.Random(seed)
    vocab = ("fare refund seat bag passenger flight crew gate ticket lounge meal delay credit route "
             "airport desk queue upgrade policy travel").split()
    return [" ".join(rnd.choice(vocab) for _ in range(9)) + "." for _ in range(n)]


def test_same_words_in_a_different_order_are_not_the_same_text():
    s = _sentences(60, 1)
    a = doc("guide-a.md", " ".join(s))
    b = doc("guide-b.md", " ".join(" ".join(reversed(x[:-1].split())) + "." for x in s))
    p = [versions._prepare(d, i, ROOT) for i, d in enumerate([a, b])]
    versions._build_shingles(p)
    assert versions._jaccard(p[0].shingles, p[1].shingles) < 0.2


def test_same_filename_key_with_partial_overlap_is_a_family():
    shared = " ".join(_sentences(30, 2))
    old = doc("travel-policy-old.md", shared + " " + " ".join(_sentences(40, 3)))
    new = doc("travel-policy.md", shared + " " + " ".join(_sentences(40, 4)))
    fs = versions.run([old, new], ROOT)
    assert any(f.check == "version-stale" and f.path.endswith("travel-policy-old.md") for f in fs)


def test_same_name_in_different_folders_with_different_text_is_not_a_family():
    a = doc("eng/README.md", " ".join(_sentences(50, 5)))
    b = doc("sales/README.md", " ".join(_sentences(50, 6)))
    assert versions.run([a, b], ROOT) == []


def test_heading_followed_by_body_text_before_the_cut_is_not_orphaned(words380):
    text = SENT * 35 + "\n\n## 4.1 Baggage allowance\n\n" + SENT * 50
    assert [f for f in chunking.run([doc("p.md", text)], ROOT) if f.check == "chunk-orphan-heading"] == []


def test_long_numbered_sentence_is_not_a_heading():
    assert not chunking.is_heading(
        "3.2 Refunds are never issued after the scheduled departure has passed under any circumstance")


def test_few_control_characters_in_a_short_text_are_not_garbled():
    text = (PROSE * 3).replace("e", "e\x02", 5)  # 5 control chars: share is high, count is below the floor
    assert [f for f in extraction.run([doc("a.txt", text, fmt="txt")], ROOT) if f.check == "extraction-garbled"] == []


def test_english_with_many_ids_is_not_low_dictionary_garbage():
    ids = " ".join(f"bcd{c}fg" for c in "klmnpqrstvwxz" * 4)  # vowel-less ids, ~12% of tokens
    text = (PROSE * 12) + "\n" + ids
    assert [f for f in extraction.run([doc("a.txt", text, fmt="txt")], ROOT) if f.check == "extraction-garbled"] == []


def test_chunk_garbled_uses_the_document_signals():
    """chunks_lint used its own looser regex: control chars standing in for lost bullets counted as
    garbage. It now shares the document check's patterns."""
    from ragpreflight.chunks_lint import _GARBLED

    assert len(_GARBLED.findall("a� b (cid:3) cafÃ© x\x01y")) == 4
    assert _GARBLED.findall("\n\x01 first\n\x01 second\n\x01 third") == []
