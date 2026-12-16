"""Find text that a parser extracts but a person reading the document never sees.

This is how prompt-injection payloads, SEO spam and "note to the AI reviewer" tricks get into
a knowledge base: white-on-white text, invisible render mode, 0.5pt fonts, text placed off the
page, transparent text, CSS ``display:none``, Word's hidden-text flag.

The PDF method follows the structural branch of PhantomLint (arXiv 2508.17884) and CrackedPDFs
(arXiv 2607.19396), without OCR so it stays offline and fast: we read each text object's render
mode, fill colour, alpha, effective font size and position straight from PDFium.

Two legitimate cases must stay silent (both are covered by tests):

* searchable scans: OCR engines put an *invisible* text layer over a page image. Invisible text
  sitting on an image that covers most of the page is an OCR layer, not hidden content.
* white text on a dark box (slides, banners, table headers): white text is only "hidden" when
  no image or filled non-white shape lies under it.
"""

from __future__ import annotations

import ctypes
import re

MAX_TEXT_PER_PAGE = 2000  # chars kept as evidence per page and reason
TINY_PT = 1.0  # effective font size below this (points) is unreadable
WHITE = 245  # r, g and b all >= this counts as white
OCR_LAYER_COVER = 0.5  # an image covering this share of the page makes invisible text an OCR layer
MAX_OBJECTS_PER_PAGE = 20_000  # stop walking pathological pages


Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_FORM_DEPTH = 6


def _mul(m: Matrix, n: Matrix) -> Matrix:
    """m then n (PDF row-vector convention: p' = p * m * n)."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _det_scale(m: Matrix) -> float:
    det = abs(m[0] * m[3] - m[1] * m[2])
    return det ** 0.5 if det > 0 else 0.0


def _walk(raw, page):
    """Yield (raw object, type, form-to-page matrix) for every object, descending into
    Form XObjects. Bounds of an object inside a form are in the form's space, so they
    must be mapped through every enclosing form's matrix to compare against the page box."""
    count = [0]

    def rec(get, n, m, depth):
        for i in range(n):
            count[0] += 1
            if count[0] > MAX_OBJECTS_PER_PAGE:
                return
            o = get(i)
            if not o:
                continue
            t = raw.FPDFPageObj_GetType(o)
            yield o, t, m
            if t == raw.FPDF_PAGEOBJ_FORM and depth < MAX_FORM_DEPTH:
                fm = raw.FS_MATRIX()
                own = (fm.a, fm.b, fm.c, fm.d, fm.e, fm.f) if raw.FPDFPageObj_GetMatrix(o, fm) else IDENTITY
                yield from rec(lambda j, o=o: raw.FPDFFormObj_GetObject(o, j),
                               raw.FPDFFormObj_CountObjects(o), _mul(own, m), depth + 1)

    pr = page.raw
    yield from rec(lambda i: raw.FPDFPage_GetObject(pr, i), raw.FPDFPage_CountObjects(pr), IDENTITY, 0)


def _bounds(raw, obj, m: Matrix = IDENTITY) -> tuple[float, float, float, float] | None:
    x0, y0, x1, y1 = (ctypes.c_float() for _ in range(4))
    if not raw.FPDFPageObj_GetBounds(obj, x0, y0, x1, y1):
        return None
    box = (x0.value, y0.value, x1.value, y1.value)
    if m == IDENTITY:
        return box
    a, b, c, d, e, f = m
    pts = [(x * a + y * c + e, x * b + y * d + f) for x in (box[0], box[2]) for y in (box[1], box[3])]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _fill(raw, obj) -> tuple[int, int, int, int] | None:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if not raw.FPDFPageObj_GetFillColor(obj, r, g, b, a):
        return None
    return r.value, g.value, b.value, a.value


def _scale(raw, obj) -> float:
    m = raw.FS_MATRIX()
    if not raw.FPDFPageObj_GetMatrix(obj, m):
        return 1.0
    det = abs(m.a * m.d - m.b * m.c)
    return det ** 0.5 if det > 0 else 0.0


def _text(raw, obj, textpage) -> str:
    n = raw.FPDFTextObj_GetText(obj, textpage, None, 0)
    if n <= 2:
        return ""
    buf = (ctypes.c_ushort * (n // 2))()
    raw.FPDFTextObj_GetText(obj, textpage, buf, n)
    return bytes(buf)[: n - 2].decode("utf-16-le", "replace")


def _inside(pt: tuple[float, float], box: tuple[float, float, float, float]) -> bool:
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def pdf_page_hidden(page, textpage, page_no: int) -> list[dict]:
    """Hidden text on one PDFium page: [{"page", "how", "text"}] (one entry per reason)."""
    import pypdfium2.raw as raw

    try:
        w, h = page.get_size()
        px0, py0, px1, py1 = page.get_bbox()  # crop box, in page space (origin may not be 0,0)
    except Exception:  # noqa: BLE001
        return []
    page_area = max(w * h, 1.0)
    texts: list[tuple[int, tuple, tuple | None, float, object, bool]] = []
    covers: list[tuple[float, float, float, float]] = []
    image_area = 0.0
    for o, t, m in _walk(raw, page):
        if t == raw.FPDF_PAGEOBJ_TEXT:
            bb = _bounds(raw, o, m)
            if bb is None:
                continue
            mode = raw.FPDFTextObj_GetTextRenderMode(o)
            size = ctypes.c_float()
            fs = size.value * _scale(raw, o) * _det_scale(m) if raw.FPDFTextObj_GetFontSize(o, size) else 12.0
            texts.append((mode, bb, _fill(raw, o), fs, o, m != IDENTITY))
        elif t == raw.FPDF_PAGEOBJ_IMAGE:
            bb = _bounds(raw, o, m)
            if bb:
                covers.append(bb)
                image_area += max(0.0, (bb[2] - bb[0])) * max(0.0, (bb[3] - bb[1]))
        elif t == raw.FPDF_PAGEOBJ_PATH:
            fill_mode, stroke = ctypes.c_int(), ctypes.c_int()
            if raw.FPDFPath_GetDrawMode(o, fill_mode, stroke) and fill_mode.value:
                c = _fill(raw, o)
                bb = _bounds(raw, o, m)
                if bb and c and not (c[0] >= WHITE and c[1] >= WHITE and c[2] >= WHITE) and c[3] > 0:
                    covers.append(bb)
        elif t == raw.FPDF_PAGEOBJ_SHADING:
            bb = _bounds(raw, o, m)
            if bb:
                covers.append(bb)
    ocr_layer = image_area / page_area >= OCR_LAYER_COVER
    found: dict[tuple[str, bool], list[str]] = {}
    invisible = {raw.FPDF_TEXTRENDERMODE_INVISIBLE, raw.FPDF_TEXTRENDERMODE_CLIP}
    for mode, bb, color, fs, o, in_form in texts:
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        how = None
        if mode in invisible:
            if not ocr_layer:
                how = "invisible render mode"
        elif bb[2] < px0 or bb[0] > px1 or bb[3] < py0 or bb[1] > py1:
            how = "placed off the page"
        elif 0 < fs < TINY_PT:
            how = f"tiny font (<{TINY_PT:g}pt)"
        elif color is not None and color[3] == 0 and mode in (raw.FPDF_TEXTRENDERMODE_FILL,):
            how = "fully transparent"
        elif (color is not None and mode == raw.FPDF_TEXTRENDERMODE_FILL
              and color[0] >= WHITE and color[1] >= WHITE and color[2] >= WHITE
              and not any(_inside((cx, cy), c) for c in covers)):
            how = "white text on a white page"
        if how is None:
            continue
        s = _text(raw, o, textpage)
        if not s.strip():
            continue
        cur = found.setdefault((how, in_form), [])
        if sum(len(x) for x in cur) < MAX_TEXT_PER_PAGE:
            cur.append(s)
    out = []
    for (how, in_form), parts in found.items():
        txt = re.sub(r"\s+", " ", " ".join(parts)).strip()
        if len(re.findall(r"\w", txt)) >= 3:
            h = {"page": page_no, "how": how, "text": txt[:MAX_TEXT_PER_PAGE]}
            if in_form:
                h["figure"] = True  # inside an embedded figure (Form XObject)
            out.append(h)
    return out


# ---------------------------------------------------------------- DOCX
def docx_hidden(d) -> list[dict]:
    """Runs marked hidden (w:vanish), white, or under 2pt in a python-docx Document."""
    out: dict[str, list[str]] = {}
    for p in d.paragraphs:
        for r in p.runs:
            if not r.text.strip():
                continue
            f = r.font
            how = None
            try:
                if f.hidden:
                    how = "Word hidden-text formatting"
                elif f.size is not None and f.size.pt < 2:
                    how = "tiny font (<2pt)"
                elif f.color is not None and f.color.type is not None and str(f.color.rgb).upper() in (
                        "FFFFFF", "FEFEFE", "FDFDFD"):
                    if not (r._r.rPr is not None and r._r.rPr.find(
                            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd") is not None):
                        how = "white text"
            except Exception:  # noqa: BLE001
                how = None
            if how:
                out.setdefault(how, []).append(r.text)
    return [{"page": 1, "how": k, "text": re.sub(r"\s+", " ", " ".join(v)).strip()[:MAX_TEXT_PER_PAGE]}
            for k, v in out.items() if len(re.findall(r"\w", " ".join(v))) >= 3]


# ---------------------------------------------------------------- HTML
_HIDE_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.0*)?(?:px|pt|em|rem)?\s*(?:;|$|!)"
    r"|opacity\s*:\s*0(?:\.0*)?\s*(?:;|$|!)|(?<![-\w])color\s*:\s*(?:#fff(?:fff)?\b|white\b|transparent\b)"
    r"|(?:left|top|text-indent)\s*:\s*-\d{4,}px|clip\s*:\s*rect\(\s*0",
    re.I,
)


def html_hides(tag: str, attrs: dict) -> str | None:
    """Reason this element hides its text from a human reader, or None."""
    if "hidden" in attrs and tag not in ("input",):
        return "HTML hidden attribute"
    style = attrs.get("style") or ""
    m = _HIDE_STYLE.search(style)
    if m:
        bg = re.search(r"background(?:-color)?\s*:\s*([^;]+)", style, re.I)
        if "color" in m.group(0).lower() and bg and not re.search(r"#fff|white|transparent", bg.group(1), re.I):
            return None  # white on a coloured background is visible
        return f"CSS {m.group(0).strip().rstrip(';')}"
    return None
