"""
RockTranslate — highlights written back into the PDF.

The reader's highlights (page + rectangles as fractions of the page shown by
PDF.js, color, note) become real /Highlight annotations in a copy of the PDF,
so they show in Acrobat, Edge, Zotero, Okular... The note of a highlight is
the annotation's comment. The shapes drawn in the viewer (rectangle, ellipse,
line, arrow) become /Square, /Circle and /Line annotations. The source PDF is
never modified.

    >>> write_highlights("paper.pdf", "paper_highlights.pdf", items)
    >>> write_annotations("paper.pdf", "paper_annotated.pdf", items, shapes)

Path: src/rocktranslate/core/annotate.py
Author: RockTranslate Contributors
License: MIT License
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight
from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject

Fraction = Tuple[float, float, float, float]          # x, y, width, height in [0, 1], origin top-left


def rotate_fraction(rect: Sequence[float], degrees: int) -> Fraction:
    """A page-fraction rectangle seen after turning the page clockwise by `degrees` (0/90/180/270)."""
    x, y, w, h = (float(v) for v in rect)
    d = degrees % 360
    if d == 90:
        return (1 - y - h, x, h, w)
    if d == 180:
        return (1 - x - w, 1 - y - h, w, h)
    if d == 270:
        return (y, 1 - x - w, h, w)
    return (x, y, w, h)


def _color(value: str) -> str:
    value = (value or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return value.lower() if len(value) == 6 and all(c in "0123456789abcdefABCDEF" for c in value) else "ffe066"


def _quads(page: Any, rects: Iterable[Sequence[float]]) -> Tuple[List[float], Tuple[float, float, float, float]]:
    """PDF quad points (x1 y1 x2 y2 x3 y3 x4 y4 per rectangle) and their bounding box, in user space."""
    box = page.cropbox
    left, bottom, right, top = float(box.left), float(box.bottom), float(box.right), float(box.top)
    width, height = right - left, top - bottom
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    quads: List[float] = []
    xs: List[float] = []
    ys: List[float] = []
    for rect in rects:
        # PDF.js shows the page turned by /Rotate: undo it to get unrotated fractions
        x, y, w, h = rotate_fraction(rect, -rotation)
        x0, x1 = left + x * width, left + (x + w) * width
        y_top, y_bottom = top - y * height, top - (y + h) * height
        quads += [x0, y_top, x1, y_top, x0, y_bottom, x1, y_bottom]
        xs += [x0, x1]
        ys += [y_top, y_bottom]
    return quads, (min(xs), min(ys), max(xs), max(ys))


# Reader mark kinds -> PDF text-markup annotation subtypes
_MARKUP_SUBTYPES = {"highlight": "/Highlight", "underline": "/Underline", "strike": "/StrikeOut"}


def _open_writer(pdf_in: str, password: Optional[str]) -> PdfWriter:
    reader = PdfReader(pdf_in)
    if reader.is_encrypted:
        reader.decrypt(password or "")
    return PdfWriter(clone_from=reader)


def _add_highlights(writer: PdfWriter, highlights: Iterable[Dict[str, Any]], author: str) -> int:
    count = 0
    for item in highlights or []:
        page_no = int(item.get("page") or 0)
        rects = [r for r in (item.get("rects") or []) if len(r) == 4 and r[2] > 0 and r[3] > 0]
        if not (1 <= page_no <= len(writer.pages)) or not rects:
            continue
        page = writer.pages[page_no - 1]
        quads, rect = _quads(page, rects)
        annotation = Highlight(rect=rect, quad_points=ArrayObject(FloatObject(v) for v in quads),
                               highlight_color=_color(item.get("color", "")))
        # Same text-markup dictionary (QuadPoints, C), other subtype
        kind = str(item.get("kind") or "highlight")
        if kind in _MARKUP_SUBTYPES:
            annotation[NameObject("/Subtype")] = NameObject(_MARKUP_SUBTYPES[kind])
        note = str(item.get("note") or "").strip()
        if note:
            annotation[NameObject("/Contents")] = TextStringObject(note)
        annotation[NameObject("/T")] = TextStringObject(author)
        writer.add_annotation(page_number=page_no - 1, annotation=annotation)
        count += 1
    return count


def write_highlights(pdf_in: str, pdf_out: str, highlights: Iterable[Dict[str, Any]],
                     password: Optional[str] = None, author: str = "RockTranslate") -> int:
    """
    Copies `pdf_in` to `pdf_out` with one /Highlight annotation per highlight.
    Highlights: {page (1-based), rects [[x, y, w, h], ...], color '#rrggbb', note, text,
    kind 'highlight' | 'underline' | 'strike' (default highlight)}.
    Returns the number of annotations written.
    """
    return write_annotations(pdf_in, pdf_out, highlights, (), password=password, author=author)


# ── Shapes: rectangle, ellipse, line, arrow ───────────────────────────────────
# Drawn in the viewer (assets/ui/js/shapes.js) as fractions of the page shown by
# PDF.js without the reader's rotation, like the highlights. Written as /Square,
# /Circle and /Line annotations with their own appearance, so every reader shows
# them the same way.

SHAPE_KINDS = {"rect": "/Square", "ellipse": "/Circle", "line": "/Line", "arrow": "/Line"}
SHAPE_FILLS = ("none", "tint", "solid")
TINT_OPACITY = 0.25          # "light fill": same value as the viewer
_KAPPA = 0.5522847498        # Bezier control distance of a quarter circle


def _rgb(value: str) -> Tuple[float, float, float]:
    value = (value or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    try:
        if len(value) != 6:
            raise ValueError
        return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (0.898, 0.22, 0.231)                                        # the viewer's red


def _fraction_point(value: Any) -> Optional[Tuple[float, float]]:
    try:
        x, y = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if x != x or y != y:                                                   # NaN
        return None
    return (min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))


def _user_point(page: Any, point: Tuple[float, float]) -> Tuple[float, float]:
    """Page fraction (as PDF.js shows the page, origin top-left) -> PDF user space."""
    box = page.cropbox
    left, bottom, right, top = float(box.left), float(box.bottom), float(box.right), float(box.top)
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    x, y, _, _ = rotate_fraction((point[0], point[1], 0, 0), -rotation)
    return left + x * (right - left), top - y * (top - bottom)


def arrow_head(x1: float, y1: float, x2: float, y2: float, width: float) -> List[Tuple[float, float]]:
    """The two ends of the open arrow head at (x2, y2): same size as in the viewer."""
    import math
    length, angle = 4 + 3 * width, math.pi / 7
    a = math.atan2(y1 - y2, x1 - x2)
    return [(x2 + length * math.cos(a + angle), y2 + length * math.sin(a + angle)),
            (x2 + length * math.cos(a - angle), y2 + length * math.sin(a - angle))]


def _n(v: float) -> str:
    return ("%.3f" % v).rstrip("0").rstrip(".") or "0"


def _shape_appearance(kind: str, p1: Tuple[float, float], p2: Tuple[float, float],
                      rgb: Tuple[float, float, float], width: float, fill: str) -> Tuple[str, List[float]]:
    """Content stream (user space) and its bounding box."""
    col = " ".join(_n(c) for c in rgb)
    pen = [f"{col} RG", f"{_n(width)} w", "1 J", "1 j"]
    pad = width / 2
    (x1, y1), (x2, y2) = p1, p2
    if kind in ("rect", "ellipse"):
        x0, x3, y0, y3 = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
        if kind == "rect":
            path = f"{_n(x0)} {_n(y0)} {_n(x3 - x0)} {_n(y3 - y0)} re"
        else:
            cx, cy, rx, ry = (x0 + x3) / 2, (y0 + y3) / 2, (x3 - x0) / 2, (y3 - y0) / 2
            kx, ky = rx * _KAPPA, ry * _KAPPA
            path = " ".join([
                f"{_n(cx + rx)} {_n(cy)} m",
                f"{_n(cx + rx)} {_n(cy + ky)} {_n(cx + kx)} {_n(cy + ry)} {_n(cx)} {_n(cy + ry)} c",
                f"{_n(cx - kx)} {_n(cy + ry)} {_n(cx - rx)} {_n(cy + ky)} {_n(cx - rx)} {_n(cy)} c",
                f"{_n(cx - rx)} {_n(cy - ky)} {_n(cx - kx)} {_n(cy - ry)} {_n(cx)} {_n(cy - ry)} c",
                f"{_n(cx + kx)} {_n(cy - ry)} {_n(cx + rx)} {_n(cy - ky)} {_n(cx + rx)} {_n(cy)} c h"])
        ops: List[str] = []
        if fill == "solid":
            ops += ["q", f"{col} rg"] + pen + [f"{path} B", "Q"]
        else:
            if fill == "tint":
                # Translucent inside, opaque outline drawn on top
                ops += ["q", "/GS0 gs", f"{col} rg", f"{path} f", "Q"]
            ops += ["q"] + pen + [f"{path} S", "Q"]
        bbox = [x0 - pad, y0 - pad, x3 + pad, y3 + pad]
    else:
        ops = ["q"] + pen + [f"{_n(x1)} {_n(y1)} m {_n(x2)} {_n(y2)} l S"]
        xs, ys = [x1, x2], [y1, y2]
        if kind == "arrow":
            (hx1, hy1), (hx2, hy2) = arrow_head(x1, y1, x2, y2, width)
            ops.append(f"{_n(hx1)} {_n(hy1)} m {_n(x2)} {_n(y2)} l {_n(hx2)} {_n(hy2)} l S")
            xs += [hx1, hx2]
            ys += [hy1, hy2]
        ops.append("Q")
        bbox = [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]
    return "\n".join(ops), bbox


def _add_shapes(writer: PdfWriter, shapes: Iterable[Dict[str, Any]], author: str) -> int:
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NumberObject

    def floats(values: Iterable[float]) -> ArrayObject:
        return ArrayObject(FloatObject(round(v, 4)) for v in values)

    count = 0
    for i, item in enumerate(shapes or []):
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        try:
            page_no = int(item.get("page") or 0)
            width = min(12.0, max(0.5, float(item.get("width") or 2)))
        except (TypeError, ValueError):
            continue
        a, b = _fraction_point(item.get("a")), _fraction_point(item.get("b"))
        if kind not in SHAPE_KINDS or not (1 <= page_no <= len(writer.pages)) or a is None or b is None or a == b:
            continue
        fill = str(item.get("fill") or "none")
        if fill not in SHAPE_FILLS or kind in ("line", "arrow"):
            fill = "none"
        page = writer.pages[page_no - 1]
        p1, p2 = _user_point(page, a), _user_point(page, b)
        rgb = _rgb(str(item.get("color") or ""))
        content, bbox = _shape_appearance(kind, p1, p2, rgb, width, fill)

        resources = DictionaryObject()
        if fill == "tint":
            gs = DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"),
                                   NameObject("/ca"): FloatObject(TINT_OPACITY), NameObject("/CA"): FloatObject(1)})
            resources[NameObject("/ExtGState")] = DictionaryObject({NameObject("/GS0"): gs})
        stream = DecodedStreamObject()
        stream.set_data(content.encode("ascii"))
        stream.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                       NameObject("/FormType"): NumberObject(1), NameObject("/BBox"): floats(bbox),
                       NameObject("/Resources"): resources})
        appearance = writer._add_object(stream)

        annotation = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject(SHAPE_KINDS[kind]),
            NameObject("/Rect"): floats(bbox),
            NameObject("/C"): floats(rgb),
            NameObject("/BS"): DictionaryObject({NameObject("/Type"): NameObject("/Border"),
                                                  NameObject("/W"): FloatObject(width), NameObject("/S"): NameObject("/S")}),
            NameObject("/F"): NumberObject(4),                                   # print
            NameObject("/T"): TextStringObject(author),
            NameObject("/NM"): TextStringObject(f"rocktranslate-shape-{page_no}-{i}"),
            NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance}),
        })
        if fill in ("tint", "solid"):
            annotation[NameObject("/IC")] = floats(rgb)
        if kind in ("line", "arrow"):
            annotation[NameObject("/L")] = floats([p1[0], p1[1], p2[0], p2[1]])
            annotation[NameObject("/LE")] = ArrayObject([NameObject("/None"),
                                                         NameObject("/OpenArrow" if kind == "arrow" else "/None")])
        writer.add_annotation(page_number=page_no - 1, annotation=annotation)
        count += 1
    return count


def write_shapes(pdf_in: str, pdf_out: str, shapes: Iterable[Dict[str, Any]],
                 password: Optional[str] = None, author: str = "RockTranslate") -> int:
    """
    Copies `pdf_in` to `pdf_out` with the shapes as PDF annotations.
    Shapes: {page (1-based), kind 'rect' | 'ellipse' | 'line' | 'arrow',
    a [x, y], b [x, y] (page fractions, origin top-left), color '#rrggbb',
    width (points), fill 'none' | 'tint' | 'solid'}. Returns the number written.
    """
    return write_annotations(pdf_in, pdf_out, (), shapes, password=password, author=author)


def write_annotations(pdf_in: str, pdf_out: str, highlights: Iterable[Dict[str, Any]],
                      shapes: Iterable[Dict[str, Any]], password: Optional[str] = None,
                      author: str = "RockTranslate") -> int:
    """Highlights and shapes in one copy of `pdf_in`. Returns the number of annotations written."""
    writer = _open_writer(pdf_in, password)
    count = _add_highlights(writer, highlights, author) + _add_shapes(writer, shapes, author)
    with open(pdf_out, "wb") as f:
        writer.write(f)
    return count
