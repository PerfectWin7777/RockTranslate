"""
RockTranslate — OCR: a searchable, translatable text layer for scanned pages.

A scanned page is a picture with no text. Once an engine has read its lines
(text + box), `add_text_layer` writes them into a copy of the PDF as
invisible text (render mode 3), the way Tesseract does: the page looks the
same, but it can be selected, searched, extracted and translated.

The text uses a "glyphless" font: an embedded TrueType font of empty glyphs,
one per UTF-16 code used up to the highest one, and a ToUnicode map giving
each code its Unicode value. So any script fits (Latin, Greek, CJK...) and
the compressed font weighs a few KB.

    >>> pages_without_text("scan.pdf")
    [0, 1, 2]
    >>> lines = [{"text": "Abstract", "box": [0.1, 0.08, 0.2, 0.02]}]
    >>> add_text_layer("scan.pdf", "scan_ocr.pdf", {0: lines})

A line's box is (x, y, width, height) as fractions of the page as shown
(origin top-left, after /Rotate), the convention of annotate.py.

Path: src/rocktranslate/core/ocr.py
Author: RockTranslate Contributors
License: MIT License
"""

import re
import struct
import zlib
from typing import Any, Dict, Iterable, List, Optional, Sequence

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject,
                           NameObject, NumberObject, StreamObject, TextStringObject)

from .annotate import rotate_fraction

FONT_NAME = "/RTOcr"
# Advance width of every character, in 1/1000 of the font size
CHAR_WIDTH = 500
# A page with fewer extractable characters than this counts as having no text
MIN_TEXT_CHARS = 20
# A line's box runs from the top of its tallest letters to the bottom of its
# descenders: the font size is about 0.82 of it, the baseline 0.2 above its bottom
BOX_TO_SIZE = 0.82
DESCENT = 0.2
# Glyphs of the font: one per UTF-16 code unit up to U+FFEF. pdf2htmlEX
# cannot load a font of 65,533 glyphs or more (65,521 loads), and the
# Specials block above (U+FFF0-U+FFFF) holds no letter anyway.
MAX_GLYPHS = 0xFFF0


# ── glyphless TrueType font ─────────────────────────────────────────────────
def _table_checksum(data: bytes) -> int:
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}L", data)) & 0xFFFFFFFF


def glyphless_font(num_glyphs: int = 2) -> bytes:
    """A valid TrueType font of empty glyphs, all 500 units wide, one per CID.

    One glyph per UTF-16 code (CIDToGIDMap /Identity) rather than a single
    glyph shared by every code: converters such as pdf2htmlEX rebuild the
    font with one Unicode value per glyph, and a shared glyph kept only the
    first character, the other ones falling back to a font of other widths.
    Every table but loca and hmtx is constant; both are zeros, which the
    PDF's Flate filter shrinks to almost nothing.
    """
    units = 1000
    num_glyphs = max(2, min(int(num_glyphs), MAX_GLYPHS))
    head = struct.pack(">LLLLHHqqhhhhHHhhh", 0x00010000, 0x00010000, 0, 0x5F0F3CF5, 0, units,
                       0, 0, 0, 0, CHAR_WIDTH, units, 0, 8, 2, 0, 0)
    hhea = struct.pack(">LhhhH" + "h" * 11 + "H", 0x00010000, units, 0, 0, CHAR_WIDTH, 0, 0,
                       CHAR_WIDTH, 1, 0, 0, 0, 0, 0, 0, 0, 1)
    maxp = struct.pack(">LHHHHHHHHHHHHHH", 0x00010000, num_glyphs, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0)
    # One full metric, then a left side bearing per other glyph: all share the advance
    hmtx = struct.pack(">Hh", CHAR_WIDTH, 0) + b"\0\0" * (num_glyphs - 1)
    loca = b"\0\0" * (num_glyphs + 1)            # every glyph empty (short offsets)
    glyf = b""
    # cmap format 4 mapping the space to glyph 1: the PDF reaches the glyphs
    # through CIDToGIDMap, the cmap is only there because TrueType requires one
    end_codes, start_codes, deltas = (0x0020, 0xFFFF), (0x0020, 0xFFFF), (1 - 0x0020, 1)
    seg = struct.pack(">HHHHHH", 4, 0, 0, 4, 4, 1) + struct.pack(">H", 0)
    seg += struct.pack(">HH", *end_codes) + struct.pack(">H", 0) + struct.pack(">HH", *start_codes)
    seg += struct.pack(">hh", *deltas) + struct.pack(">HH", 0, 0)
    seg = seg[:2] + struct.pack(">H", len(seg)) + seg[4:]
    cmap = struct.pack(">HHHHL", 0, 1, 3, 1, 12) + seg
    name_str = "GlyphLessFont".encode("utf-16-be")
    name = struct.pack(">HHH", 0, 1, 18) + struct.pack(">HHHHHH", 3, 1, 0x409, 6, len(name_str), 0) + name_str
    post = struct.pack(">LLhhLLLLL", 0x00030000, 0, 0, 0, 1, 0, 0, 0, 0)
    tables = {b"cmap": cmap, b"glyf": glyf, b"head": head, b"hhea": hhea,
              b"hmtx": hmtx, b"loca": loca, b"maxp": maxp, b"name": name, b"post": post}
    tags = sorted(tables)
    num = len(tags)
    entry_selector = num.bit_length() - 1
    search_range = (1 << entry_selector) * 16
    out = struct.pack(">LHHHH", 0x00010000, num, search_range, entry_selector, num * 16 - search_range)
    offset = 12 + 16 * num
    directory, body = b"", b""
    for tag in tags:
        data = tables[tag]
        directory += struct.pack(">4sLLL", tag, _table_checksum(data), offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(out + directory + body)
    # head.checkSumAdjustment makes the whole font sum to 0xB1B0AFBA
    head_at = offset + sum(len(tables[t]) + (-len(tables[t]) % 4) for t in tags[:tags.index(b"head")])
    adjust = (0xB1B0AFBA - _table_checksum(bytes(font))) & 0xFFFFFFFF
    font[head_at + 8:head_at + 12] = struct.pack(">L", adjust)
    return bytes(font)


_TO_UNICODE = b"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identify-UCS def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
1 beginbfrange
<0000> <FFFF> <0000>
endbfrange
endcmap
CMapName currentdict /CMap defineresource pop
end
end
"""


def _stream(writer: PdfWriter, data: bytes, **entries: Any) -> Any:
    s = StreamObject()
    s._data = zlib.compress(data)
    s[NameObject("/Filter")] = NameObject("/FlateDecode")
    for key, value in entries.items():
        s[NameObject("/" + key)] = value
    return writer._add_object(s)


def _font_dict(writer: PdfWriter, num_glyphs: int) -> Any:
    """The Type0 glyphless font (Identity-H: each character is its UTF-16 code unit)."""
    ttf = glyphless_font(num_glyphs)
    descriptor = DictionaryObject({
        NameObject("/Type"): NameObject("/FontDescriptor"),
        NameObject("/FontName"): NameObject("/GlyphLessFont"),
        NameObject("/Flags"): NumberObject(5),
        NameObject("/FontBBox"): ArrayObject([NumberObject(0), NumberObject(0),
                                              NumberObject(CHAR_WIDTH), NumberObject(1000)]),
        NameObject("/ItalicAngle"): NumberObject(0),
        NameObject("/Ascent"): NumberObject(1000),
        NameObject("/Descent"): NumberObject(0),
        NameObject("/CapHeight"): NumberObject(1000),
        NameObject("/StemV"): NumberObject(80),
        NameObject("/FontFile2"): _stream(writer, ttf, Length1=NumberObject(len(ttf))),
    })
    descendant = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/CIDFontType2"),
        NameObject("/BaseFont"): NameObject("/GlyphLessFont"),
        NameObject("/CIDSystemInfo"): DictionaryObject({
            NameObject("/Registry"): TextStringObject("Adobe"),
            NameObject("/Ordering"): TextStringObject("Identity"),
            NameObject("/Supplement"): NumberObject(0),
        }),
        NameObject("/FontDescriptor"): writer._add_object(descriptor),
        NameObject("/DW"): NumberObject(CHAR_WIDTH),
        NameObject("/CIDToGIDMap"): NameObject("/Identity"),
    })
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type0"),
        NameObject("/BaseFont"): NameObject("/GlyphLessFont"),
        NameObject("/Encoding"): NameObject("/Identity-H"),
        NameObject("/DescendantFonts"): ArrayObject([writer._add_object(descendant)]),
        NameObject("/ToUnicode"): _stream(writer, _TO_UNICODE),
    })
    return writer._add_object(font)


# ── text layer ──────────────────────────────────────────────────────────────
def _num(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") or "0"


_SPECIALS = re.compile("[\ufff0-\uffff]")


def _clean(text: str) -> str:
    # The Specials block has no glyph in the font: U+FFFD, an engine's mark
    # for an unreadable letter, becomes "?", the other ones are dropped
    text = _SPECIALS.sub(lambda m: "?" if m.group() == "\ufffd" else "", str(text or ""))
    return " ".join(text.split())


def _line_ops(page: Any, line: Dict[str, Any], size_pt: Optional[float] = None) -> Optional[str]:
    """
    Content-stream operators drawing one OCR line as invisible text. size_pt
    is the font size to use (lines of one paragraph share it, see
    _shared_sizes); by default it follows the line's box.
    """
    text = _clean(line.get("text"))
    box = line.get("box")
    if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    crop = page.cropbox
    left, bottom = float(crop.left), float(crop.bottom)
    width, height = float(crop.right) - left, float(crop.top) - bottom
    # Back to the unrotated page, then to user space (origin bottom-left)
    fx, fy, fw, fh = rotate_fraction((x, y, w, h), -rotation)
    vertical = rotation in (90, 270)
    x0 = left + fx * width
    x1 = left + (fx + fw) * width
    y_top = bottom + (1 - fy) * height
    y_bot = bottom + (1 - fy - fh) * height
    units = text.encode("utf-16-be")
    n_units = len(units) // 2
    if vertical:
        # The line runs along the unrotated page's y axis
        box_h = x1 - x0
        size = size_pt or BOX_TO_SIZE * box_h
        length = y_top - y_bot
        descent = DESCENT * box_h
        matrix = (0, 1, -1, 0, x1 - descent, y_bot) if rotation == 90 else (0, -1, 1, 0, x0 + descent, y_top)
    else:
        box_h = y_top - y_bot
        size = size_pt or BOX_TO_SIZE * box_h
        length = x1 - x0
        descent = DESCENT * box_h
        if rotation == 180:
            matrix = (-1, 0, 0, -1, x1, y_top - descent)
        else:
            matrix = (1, 0, 0, 1, x0, y_bot + descent)
    if size <= 0 or length <= 0:
        return None
    natural = n_units * CHAR_WIDTH / 1000.0 * size
    scale = 100.0 * length / natural if natural > 0 else 100.0
    return ("BT 3 Tr {font} {size} Tf {tz} Tz {m} Tm <{hex}> Tj ET".format(
        font=FONT_NAME, size=_num(size), tz=_num(scale),
        m=" ".join(_num(v) for v in matrix), hex=units.hex().upper()))


def _box_height_pt(page: Any, line: Dict[str, Any]) -> float:
    rotation = int(page.get("/Rotate", 0) or 0) % 360
    crop = page.cropbox
    span = (float(crop.right) - float(crop.left)) if rotation in (90, 270) else (float(crop.top) - float(crop.bottom))
    try:
        return float(line["box"][3]) * span
    except (KeyError, IndexError, TypeError, ValueError):
        return 0.0


def _shared_sizes(heights: Sequence[float]) -> List[Optional[float]]:
    """
    One font size per group of similar line heights. OCR boxes of one
    paragraph differ by their ascenders and descenders; without a shared
    size each line would be a different font size, and the translation
    could not join them into one paragraph.
    """
    order = sorted((h, i) for i, h in enumerate(heights) if h > 0)
    sizes: List[Optional[float]] = [None] * len(heights)
    group: List[int] = []
    start = 0.0

    def close() -> None:
        if group:
            hs = sorted(heights[i] for i in group)
            size = round(2 * BOX_TO_SIZE * hs[len(hs) // 2]) / 2       # nearest half point
            for i in group:
                sizes[i] = max(size, 1.0)

    for h, i in order:
        if group and h > start * 1.18:
            close()
            group = []
        if not group:
            start = h
        group.append(i)
    close()
    return sizes


def add_text_layer(pdf_in: str, pdf_out: str, pages: Dict[int, Sequence[Dict[str, Any]]],
                   password: Optional[str] = None) -> int:
    """
    Writes a copy of `pdf_in` with each page's OCR lines as invisible text.
    `pages` maps a 0-based page index to its lines ({"text", "box"}).
    Returns the number of lines written. The source PDF is never modified.
    """
    reader = PdfReader(pdf_in)
    if reader.is_encrypted:
        reader.decrypt(password or "")
    writer = PdfWriter(clone_from=reader)
    font = None
    written = 0
    # The font holds a glyph for every code up to the highest one used
    codes = [ord(c) if ord(c) < 0x10000 else 0xDBFF
             for lines in pages.values() for line in (lines or [])
             for c in _clean(line.get("text") if isinstance(line, dict) else "")]
    num_glyphs = max(codes, default=0x20) + 1
    for index, lines in sorted(pages.items()):
        if not 0 <= int(index) < len(writer.pages):
            continue
        page = writer.pages[int(index)]
        lines = list(lines or [])
        sizes = _shared_sizes([_box_height_pt(page, line) for line in lines])
        ops = [op for op in (_line_ops(page, line, size) for line, size in zip(lines, sizes)) if op]
        if not ops:
            continue
        if font is None:
            font = _font_dict(writer, num_glyphs)
        resources = page.get("/Resources")
        resources = resources.get_object() if resources is not None else DictionaryObject()
        if "/Resources" not in page:
            page[NameObject("/Resources")] = resources
        fonts = resources.get("/Font")
        fonts = fonts.get_object() if fonts is not None else DictionaryObject()
        fonts[NameObject(FONT_NAME)] = font
        resources[NameObject("/Font")] = fonts
        # Wrapped in q/Q so the page's own graphics state cannot leak into it
        content = DecodedStreamObject()
        content.set_data(("q\n" + "\n".join(ops) + "\nQ\n").encode("ascii"))
        existing = page.get_contents()
        if existing is None:
            page.replace_contents(content)
        else:
            data = b"q\n" + existing.get_data() + b"\nQ\n" + content.get_data()
            merged = DecodedStreamObject()
            merged.set_data(data)
            page.replace_contents(merged)
        page.compress_content_streams()
        written += len(ops)
    if reader.is_encrypted:
        writer.encrypt(password or "", algorithm="AES-256")
    with open(pdf_out, "wb") as f:
        writer.write(f)
    return written


# ── pages that need OCR ─────────────────────────────────────────────────────
def _has_image(page: Any) -> bool:
    resources = page.get("/Resources")
    if resources is None:
        return False
    xobjects = resources.get_object().get("/XObject")
    if xobjects is None:
        return False
    for ref in xobjects.get_object().values():
        obj = ref.get_object()
        if obj.get("/Subtype") == "/Image":
            return True
        if obj.get("/Subtype") == "/Form" and _has_image(obj):
            return True
    return False


def pages_without_text(pdf_path: str, password: Optional[str] = None) -> List[int]:
    """0-based indices of the pages that show a picture but have (almost) no text."""
    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        reader.decrypt(password or "")
    found: List[int] = []
    for index, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if len("".join(text.split())) < MIN_TEXT_CHARS and _has_image(page):
            found.append(index)
    return found


def lines_from_json(items: Iterable[Any]) -> List[Dict[str, Any]]:
    """Keeps the well-formed lines of an engine's answer, boxes clamped to the page."""
    out: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = _clean(item.get("text"))
        box = item.get("box")
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            x, y, w, h = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
        w, h = min(max(w, 0.0), 1.0 - x), min(max(h, 0.0), 1.0 - y)
        if w > 0 and h > 0:
            out.append({"text": text, "box": [x, y, w, h]})
    return out
