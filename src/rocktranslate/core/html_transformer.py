"""
RockTranslate — High-Fidelity Geometry-Based HTML Parser and Transformer
Path: src/rocktranslate/core/html_transformer.py

This module executes high-fidelity semantic reconstruction of PDF layouts:
1. Converts PDF documents to raw HTML utilizing local pdf2htmlEX engines.
2. Parses unscaled CSS transform matrices and dynamic spacer properties.
3. Applies a scaled hybrid grouping algorithm to prevent word fragmentation:
   - Identifies structural table breaks (scaled spaces >= THRESHOLD_PX).
   - Identifies real word spaces (2.5px <= scaled spaces < THRESHOLD_PX).
   - Identifies kerning/accent positioning (scaled spaces < 2.5px or negative),
     merging diacritics (like Moïse, Sébastien) cleanly without injecting gaps.

Author: RockTranslate Contributors
License: MIT License
Version: 1.0.0
"""

import os, sys
import queue
import math
import re
import subprocess
import threading
import time
import unicodedata
from collections import deque
from typing import Callable, Optional, Dict, Tuple, List, Set, Any
import html as _html
import lxml.html
from lxml import etree as _etree
from loguru import logger

from .config_manager import config_db
from .chunker import should_translate
# Safe imports supporting both standard package modules and direct scripts
from .constants import DEFAULT_ASSETS_DIR, ACCENTS_TO_IGNORE, THRESHOLD_PX
from .downloader import check_and_download_pdf2htmlex, pdf2htmlex_data_dir
from .proc import NO_WINDOW, kill_tree, process_cpu_seconds

# Seconds without any stderr output before the conversion is considered hung.
# A total time limit would kill legitimate long conversions of large documents,
# so only inactivity is punished: a healthy conversion always emits progress.
STALL_TIMEOUT_SECONDS = 30.0
# Before its FIRST output line pdf2htmlEX may legitimately stay silent for a
# long time (Windows: font cache build on a cold start).
STARTUP_GRACE_SECONDS = 120.0
# Bumped when the raw conversion options change (cached raw HTML is redone)
RAW_LAYOUT_VERSION = 3
# Liveness while pdf2htmlEX is silent: CPU time is sampled every few seconds;
# a busy process is given more time, up to a hard cap of silence.
CPU_CHECK_SECONDS = 5.0
MAX_BUSY_SILENCE_SECONDS = 900.0

# Last pdf2htmlEX failure reason (stderr tail), surfaced to the UI/CLI.
LAST_CONVERSION_ERROR: Dict[str, str] = {"message": ""}


# ── Tree helpers ─────────────────────────────────────────────────────────────
# instrument_html works on an lxml tree (parsing and serializing with
# BeautifulSoup took half of its time). The CSS readers and a few helpers below
# also accept a BeautifulSoup tree, for callers that still pass one.
_LxmlElement = _etree._Element


def _is_lxml(node: Any) -> bool:
    return isinstance(node, _LxmlElement)


def _tag(node: Any) -> Optional[str]:
    """Tag name of an element, None for text and comments."""
    if _is_lxml(node):
        return node.tag if isinstance(node.tag, str) else None
    return getattr(node, "name", None)


def _cls(node: Any) -> List[str]:
    """CSS classes of an element as a list ([] for text)."""
    try:
        value = node.get("class")
    except AttributeError:      # text, None
        return []
    if not value:
        return []
    if type(value) is str:
        return value.split()
    return [str(c) for c in value]


def _text(node: Any) -> str:
    """All the text under a node (comments excluded)."""
    if isinstance(node, str):
        return str(node)
    if _is_lxml(node):
        if not isinstance(node.tag, str):
            return ""
        if not len(node):
            return node.text or ""
        return "".join(node.itertext())
    return node.get_text()


def _set(node: Any, name: str, value: str) -> None:
    if _is_lxml(node):
        node.set(name, value)
    else:
        node[name] = value


def _pieces(el: Any) -> List[Any]:
    """Children of an element, text runs as str, in document order. On an
    lxml tree the text after each child (its tail) becomes a piece of its own
    and is taken off the child, so moving the child never carries it along."""
    if not _is_lxml(el):
        return list(el.contents)
    out: List[Any] = []
    if el.text:
        out.append(el.text)
    for child in list(el):
        tail = child.tail
        child.tail = None
        out.append(child)
        if tail:
            out.append(tail)
    return out


def _append(parent: Any, node: Any) -> None:
    """Append an element or a text run at the end of an element."""
    if not _is_lxml(parent):
        parent.append(node)
        return
    if isinstance(node, str):
        if len(parent):
            last = parent[-1]
            last.tail = (last.tail or "") + node
        else:
            parent.text = (parent.text or "") + node
    else:
        parent.append(node)


def _inner_html(el: Any) -> str:
    """HTML of an element's content, without the element itself."""
    if not len(el):
        return _html.escape(el.text or "", quote=False)
    # One serialization of the element, its own tags cut off: the start tag
    # ends at the first ">" (attribute values are escaped, so hold none).
    whole = lxml.html.tostring(el, encoding="unicode", with_tail=False)
    return whole[whole.index(">") + 1:whole.rindex("<")]


def _new(tag: str, attrs: Optional[Dict[str, str]] = None, text: Optional[str] = None) -> Any:
    el = lxml.html.Element(tag)
    for name, value in (attrs or {}).items():
        el.set(name, value)
    if text is not None:
        el.text = text
    return el


def _style_tags(doc: Any) -> List[Any]:
    if _is_lxml(doc):
        return list(doc.iter("style"))
    return doc.find_all(["style"])


def _css(tag: Any, string: bool = False) -> str:
    """Text of a <style> element (string=True: BeautifulSoup's .string)."""
    if _is_lxml(tag):
        return tag.text or ""
    return (tag.string or "") if string else tag.get_text()

def _remove_quietly(path: str) -> None:
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def convert_pdf_to_html(
    pdf_path: str,
    assets_dir: str = DEFAULT_ASSETS_DIR,
    on_progress: Optional[Callable[[int, int], None]] = None,
    stall_timeout: float = STALL_TIMEOUT_SECONDS,
    startup_grace: float = STARTUP_GRACE_SECONDS,
    timeout: Optional[float] = None,
    output_dir: Optional[str] = None,
    check_cancelled: Optional[Callable[[], bool]] = None,
    env: Optional[Dict[str, str]] = None,
    first_page: Optional[int] = None,
    last_page: Optional[int] = None,
    user_password: Optional[str] = None,
) -> Optional[str]:
    """
    Converts a source PDF into raw HTML using the local pdf2htmlEX executable.
    Streams execution output in real-time to report compilation progress per page.

    Robustness is enforced through an inactivity watchdog rather than a total
    timeout: if pdf2htmlEX stops emitting output for `stall_timeout` seconds
    (infinite loop on complex LaTeX/arXiv mathematical fonts), the process is
    killed and None is returned. An optional global `timeout` can still cap the
    whole conversion for callers that need a hard budget.

    Args:
        pdf_path: The filesystem path to the target PDF file.
        assets_dir: Assets folder storing the external pdf2htmlEX compiler.
        on_progress: Optional callback progress tracker (current_page, total_pages).
        stall_timeout: Max seconds of silence from pdf2htmlEX before it is killed.
        startup_grace: Max silence allowed before the FIRST output line (cold start).
        timeout: Optional hard cap in seconds for the entire conversion.
        output_dir: Optional directory where the raw HTML (and its assets) are
            written. Defaults to the PDF's own directory.
        check_cancelled: Optional polling callback; when it returns True the
            conversion is aborted and the process killed immediately.
        user_password: Password of PDFs that require one to be opened.

    Copy/print permission flags ("DRM") are ignored (--no-drm 1): the user can
    already read the document, and pdf2htmlEX would otherwise refuse to convert
    perfectly readable publisher PDFs.

    Returns:
        Optional[str]: Absolute path to the generated raw HTML, or None if failed.
    """
    pdf2htmlex_exe = check_and_download_pdf2htmlex(assets_dir)
    if not pdf2htmlex_exe:
        logger.error("pdf2htmlEX executable could not be resolved.")
        return None

    pdf_dir: str = os.path.dirname(os.path.abspath(pdf_path))
    pdf_filename: str = os.path.basename(pdf_path)
    html_filename: str = f"{os.path.splitext(pdf_filename)[0]}_raw.html"

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        output_dir_abs: str = os.path.abspath(output_dir)
        output_html_path = os.path.join(output_dir_abs, html_filename)
        cmd_pdf_ref: str = os.path.abspath(pdf_path)
        # Legacy pdf2htmlEX Windows builds prefix the output with "./" and cannot
        # open absolute output paths: the output name must stay relative to cwd.
        cmd_output_ref: str = html_filename
    else:
        output_html_path = os.path.join(pdf_dir, html_filename)
        cmd_pdf_ref = pdf_filename
        cmd_output_ref = html_filename

    # Page images are written as separate files next to the HTML (only inside a
    # dedicated output folder): base64-embedded images made the HTML up to ~95%
    # images, i.e. hundreds of MB for image-heavy papers, which every later step
    # (parsing, geometry, the GUI pane, printing) had to load again.
    external_images = bool(output_dir)
    layout_marker = os.path.join(os.path.dirname(output_html_path),
                                 f".{os.path.splitext(html_filename)[0]}.layout-v{RAW_LAYOUT_VERSION}")

    # Bypass compilation ONLY if raw HTML is already generated, not empty, and
    # was produced with the current conversion options.
    if (os.path.exists(output_html_path) and os.path.getsize(output_html_path) > 0
            and (not external_images or os.path.exists(layout_marker))):
        logger.info(f"Raw HTML already exists and is valid. Skipping compilation for: {pdf_filename}")
        return output_html_path

    # pdf2htmlEX writes to a temporary name that is atomically renamed on
    # success, so a killed/cancelled run never leaves a truncated HTML behind
    # that the "already converted" fast path above would reuse.
    partial_filename = f"{os.path.splitext(html_filename)[0]}.partial.html"
    partial_html_path = os.path.join(os.path.dirname(output_html_path), partial_filename)
    cmd_output_ref = partial_filename
    if os.path.exists(partial_html_path):
        try:
            os.remove(partial_html_path)
        except OSError:
            pass

    cmd: List[str] = [os.path.abspath(pdf2htmlex_exe), "--zoom", "1.3", "--no-drm", "1"]
    if external_images:
        cmd += ["--embed-image", "0"]
    if sys.platform == "win32":
        # Windows build: the Splash raster background renderer (png/jpg) crashes
        # on some machines; the Cairo SVG renderer is stable and vector-sharp.
        cmd += ["--bg-format", "svg"]
    if user_password:
        cmd += ["--user-password", user_password]
    data_dir = pdf2htmlex_data_dir(pdf2htmlex_exe)
    if data_dir:
        cmd += ["--data-dir", data_dir]
    # Page-range conversion on the ORIGINAL file: parallel workers convert
    # disjoint ranges without any PDF extraction step (extracting pages with
    # pypdf produces resource-truncated PDFs this legacy binary crashes on).
    if first_page is not None:
        cmd += ["-f", str(int(first_page))]
    if last_page is not None:
        cmd += ["-l", str(int(last_page))]
    # Options first, positional arguments last
    cmd += [cmd_pdf_ref, cmd_output_ref]

    LAST_CONVERSION_ERROR["message"] = ""
    logger.info(f"Starting high-fidelity conversion of PDF: {pdf_filename}")

    # ── WINDOWS CRASH PROTECTION ──
    if sys.platform == "win32":
        import ctypes
        # Disable Windows GPF error dialog popups ("Application has stopped working").
        # This ensures that if the process crashes, it terminates immediately
        # instead of hanging in memory waiting for a user click.
        ctypes.windll.kernel32.SetErrorMode(0x0002)

    process = subprocess.Popen(
        cmd,
        cwd=output_dir or pdf_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,                  # Line buffered output
        universal_newlines=True,    # Translates carriage returns (\r) to newlines (\n)
        env=env,                    # Parallel workers pass an isolated TEMP/TMP here
        **NO_WINDOW,                # no console window popping up from the GUI (Windows)
    )

    # ── NON-BLOCKING PIPE READER ──
    # stderr is consumed on a dedicated thread and forwarded through a queue so
    # the main loop can wait with a timeout (select() is unreliable on Windows
    # pipes) instead of blocking forever on readline().
    stderr_queue: "queue.Queue[Optional[str]]" = queue.Queue()

    def _read_stderr() -> None:
        try:
            for line in process.stderr:  # type: ignore[union-attr]
                stderr_queue.put(line)
        finally:
            stderr_queue.put(None)  # EOF sentinel

    threading.Thread(target=_read_stderr, name="pdf2htmlex-stderr", daemon=True).start()

    deadline: Optional[float] = (time.monotonic() + timeout) if timeout else None
    last_progress: Tuple[int, int] = (0, 0)
    stderr_tail: "deque" = deque(maxlen=40)

    seen_output = False
    while True:
        wait_budget = stall_timeout if seen_output else max(stall_timeout, startup_grace)
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.error(f"pdf2htmlEX conversion exceeded the {timeout}s total budget on: {pdf_filename}")
                kill_tree(process)
                return None
            wait_budget = min(wait_budget, remaining)

        # Poll in short slices so cancellation stays responsive while the queue
        # is idle; silence across the whole budget still means the process hung.
        line: Optional[str] = None
        stalled = True
        silence_start = time.monotonic()
        stall_deadline = silence_start + wait_budget
        cpu_seen = process_cpu_seconds(process.pid)
        next_cpu_check = silence_start + CPU_CHECK_SECONDS
        while time.monotonic() < stall_deadline:
            # Silent but still burning CPU = working (a huge page image can take
            # minutes to encode without a progress line), not hung.
            now = time.monotonic()
            if now >= next_cpu_check:
                next_cpu_check = now + CPU_CHECK_SECONDS
                cpu_now = process_cpu_seconds(process.pid)
                if cpu_now is not None and cpu_seen is not None and cpu_now - cpu_seen >= 0.5:
                    if now - silence_start < MAX_BUSY_SILENCE_SECONDS:
                        stall_deadline = max(stall_deadline, now + stall_timeout)
                cpu_seen = cpu_now if cpu_now is not None else cpu_seen
            if check_cancelled is not None and check_cancelled():
                logger.info("pdf2htmlEX conversion cancelled by caller. Terminating the process.")
                kill_tree(process)
                _remove_quietly(partial_html_path)
                return None
            try:
                line = stderr_queue.get(timeout=1.0)
                stalled = False
                seen_output = True
                break
            except queue.Empty:
                continue

        if stalled:
            wait_budget = time.monotonic() - silence_start
            logger.error(
                f"pdf2htmlEX stalled for {wait_budget:.0f}s without output on: {pdf_filename}. "
                "Terminating the hung process."
            )
            kill_tree(process)
            _remove_quietly(partial_html_path)
            LAST_CONVERSION_ERROR["message"] = f"pdf2htmlEX stalled for {wait_budget:.0f}s (no progress, no CPU activity)"
            # TODO: If local compilation fails or times out, implement an automatic fallback
            # to a remote serverless cloud-rendering API to convert complex LaTeX documents.
            return None

        if line is None:
            break  # EOF: process stderr stream terminated

        stderr_tail.append(line.rstrip())
        # Parse progress metrics (Format: "Working: 12/30")
        match = re.search(r"Working:\s*(\d+)/(\d+)", line)
        if match:
            last_progress = (int(match.group(1)), int(match.group(2)))
            if on_progress:
                on_progress(last_progress[0], last_progress[1])

    process.wait()

    if last_progress != (0, 0) and on_progress:
        on_progress(last_progress[0], last_progress[1])

    if process.returncode == 0 and os.path.exists(partial_html_path) and os.path.getsize(partial_html_path) > 0:
        os.replace(partial_html_path, output_html_path)
        if external_images:
            try:
                with open(layout_marker, "w", encoding="utf-8") as f:
                    f.write("external page images\n")
            except OSError:
                pass
        logger.info("Raw HTML file generated successfully.")
        return output_html_path

    try:
        if os.path.exists(partial_html_path):
            os.remove(partial_html_path)
    except OSError:
        pass

    logger.error(f"pdf2htmlEX exited with error code: {process.returncode}")
    for tail_line in list(stderr_tail)[-5:]:
        logger.error(f"pdf2htmlEX stderr | {tail_line}")
    LAST_CONVERSION_ERROR["message"] = " | ".join(
        l for l in list(stderr_tail)[-3:] if l and not l.startswith(("Working", "Preprocessing"))
    )[:400]

    # TODO: In the main UI window, handle the None return value by displaying a clear
    # and friendly error message explaining that this PDF contains unsupported fonts.
    return None




def parse_matrix_classes(soup: Any) -> Dict[str, Tuple[float, float]]:
    """
    Parses unscaled CSS transform matrix properties from style tags.
    Robust pattern tolerating spaces, negative signs, and multiple rules.
    (e.g., .m0 { transform: matrix(0.125, 0, 0, 0.125, 0, 0); } -> {'m0': (0.125, 0.125)})
    
    Args:
        soup: Parsed raw HTML (lxml tree, or BeautifulSoup).

    Returns:
        Dict[str, Tuple[float, float]]: Mapping of matrix classes to (scaleX, scaleY) factors.
    """
    matrix_map: Dict[str, Tuple[float, float]] = {}
    for style_tag in _style_tags(soup):
        text = _css(style_tag, True)
        # Improved pattern capturing scaleX and scaleY with sign and spacing tolerance
        for m in re.finditer(r'\.(m\w+)\s*\{[^}]*transform\s*:\s*matrix\s*\(\s*(-?[\d\.]+)\s*,\s*-?[\d\.]+\s*,\s*-?[\d\.]+\s*,\s*(-?[\d\.]+)\s*,', text):
            cls: str = m.group(1)
            sx: float = float(m.group(2))
            sy: float = float(m.group(3))
            matrix_map[cls] = (sx, sy)
    return matrix_map


def parse_rotated_matrix_classes(soup: Any) -> Dict[str, Tuple[float, float, float, float, float, float]]:
    """
    Matrix classes that rotate the text (b or c not zero), e.g. the columns of
    a table printed sideways: .m1{transform:matrix(0,-0.325,0.325,0,0,0)}.
    Returns cls -> (sx, sy, ux, uy, vx, vy): the scale along the text direction
    and along the line-advance direction, and these two unit vectors (screen
    coordinates, y down). Lines of such classes are translated in their own
    frame and their transform keeps its rotation.
    """
    rotated: Dict[str, Tuple[float, float, float, float, float, float]] = {}
    num = r"(-?[\d.]+(?:e-?\d+)?)"
    pattern = (r"\.(m\w+)\s*\{[^}]*transform\s*:\s*matrix\s*\(\s*" + num + r"\s*,\s*" + num
               + r"\s*,\s*" + num + r"\s*,\s*" + num + r"\s*,")
    for style_tag in _style_tags(soup):
        for m in re.finditer(pattern, _css(style_tag, True)):
            ma, mb, mc, md = (float(m.group(i)) for i in range(2, 6))
            if abs(mb) <= 1e-6 and abs(mc) <= 1e-6:
                continue
            sx, sy = math.hypot(ma, mb), math.hypot(mc, md)
            if sx > 0 and sy > 0:
                rotated[m.group(1)] = (sx, sy, ma / sx, mb / sx, mc / sy, md / sy)
    return rotated


def to_line_frame(box: Tuple[float, float, float, float], rot: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    """
    Page box (left, right, top, bottom) of a rotated line expressed in the
    line's own frame (x along the text, y along the line advance), so the
    paragraph grouping reads sideways text like horizontal text.
    """
    left, right, top, bottom = box
    ux, uy, vx, vy = rot
    corners = [(left, top), (right, top), (left, bottom), (right, bottom)]
    xs = [cx * ux + cy * uy for cx, cy in corners]
    ys = [cx * vx + cy * vy for cx, cy in corners]
    return (min(xs), max(xs), min(ys), max(ys))


def parse_spacer_widths(soup: Any) -> Dict[str, float]:
    """
    Parse horizontal spacer widths from CSS style tags inside the HTML document.

    This function dynamically scans all <style> tags to extract horizontal offset
    properties (such as margin-left, margin-right, left, right, and width)
    generated by pdf2htmlEX. It converts different CSS units (pt, em, rem) 
    into standard virtual pixels (px) to prevent layout breakages.

    Args:
        soup: The parsed HTML page (lxml tree, or BeautifulSoup).

    Returns:
        Dict[str, float]: A mapping of spacer class names to their width in pixels.
    """
    spacer_map: Dict[str, float] = {}
    
    # Generic regex pattern matching horizontal spacing properties and their units
    pattern = re.compile(
        r'\._([a-fA-F0-9\w]+)\s*\{[^}]*?\b(margin-left|margin-right|left|right|width)\s*:\s*(-?[\d\.]+)\s*(px|pt|em|rem|%)'
    )

    for style_tag in _style_tags(soup):
        text = _css(style_tag)
        for match in pattern.finditer(text):
            class_name = match.group(1)
            raw_value = float(match.group(3))
            unit = match.group(4)
            
            # Normalize units to standard virtual pixels (px)
            if unit == "pt":
                pixel_value = raw_value * 1.333333
            elif unit in ("em", "rem"):
                pixel_value = raw_value * 16.0
            else:
                pixel_value = raw_value
                
            spacer_map[class_name] = pixel_value
            
    return spacer_map


def parse_color_classes(soup: Any) -> Dict[str, str]:
    """
    Parse font color classes from CSS style tags inside the HTML document.

    This utility extracts color declarations mapped to class names starting 
    with '.fc' (e.g. .fc0 { color: #1a1a1a; }) and normalizes hex/rgb values 
    into standard hex codes (without the '#' symbol) for XML tagging.
    Features robust error handling to prevent pipeline failures.

    Args:
        soup: The parsed HTML page (lxml tree, or BeautifulSoup).

    Returns:
        Dict[str, str]: A mapping of CSS classes (like 'fc0') to their Hex codes.
    """
    color_map: Dict[str, str] = {}
    try:
        pattern = re.compile(
            r'\.(fc\w+)\s*\{[^}]*?color\s*:\s*([^;}]+)'
        )

        for style_tag in _style_tags(soup):
            text = _css(style_tag)
            for match in pattern.finditer(text):
                class_name = match.group(1)
                color_value = match.group(2).strip()
                
                hex_color = ""
                if color_value.startswith("#"):
                    hex_color = color_value.replace("#", "").strip()
                    if len(hex_color) == 3:
                        hex_color = "".join([c * 2 for c in hex_color])
                elif "rgb" in color_value:
                    rgb_nums = re.findall(r'\d+', color_value)
                    if len(rgb_nums) >= 3:
                        r, g, b = int(rgb_nums[0]), int(rgb_nums[1]), int(rgb_nums[2])
                        hex_color = f"{r:02x}{g:02x}{b:02x}"
                        
                if hex_color:
                    color_map[class_name] = hex_color
    except Exception:
        # Fail silently to guarantee core pipeline extraction never crashes
        pass
        
    return color_map


def parse_hidden_color_classes(soup: Any) -> Set[str]:
    """Font color classes drawn invisible (`.fc0{color:transparent;}`).

    pdf2htmlEX gives them to text painted with render mode 3: the hidden text
    layer that OCR tools (and RockTranslate's own OCR) put over a scanned page.
    The words the reader sees are pixels of the page image under that layer.
    """
    hidden: Set[str] = set()
    pattern = re.compile(r'\.(fc\w+)\s*\{[^}]*?color\s*:\s*transparent')
    for style_tag in _style_tags(soup):
        hidden.update(m.group(1) for m in pattern.finditer(_css(style_tag)))
    return hidden


def parse_position_classes(soup: Any) -> Tuple[Dict[str, float], Dict[str, float]]:
    """
    Parses unscaled CSS coordinates from style tags to understand visual layout.
    Extracts x classes (.x1 { left: 85px; }) and y classes (.y1 { bottom: 234px; })
    """
    x_map: Dict[str, float] = {}
    y_map: Dict[str, float] = {}
    for style_tag in _style_tags(soup):
        text = _css(style_tag)
        for m in re.finditer(r'\.(x\w+)\s*\{\s*(?:left|margin-left)\s*:\s*([\d\.-]+)\s*px', text):
            x_map[m.group(1)] = float(m.group(2))
        for m in re.finditer(r'\.(y\w+)\s*\{\s*(?:bottom|top|margin-bottom|margin-top)\s*:\s*([\d\.-]+)\s*px', text):
            y_map[m.group(1)] = float(m.group(2))
    return x_map, y_map


# Glyphs that broken symbol fonts (no ToUnicode map) expose instead of math signs.
SYMBOL_GLYPH_FIXES = str.maketrans({"ð": "(", "Þ": ")", "¼": "=", "þ": "+"})

# "7→" not preceded by a digit ("17→18" stays): the \\mapsto arrow of LaTeX math fonts
_MAPSTO_RE = re.compile(r"(?<![0-9])7\s?→")

# Bump whenever instrument_html output changes: cached workspaces built by an
# older pipeline are then re-instrumented from the cached raw HTML.
PIPELINE_VERSION = 52


def parse_font_sizes(soup: Any) -> Dict[str, float]:
    """Screen font sizes of pdf2htmlEX fsN classes, in px (first definition wins)."""
    sizes: Dict[str, float] = {}
    for style_tag in _style_tags(soup):
        for m in re.finditer(r"\.(fs[0-9a-f]+)\{font-size:([\d.]+)px;\}", _css(style_tag)):
            sizes.setdefault(m.group(1), float(m.group(2)))
    return sizes


def _woff_font_style(data: bytes) -> Tuple[int, bool, str]:
    """(weight, italic, family name) of a WOFF font, read from its OS/2 and
    name tables (stdlib only). (400, False, "") when it cannot be read."""
    import struct
    import zlib
    try:
        if data[:4] != b"wOFF":
            return 400, False, ""
        tables: Dict[bytes, bytes] = {}
        for i in range(struct.unpack(">H", data[12:14])[0]):
            tag, off, comp, orig, _ = struct.unpack(">4sLLLL", data[44 + 20 * i:64 + 20 * i])
            if tag in (b"OS/2", b"name", b"head"):
                raw = data[off:off + comp]
                tables[tag] = zlib.decompress(raw) if comp < orig else raw
        weight = 400
        if len(tables.get(b"OS/2", b"")) >= 6:
            weight = struct.unpack(">H", tables[b"OS/2"][4:6])[0]
        italic = False
        if len(tables.get(b"head", b"")) >= 46:
            italic = bool(struct.unpack(">H", tables[b"head"][44:46])[0] & 2)
        names: List[str] = []
        name = tables.get(b"name", b"")
        if len(name) >= 6:
            count, start = struct.unpack(">HH", name[2:6])
            for i in range(count):
                pid, _, _, nid, length, off = struct.unpack(">6H", name[6 + 12 * i:18 + 12 * i])
                if nid in (1, 2, 4, 6):
                    raw = name[start + off:start + off + length]
                    names.append(raw.decode("utf-16-be", "ignore") if pid in (0, 3) else raw.decode("latin-1"))
        full = " ".join(names)
        if re.search(r"italic|oblique", full, re.I):
            italic = True
        if weight < 600 and re.search(r"bold|black|heavy", full, re.I):
            weight = 700
        return weight, italic, full
    except Exception:
        return 400, False, ""


def apply_embedded_font_styles(soup: Any) -> None:
    """Declare the real weight, style and kind of every embedded font.

    pdf2htmlEX writes each embedded subset font as its own family with
    font-weight:normal and no fallback. The subset holds only the glyphs of the
    original text, so a translation borrows missing letters (Korngrößen,
    Résultats) from the browser's default font: thin serif letters in the
    middle of a bold or sans-serif heading. With the real weight declared on
    the @font-face and on its class, and a generic family of the same kind
    after it, those letters come out bold or sans-serif like their word,
    without a faux bold on the embedded font (its face matches the weight)."""
    import base64
    face_re = re.compile(r"@font-face\{font-family:(ff[0-9a-f]+);src:url\('data:application/font-woff;base64,([A-Za-z0-9+/=]+)'\)([^{}]*)\}")
    styles: Dict[str, Tuple[int, bool, str]] = {}
    for style_tag in _style_tags(soup):
        for m in face_re.finditer(_css(style_tag)):
            try:
                styles[m.group(1)] = _woff_font_style(base64.b64decode(m.group(2)))
            except Exception:
                continue
    if not styles:
        return

    def kind(full: str) -> str:
        if re.search(r"mono|courier|consol|menlo|typewriter", full, re.I):
            return "monospace"
        if re.search(r"sans|arial|helvet|calibri|verdana|tahoma|segoe|gothic|roboto|lato|open|frutiger|myriad|univers|futura|gill", full, re.I):
            return "sans-serif"
        return "serif"

    def face(m: "re.Match[str]") -> str:
        weight, italic, _ = styles.get(m.group(1), (400, False, ""))
        extra = ("font-weight:%d;" % (700 if weight >= 600 else 400)) + ("font-style:italic;" if italic else "")
        return m.group(0)[:-1] + ";" + extra + "}" if weight >= 600 or italic else m.group(0)

    def cls(m: "re.Match[str]") -> str:
        weight, italic, full = styles.get(m.group(1), (400, False, ""))
        body = m.group(2)
        body = body.replace("font-family:%s;" % m.group(1), "font-family:%s,%s;" % (m.group(1), kind(full)), 1)
        if weight >= 600:
            body = body.replace("font-weight:normal;", "font-weight:bold;")
        if italic:
            body = body.replace("font-style:normal;", "font-style:italic;")
        return ".%s{%s}" % (m.group(1), body)

    class_re = re.compile(r"\.(ff[0-9a-f]+)\{(font-family:ff[0-9a-f]+;[^{}]*)\}")
    for style_tag in _style_tags(soup):
        text = _css(style_tag, True)
        if not text or "ff" not in text:
            continue
        new_text = class_re.sub(cls, face_re.sub(face, text))
        if new_text != text:
            # A Stylesheet string, as the parser makes: BeautifulSoup's
            # get_text() skips a plain string inside <style>, and every CSS
            # class read after this (spacers, positions, sizes) was lost.
            if _is_lxml(style_tag):
                style_tag.text = new_text
                continue
            try:
                from bs4.element import Stylesheet
                style_tag.string = Stylesheet(new_text)
            except ImportError:
                style_tag.string = new_text


def detect_symbol_font_classes(soup: Any) -> Set[str]:
    """
    Detects pdf2htmlEX font classes (ffN) that use a broken symbol encoding.

    A font class is considered "symbolic" when it renders at least one of the
    suspicious glyphs (ð Þ ¼ þ) while containing almost no Latin letters: real
    prose fonts (e.g. Icelandic text) are dominated by letters and are left intact.
    """
    suspicious = set("ðÞ¼þ")
    stats: Dict[str, List[int]] = {}  # cls -> [suspicious, letters, total]
    if _is_lxml(soup):
        tagged = []
        for tag in soup.iter():
            if not isinstance(tag.tag, str) or "ff" not in (tag.get("class") or ""):
                continue
            if any(re.match(r"ff\w", c) for c in _cls(tag)):
                own = [tag.text or ""] + [child.tail or "" for child in tag]
                tagged.append((tag, "".join(own)))
    else:
        tagged = [(tag, "".join(str(t) for t in tag.find_all(string=True, recursive=False)))
                  for tag in soup.find_all(class_=re.compile(r"^ff\w+"))]
    for tag, own_text in tagged:
        ff_classes = [c for c in _cls(tag) if c.startswith("ff")]
        if not ff_classes:
            continue
        if not own_text.strip():
            continue
        entry = stats.setdefault(ff_classes[0], [0, 0, 0])
        for ch in own_text:
            if ch.isspace():
                continue
            entry[2] += 1
            if ch in suspicious:
                entry[0] += 1
            elif ch.isalpha():
                entry[1] += 1
    return {
        cls for cls, (sus, letters, total) in stats.items()
        if sus > 0 and total > 0 and letters / total < 0.3
    }


_HYPHEN_SPLIT_END = re.compile(r"[^\W\d_]{2}-$")
_LOWER_START = re.compile(r"[a-zà-ÿ]")
_LIST_START_RE = re.compile(r"^\s*(?:[•●▪◦·∙‣\-–—]|\(?\d{1,2}[.)]|\(?[a-zA-Z][.)])\s")
# "[12] ..." starts a new entry only inside a reference list (a citation at
# the start of a prose line, e.g. "[36] to show ...", must not break the paragraph)
_REF_START_RE = re.compile(r"^\s*\[\d+\]\s")
# A table cell's next line: goes on with a lowercase word or a number, and
# both lines are plain words (no address, link or formula sign).
_CELL_GOES_ON_RE = re.compile(r"[a-zà-ÿ0-9(]")
_CELL_TEXT_RE = re.compile(r"[\w ,.;'’()\-–%]+")


def set_sideways_room(lines: List[Dict[str, Any]]) -> None:
    """
    Free room after each sideways line, along its own text direction, up to
    the next text of its visual line (or the right edge of the sideways
    block), stored as data-frame-room in page px. The page script cannot
    measure it on rotated boxes, and without it every translated sideways
    cell had to fit in the width of its original words.
    """
    boxed = [l for l in lines if l.get("box") and l.get("em") and l.get("div") is not None
             and _text(l["div"]).strip()]
    if not boxed:
        return
    edge = max(l["box"][1] for l in boxed)
    for l in boxed:
        left, right, top, bottom = l["box"][:4]
        h = bottom - top
        limit = edge
        for o in boxed:
            if o is l:
                continue
            o_left, _o_right, o_top, o_bottom = o["box"][:4]
            if min(bottom, o_bottom) - max(top, o_top) <= 0.3 * min(h, o_bottom - o_top):
                continue
            if o_left >= right - 1:
                limit = min(limit, o_left - 0.5 * l["em"])
        _set(l["div"], "data-frame-room", f"{max(0.0, limit - right):.2f}")


def pair_split_cells(lines: List[Dict[str, Any]], texts: Dict[str, str]) -> List[Tuple[Tuple[str, Any], Tuple[str, Any]]]:
    """
    Table cells written on two lines when one of the two lines also carries
    other cells of its table row, which paragraph grouping cannot join (a line
    of several cells is never a paragraph line):

    - the cell is the LAST one of a row line, and its next line stands alone
      right below it ("E3 ... A/B/C  Translational" + "landslides");
    - the cell stands alone and its next line is the FIRST cell of a row line
      ("Type of" + "profile  Type of landslide").

    Lines are measured boxes (left, right, top, bottom) in the text's own
    frame; `gap` is the box of the line's last wide gap, where its last cell
    starts. Both halves must be words (no number pair, formula or link), the
    second one going on in lowercase. Returns ((lead gid, span), (next gid, span)).
    """
    rows = []
    for l in lines:
        spans = [(g, sp) for g, sp in l["spans"] if texts.get(g, "").strip()]
        if not spans or not l.get("box") or not l.get("em"):
            continue
        left, right, top, bottom = l["box"][:4]
        rows.append({"spans": spans, "x": left, "right": right, "top": top, "bottom": bottom,
                     "em": l["em"], "fs": l.get("fs"), "gap": l.get("gap"),
                     "first_gap": l.get("first_gap"), "line": l})

    def plain(gid: str) -> str:
        return re.sub(r"</?[a-z_0-9]+>", "", texts.get(gid, "")).strip()

    def wordy(text: str) -> bool:
        return (_CELL_TEXT_RE.fullmatch(text) is not None
                and re.search(r"[^\W\d_]{2}", text) is not None)

    def beside(row: Dict[str, Any]) -> bool:
        """Another cell of the same table row stands next to it."""
        h = row["bottom"] - row["top"]
        for o in rows:
            if o is row:
                continue
            overlap = min(o["bottom"], row["bottom"]) - max(o["top"], row["top"])
            if overlap >= 0.5 * min(h, o["bottom"] - o["top"]) and (
                    o["x"] >= row["right"] + 0.8 * row["em"] or o["right"] <= row["x"] - 0.8 * row["em"]):
                return True
        return False

    def aligned(a: Tuple[float, float], b: Tuple[float, float], em: float) -> bool:
        """Same left edge, same center or same right edge: left-aligned,
        centered or right-aligned cells."""
        return (abs(a[0] - b[0]) <= 0.6 * em or abs(a[1] - b[1]) <= 0.6 * em
                or abs((a[0] + a[1]) - (b[0] + b[1])) <= 1.2 * em)

    pairs = []
    used = set()
    for up in rows:
        em = up["em"]
        for low in rows:
            if low is up or not (low["fs"] == up["fs"] and abs(low["em"] - em) < 0.05 * em):
                continue
            dy = low["bottom"] - up["bottom"]
            if not 0.9 * em <= dy <= 1.9 * em:
                continue
            if len(up["spans"]) >= 2 and len(low["spans"]) == 1 and up.get("gap"):
                # Last cell of a row line + a lone line right below it
                lead, cont = up["spans"][-1], low["spans"][0]
                cell = (up["gap"][1], up["right"])
                if not (aligned(cell, (low["x"], low["right"]), em) and low["right"] <= up["right"] + 1.0 * em
                        and low["right"] - low["x"] <= 22.0 * em):
                    continue
            elif len(up["spans"]) == 1 and len(low["spans"]) >= 2 and low.get("first_gap"):
                # A lone cell line + the first cell of a row line below it
                lead, cont = up["spans"][0], low["spans"][0]
                cell = (low["x"], low["first_gap"][0])
                if not (aligned((up["x"], up["right"]), cell, em) and up["right"] - up["x"] <= 22.0 * em
                        and beside(up)):
                    continue
            else:
                continue
            lead_text, cont_text = plain(lead[0]), plain(cont[0])
            if not (wordy(lead_text) and wordy(cont_text) and _CELL_GOES_ON_RE.match(cont_text)
                    and not re.search(r"[.;:]$", lead_text)):
                continue
            if lead[0] in used or cont[0] in used:
                continue
            used.update((lead[0], cont[0]))
            pairs.append((lead, cont))
            # Centered cell (the halves share their middle, not their left
            # edge): its half standing alone on a line is centered again.
            halves = (cell, (low["x"], low["right"])) if len(low["spans"]) == 1 else ((up["x"], up["right"]), cell)
            left_diff = abs(halves[0][0] - halves[1][0])
            mid_diff = abs((halves[0][0] + halves[0][1]) - (halves[1][0] + halves[1][1])) / 2
            if left_diff > 0.2 * em and mid_diff < left_diff:
                for row, member in ((up, lead), (low, cont)):
                    if len(row["spans"]) == 1:
                        _set(member[1], "data-cell-center", "1")
    return pairs


_OPEN_BRACKET_END_RE = re.compile(r"[(\[]\s*$")


def glue_symbol_tails(lines: List[Dict[str, Any]], texts: Dict[str, str]) -> List[Tuple[Tuple[str, Any], List[Tuple[str, Any]], float]]:
    """
    A cell such as "Longitude (" + "°" + " ′ ″)" is cut by pdf2htmlEX at each
    change of font or baseline: the unit symbols come as fragments of their
    own, touching the end of the words. Translated alone, the words change
    length ("Länge (") and leave a hole before symbols that stay in place.

    The symbol-only fragments that touch the end of a line's LAST segment
    (gap under 0.35 em, same visual line) are glued to it, when the words end
    with an opening bracket or the symbols end with a closing one. Returns
    ((lead gid, span), [(gid, span) glued], room in px): room is the width
    the glued fragments covered, which the translated words may now use.
    """
    def plain(gid: str, span: Any) -> str:
        text = texts.get(gid)
        if text is None:
            text = _text(span)
        return re.sub(r"</?[a-z_0-9]+>", "", text)

    rows = []
    for l in lines:
        spans = [(g, sp) for g, sp in l["spans"] if plain(g, sp).strip()]
        if not spans or not l.get("box") or not l.get("em"):
            continue
        left, right, top, bottom = l["box"][:4]
        rows.append({"spans": spans, "x": left, "right": right, "top": top, "bottom": bottom,
                     "em": l["em"], "first_gap": l.get("first_gap")})

    def touching(a: Dict[str, Any], end: float, em: float) -> Optional[Dict[str, Any]]:
        for b in rows:
            if b is a:
                continue
            overlap = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
            if overlap < 0.5 * min(a["bottom"] - a["top"], b["bottom"] - b["top"]):
                continue
            if -0.3 * em <= b["x"] - end <= 0.35 * em:
                return b
        return None

    glued_out = []
    used = set()
    for a in rows:
        lead = a["spans"][-1]
        lead_text = plain(*lead)
        if lead[0] not in texts or lead[0] in used or not re.search(r"[^\W\d_]{2}", lead_text):
            continue
        em, end, row = a["em"], a["right"], a
        tail, tail_text, glue_end = [], "", None
        while True:
            b = touching(row, end, em)
            if b is None:
                break
            first = b["spans"][0]
            first_text = plain(*first)
            if re.search(r"\w", first_text) or first[0] in used:
                break
            if len(b["spans"]) > 1:
                if not b.get("first_gap"):
                    break
                tail.append(first)
                tail_text += first_text
                glue_end = b["first_gap"][0]
                break
            tail.append(first)
            tail_text += first_text
            glue_end = end = b["right"]
            row = b
        if not tail or glue_end is None:
            continue
        if not (_OPEN_BRACKET_END_RE.search(lead_text) or re.search(r"[)\]]\s*$", tail_text)):
            continue
        used.add(lead[0])
        used.update(g for g, _ in tail)
        glued_out.append((lead, tail, max(0.0, glue_end - a["right"])))
    return glued_out


def group_lines_into_paragraphs(lines: List[Dict[str, Any]], texts: Dict[str, str]) -> List[List[Dict[str, Any]]]:
    """Paragraph grouping: from MEASURED geometry when available, else estimates."""
    if lines and all(l.get("box") for l in lines):
        return _group_measured(lines, texts)
    return _group_estimated(lines, texts)


def _group_measured(lines: List[Dict[str, Any]], texts: Dict[str, str]) -> List[List[Dict[str, Any]]]:
    """
    Paragraph grouping from the exact rendered boxes of the lines. Only
    geometric facts are used, expressed in em of the text itself:

    - same visual line: boxes overlap vertically and the horizontal gap from
      the end of the text already on that line is at most 1 em (a table cell
      or another column is further away, so it is never absorbed);
    - next line of the same paragraph: same font size and vertical scale,
      regular baseline step, same left edge (first line may be indented);
    - a paragraph ends when a line stops clearly before the block's right
      edge, or at a list marker; a short first line is a heading.
    """
    for l in lines:
        left, right, top, bottom = l["box"]
        l.update({"x": left, "right": right, "end": right, "top": top, "bottom": bottom, "y": -bottom})

    def eligible(line: Dict[str, Any]) -> bool:
        return (len(line["spans"]) == 1 and line["em"] > 0
                and bool(texts.get(line["spans"][0][0], "").strip()))

    def has_text(line: Dict[str, Any]) -> bool:
        return line["em"] > 0 and any(texts.get(g, "").strip() for g, _ in line["spans"])

    closed: List[Dict[str, Any]] = []
    active: List[Dict[str, Any]] = []

    def same_column(block: Dict[str, Any], line: Dict[str, Any]) -> bool:
        ref = block["lines"][-1]
        horizontal_overlap = min(ref["end"], line["right"]) - max(ref["x"], line["x"])
        return horizontal_overlap > 0

    def close(block: Dict[str, Any]) -> None:
        active.remove(block)
        closed.append(block)

    def continues(block: Dict[str, Any], line: Dict[str, Any]) -> bool:
        prev = block["lines"][-1]
        em = line["em"]
        dy = line["bottom"] - prev["bottom"]
        if not (line["fs"] == prev["fs"] and _same_scale(line, prev) and abs(line["em"] - prev["em"]) < 0.05 * em):
            return False
        if not (0.9 * em <= dy <= 1.9 * em and (block["step"] is None or abs(dy - block["step"]) <= 0.2 * em)):
            return False
        # Whole visual rows (host + pieces), tags removed: a colored bullet "•"
        # is often its own fragment, followed by the item text as a piece.
        first_text = re.sub(r"</?[a-z_0-9]+>", "", row_text(block["lines"][0])).strip()
        # List item ("1. Lift ...", "• ...") wrapped with a hanging indent: its
        # next lines start to the RIGHT of the marker, up to ~3 em.
        hanging = (len(block["lines"]) == 1 and _LIST_START_RE.match(first_text) is not None
                   and 0.3 * em <= line["x"] - prev["x"] <= 3.0 * em)
        if block["left"] is None:
            if not (-0.6 * em <= prev["x"] - line["x"] <= 4.0 * em) and not hanging:
                return False
        elif abs(line["x"] - block["left"]) > 0.6 * em:
            return False
        text = re.sub(r"</?[a-z_0-9]+>", "", row_text(line)).strip()
        if _LIST_START_RE.match(text) or (_REF_START_RE.match(text) and _REF_START_RE.match(first_text)):
            return False
        # A word split by a hyphen at the end of the previous line ("geomorpho-"
        # + "logical") always continues the paragraph: narrow ragged-right blocks
        # such as side captions have no other reliable sign of flowing text.
        prev_text = re.sub(r"</?[a-z_0-9]+>", "", row_text(prev)).strip()
        if _HYPHEN_SPLIT_END.search(prev_text) and _LOWER_START.match(text):
            block["flow"] = True
            return True
        # Table cell written on several lines ("Used to represent compromises"
        # + "between the preference values ..."): both lines are narrow, sit
        # beside other cells of their table row, and the next one goes on with
        # a lowercase word or a number. Cells are ragged and short, so the
        # heading and paragraph-end rules below would cut them into one
        # segment per line, each fitted to its own size.
        # The cell's last lines may stand alone below its neighbours, so only
        # its first line needs a neighbour cell; every line must be narrow.
        # A wide cell (a description column) qualifies too when its first line
        # has cells on BOTH sides, which a two-column page never has.
        if (((in_table_cell(block["lines"][0]) and narrow(line))
                or (wide_cell(block["lines"][0]) and line["right"] - line["x"] <= 45.0 * line["em"]))
                and one_cell(line) and one_cell(prev)
                and _CELL_GOES_ON_RE.match(text) and _CELL_TEXT_RE.fullmatch(prev_text)
                and _CELL_TEXT_RE.fullmatch(text)):
            block["cell"] = True
            return True
        if len(block["lines"]) == 1 and not hanging:
            prev_text = texts.get(prev["spans"][0][0], "").strip()
            if re.fullmatch(r"<color_[0-9a-fA-F]{6}>.*</color_[0-9a-fA-F]{6}>", prev_text) and not re.match(r"<color_", text.strip()):
                return False
            # A first line ending clearly before the next one is a heading
            # (the next line's OWN fragment end, as before rows existed: its
            # pieces would make a wrapped title look like a heading + text)
            if abs(prev["x"] - line["x"]) <= 0.3 * em and prev["end"] < line["right"] - 3.0 * em:
                return False
        elif len(block["lines"]) > 1:
            # The previous line stopped before the block's right edge: paragraph end
            block_right = max(l["end"] for l in block["lines"][:-1])
            # Ragged-right flowing text (a block with hyphen splits): only a
            # sentence end closes the paragraph, line lengths do not.
            ragged_flow = block.get("flow") and not re.search(r"[.!?][\"'”’)\]]*$", prev_text)
            if prev["end"] < block_right - 2.0 * em and not ragged_flow:
                return False
        return True

    # ── Pass 1: visual rows ──
    # pdf2htmlEX cuts a line at every change of baseline or font: "of CO" + "2"
    # + "geological storage ...", or "1. Lift ... space v" + "l" + "0" + "(x) =".
    # Each fragment on the same baseline right after a row start (gap <= 1 em)
    # becomes a piece of that row, whatever its content. A formula fragment can
    # therefore start a row: its text pieces are no longer orphaned segments.
    rows: List[Dict[str, Any]] = []
    for line in lines:
        if not has_text(line):
            continue
        host = None
        for cand in reversed(rows[-6:]):
            overlap = min(cand["bottom"], line["bottom"]) - max(cand["top"], line["top"])
            gap = line["x"] - cand["end"]
            # The gap is measured in the smaller of the two fonts: a tall
            # bracket of a display fraction has a huge em, and it swallowed the
            # next table cell's line as one of its pieces.
            near = min(cand["em"], line["em"])
            if (overlap >= 0.4 * min(cand["bottom"] - cand["top"], line["bottom"] - line["top"])
                    and -1.0 * near <= gap <= 1.0 * near
                    and line["em"] <= cand["em"] * 1.05):
                host = cand
                break
            # Small index/exponent emitted out of order (the "0" of v_l0 comes
            # after "(x) ="): inside the row's horizontal extent and within its
            # sub/superscript band, it belongs to the row too.
            if (line["em"] < 0.85 * cand["em"]
                    and cand["x"] <= line["x"] <= cand["end"] + 1.0 * cand["em"]
                    and cand["top"] - 0.6 * cand["em"] <= line["top"]
                    and line["bottom"] <= cand["bottom"] + 0.6 * cand["em"]):
                host = cand
                break
        if host is not None:
            smaller = line["em"] < 0.85 * host["em"]
            line["sup"] = smaller and line["bottom"] <= host["bottom"] - 0.1 * host["em"]
            line["sub"] = smaller and not line["sup"] and line["top"] >= host["top"] + 0.25 * host["em"]
            host.setdefault("pieces", []).append(line)
            host["end"] = max(host["end"], line["right"])
            continue
        rows.append(line)

    def row_text(row: Dict[str, Any]) -> str:
        parts = ["".join(texts.get(g, "") for g, _ in row["spans"])]
        for piece in row.get("pieces", []):
            parts.append("".join(texts.get(g, "") for g, _ in piece["spans"]))
        return " ".join(parts)

    def narrow(row: Dict[str, Any]) -> bool:
        return row["end"] - row["x"] <= 22.0 * row["em"]

    def in_table_cell(row: Dict[str, Any]) -> bool:
        """A narrow row with another cell of the same table row beside it."""
        if "cell_row" in row:
            return row["cell_row"]
        em = row["em"]
        height = row["bottom"] - row["top"]
        found = False
        if narrow(row):
            for other in rows:
                if other is row:
                    continue
                overlap = min(other["bottom"], row["bottom"]) - max(other["top"], row["top"])
                if overlap < 0.5 * min(height, other["bottom"] - other["top"]):
                    continue
                if other["x"] >= row["end"] + 0.8 * em or other["end"] <= row["x"] - 0.8 * em:
                    found = True
                    break
        row["cell_row"] = found
        return found

    def one_cell(row: Dict[str, Any]) -> bool:
        """No piece of the row stands apart: a header row such as
        "sand (%)  sand (%)  sands (%)" (cells 0.6 em apart) is several cells."""
        end = row["right"]
        for piece in sorted(row.get("pieces") or [], key=lambda pc: pc["x"]):
            if not (piece.get("sup") or piece.get("sub")) and piece["x"] - end > 0.4 * row["em"]:
                return False
            end = max(end, piece["right"])
        return True

    def wide_cell(row: Dict[str, Any]) -> bool:
        """A row up to 45 em wide with other cells of its table row on both sides."""
        if "wide_cell" in row:
            return row["wide_cell"]
        em = row["em"]
        height = row["bottom"] - row["top"]
        left = right = False
        if row["end"] - row["x"] <= 45.0 * em:
            for other in rows:
                if other is row:
                    continue
                overlap = min(other["bottom"], row["bottom"]) - max(other["top"], row["top"])
                if overlap < 0.5 * min(height, other["bottom"] - other["top"]):
                    continue
                if other["x"] >= row["end"] + 0.8 * em:
                    right = True
                elif other["end"] <= row["x"] - 0.8 * em:
                    left = True
        row["wide_cell"] = left and right
        return row["wide_cell"]

    # A row opened by a lone symbol (a bullet "•", often in its own font, size
    # and color): the symbol keeps its original rendering and the text after it
    # carries the row. Used as the row's slot, the bullet's line would lend its
    # font, size and color to the whole translated first line.
    for k, row in enumerate(rows):
        host_text = re.sub(r"</?[a-z_0-9]+>", "", "".join(texts.get(g, "") for g, _ in row["spans"])).strip()
        pieces = sorted(row.get("pieces") or [], key=lambda pc: pc.get("x") or 0.0)
        # An opening bracket or quote is no bullet: "[" + "16" + "], ByteNet [18]"
        # opens a wrapped line of text, and taking it for a bullet split the
        # paragraph, leaving its first line alone and squeezed.
        if (not pieces or len(host_text) > 2 or re.search(r"[^\W\d_]", host_text)
                or re.match(r"[\[({<“\"'‘«]", host_text)):
            continue
        body = next((pc for pc in pieces if re.search(r"[^\W\d_]{2,}", "".join(texts.get(g, "") for g, _ in pc["spans"]))), None)
        if body is None:
            continue
        others = [pc for pc in pieces if pc is not body]
        body["pieces"] = others
        body["end"] = max([body["right"]] + [pc["right"] for pc in others])
        body.pop("sup", None)
        body.pop("sub", None)
        row["pieces"] = []
        rows[k] = body

    # ── Pass 2: paragraphs ──
    for line in rows:
        # Formula rows (display equations, fraction parts, symbol runs) keep
        # their original rendering: never a paragraph line.
        if not should_translate(row_text(line)):
            continue

        if not eligible(line):
            for block in [b for b in active if same_column(b, line)]:
                close(block)
            continue

        target = next((b for b in reversed(active) if continues(b, line)), None)
        if target is not None:
            prev = target["lines"][-1]
            if target["step"] is None:
                target["step"] = line["bottom"] - prev["bottom"]
            if target["left"] is None:
                target["left"] = line["x"]
            target["lines"].append(line)
        else:
            for block in [b for b in active if same_column(b, line)]:
                close(block)
            active.append({"lines": [line], "step": None, "left": None})

    closed.extend(active)
    # A single line made of several fragments (inline math, subscripts) is
    # kept too: its pieces then form ONE segment instead of several tiny ones.
    blocks = [b for b in closed if len(b["lines"]) >= 2 or b["lines"][0].get("pieces")]
    blocks.sort(key=lambda b: lines.index(b["lines"][0]))
    prose = []
    for b in blocks:
        para = b["lines"]
        lens = sorted(_visual_len(l, texts) for l in para)
        # Short lines are kept for flowing text proven by hyphen splits (narrow
        # captions); table columns of short cells have none and stay lines.
        if lens[len(lens) // 2] >= 30 or (b.get("flow") and len(para) >= 3) or b.get("cell"):
            prose.append(para)
    return prose


def _group_estimated(lines: List[Dict[str, Any]], texts: Dict[str, str]) -> List[List[Dict[str, Any]]]:
    """
    Groups single-segment lines of a page into paragraphs, from geometry only:

    - same font size and vertical scale (justified lines may each have their
      own horizontal stretch matrix),
    - regular baseline step between 0.9 and 1.9 em, consistent inside a block,
    - common left edge (the first line may be indented, up to 4 em),
    - a new paragraph starts at list markers or after a clearly short line.

    Several paragraphs stay open at once (one per column), so documents whose
    lines pdf2htmlEX emits row by row across columns are handled too. Pieces on
    the same baseline right after a line (footnote markers, text after an
    inline formula) are absorbed into it. Returns prose blocks of 2+ lines.
    """
    # Only starts of long prose lines define columns (table cells are short).
    xs = [l["x"] for l in lines if l.get("x") is not None
          and len(re.sub(r"</?[a-z_0-9]+>", "", "".join(texts.get(g, "") for g, _ in l["spans"]))) >= 30]
    column_edges = sorted({round(x, 1) for x in xs if sum(1 for o in xs if abs(o - x) <= 1.5) >= 4})

    # Table columns: cell starts aligned to the pixel on 3+ lines of the page
    all_xs = [l["x"] for l in lines if l.get("x") is not None and not _ACCENT_ONLY_RE.match(
        re.sub(r"</?[a-z_0-9]+>", "", "".join(texts.get(g, "") for g, _ in l["spans"])))]
    aligned_edges = sorted({round(x, 1) for x in all_xs if sum(1 for o in all_xs if abs(o - x) <= 1.0) >= 3})

    def on_other_column_edge(line: Dict[str, Any], prev: Dict[str, Any]) -> bool:
        tol = 0.5 * max(line["em"], 1.0)
        if any(abs(line["x"] - e) <= tol and abs(prev["x"] - e) > tol for e in column_edges):
            return True
        return any(abs(line["x"] - e) <= 1.0 and abs(prev["x"] - e) > 1.0 for e in aligned_edges)

    def eligible(line: Dict[str, Any]) -> bool:
        return (len(line["spans"]) == 1 and line["x"] is not None and line["y"] is not None
                and line["em"] > 0 and bool(texts.get(line["spans"][0][0], "").strip()))

    closed: List[Dict[str, Any]] = []
    active: List[Dict[str, Any]] = []      # {"lines", "step", "left"}
    last_slot: Optional[Dict[str, Any]] = None

    def close(block: Dict[str, Any]) -> None:
        active.remove(block)
        closed.append(block)

    def same_column(block: Dict[str, Any], line: Dict[str, Any]) -> bool:
        ref = block["left"] if block["left"] is not None else block["lines"][0]["x"]
        return -4.0 * line["em"] <= line["x"] - ref <= 4.0 * line["em"]

    def continues(block: Dict[str, Any], line: Dict[str, Any]) -> bool:
        prev = block["lines"][-1]
        em = line["em"]
        dy = prev["y"] - line["y"]
        if not (line["fs"] == prev["fs"] and _same_scale(line, prev) and abs(line["em"] - prev["em"]) < 0.05 * em):
            return False
        if not (0.9 * em <= dy <= 1.9 * em and (block["step"] is None or abs(dy - block["step"]) <= 0.2 * em)):
            return False
        if block["left"] is None:
            if not (-0.6 * em <= prev["x"] - line["x"] <= 4.0 * em):
                return False
        elif abs(line["x"] - block["left"]) > 0.6 * em:
            return False
        text = texts.get(line["spans"][0][0], "")
        first_text = texts.get(block["lines"][0]["spans"][0][0], "")
        # Headings glued to the paragraph below: a fully colored line, or a
        # short, non-indented first line (a real first line is full width).
        if len(block["lines"]) == 1:
            prev_text = texts.get(prev["spans"][0][0], "").strip()
            if re.fullmatch(r"<color_[0-9a-fA-F]{6}>.*</color_[0-9a-fA-F]{6}>", prev_text) and not re.match(r"<color_", text.strip()):
                return False
            if (abs(prev["x"] - line["x"]) <= 0.3 * em
                    and _visual_len(prev, texts) < 0.7 * _visual_len(line, texts)
                    and not re.search(r"[,;:]$", re.sub(r"</?[a-z_0-9]+>", "", prev_text))):
                return False
        if _LIST_START_RE.match(text) or (_REF_START_RE.match(text) and _REF_START_RE.match(first_text)):
            return False
        lengths = [_visual_len(l, texts) for l in block["lines"]]
        if len(lengths) >= 2:
            earlier = sorted(lengths[:-1])
            if lengths[-1] < 0.6 * earlier[len(earlier) // 2]:
                return False
        return True

    for line in lines:
        has_text = line.get("x") is not None and line.get("y") is not None and line.get("em", 0) > 0 and any(
            texts.get(g, "").strip() for g, _ in line["spans"])
        if not eligible(line) and not has_text:
            if line.get("x") is not None:
                for block in [b for b in active if same_column(b, line)]:
                    close(block)
            continue

        # A stacked accent drawn as its own glyph box (slightly above the
        # baseline) belongs to the current visual line: it must not end the
        # paragraph and split the word it sits on.
        accent_text = re.sub(r"</?[a-z_0-9]+>", "", "".join(texts.get(g, "") for g, _ in line["spans"]))
        if (last_slot is not None and _ACCENT_ONLY_RE.match(accent_text)
                and line.get("y") is not None and abs(last_slot["y"] - line["y"]) <= 1.2 * last_slot["em"]):
            last_slot.setdefault("pieces", []).append(line)
            continue

        # Same visual line as a recent slot (footnote marker, inline math, text
        # emitted after it): absorbed into that slot instead of breaking the block.
        candidates = ([last_slot] if last_slot is not None else []) + [
            l for blk in active for l in blk["lines"][-3:] if l is not last_slot]
        host = None
        for prev in candidates:
            est_end = prev["x"] + 0.6 * prev["em"] * _visual_len(prev, texts)
            if (abs(prev["y"] - line["y"]) <= 0.6 * prev["em"] and line["x"] > prev["x"]
                    and line["x"] <= est_end + 1.5 * prev["em"]
                    # a word fragment (e.g. "P" + stacked accent) continued by
                    # the rest of the word: its continuation, even if that x
                    # happens to match another column edge
                    and ((_visual_len(prev, texts) <= 4 and line["x"] <= est_end + 0.5 * prev["em"])
                         or not on_other_column_edge(line, prev))
                    # a column starts between the host and this piece: the piece
                    # is in the next column (e.g. its indented first line)
                    and not any(prev["x"] + 2.0 * prev["em"] < e <= line["x"] + 0.5 * prev["em"]
                                for e in column_edges)
                    and line["em"] <= prev["em"] * 1.05):
                host = prev
                break
        if host is not None:
            smaller = line["em"] < 0.85 * host["em"]
            line["sup"] = smaller and line["y"] >= host["y"] - 0.05 * host["em"]
            line["sub"] = smaller and not line["sup"]
            host.setdefault("pieces", []).append(line)
            continue

        if not eligible(line):
            for block in [b for b in active if same_column(b, line)]:
                close(block)
            last_slot = None
            continue

        target = next((b for b in reversed(active) if continues(b, line)), None)
        if target is not None:
            prev = target["lines"][-1]
            if target["step"] is None:
                target["step"] = prev["y"] - line["y"]
            if target["left"] is None:
                target["left"] = line["x"]
            target["lines"].append(line)
        else:
            for block in [b for b in active if same_column(b, line)]:
                close(block)
            active.append({"lines": [line], "step": None, "left": None})
        last_slot = line

    closed.extend(active)
    paragraphs = [b["lines"] for b in closed if len(b["lines"]) >= 2]
    paragraphs.sort(key=lambda para: lines.index(para[0]))

    # Blocks of short lines (author lists, addresses, labels) are not prose:
    # reflowing them would merge items that must stay on separate lines.
    prose = []
    for para in paragraphs:
        lens = sorted(_visual_len(l, texts) for l in para)
        if lens[len(lens) // 2] >= 30:
            prose.append(para)
    return prose


def _same_scale(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return abs(a.get("sy", 1.0) - b.get("sy", 1.0)) <= 0.02 * max(a.get("sy", 1.0), b.get("sy", 1.0))


def _visual_len(line: Dict[str, Any], texts: Dict[str, str]) -> int:
    """Characters on the visual line (slot + absorbed pieces), tags excluded."""
    raw = texts.get(line["spans"][0][0], "") + "".join(
        texts.get(g, "") for p in line.get("pieces", []) for g, _ in p["spans"])
    return len(re.sub(r"</?[a-z_0-9]+>", "", raw))


def merge_color_runs(text: str) -> str:
    """
    "<color_X>Saaty,</color_X> <color_X>1977;</color_X>" -> "<color_X>Saaty, 1977;</color_X>".
    Word-by-word color tags (link annotations) drown the model in markup: it
    then tends to stop translating halfway and copy the rest verbatim.
    """
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"</color_([0-9a-fA-F]{6})>(\s*)<color_\1>", r"\2", text)
    return text


# Spacing accents that some PDFs (TeX) draw as separate glyphs over a letter
_SPACING_ACCENTS = {"´": "\u0301", "`": "\u0300", "ˆ": "\u0302", "^": "\u0302", "˜": "\u0303",
                    "¨": "\u0308", "¸": "\u0327", "ˇ": "\u030c", "˘": "\u0306", "˙": "\u0307",
                    "˚": "\u030a", "˝": "\u030b", "¯": "\u0304"}
_ACCENT_CHARS = "".join(_SPACING_ACCENTS)
_ACCENT_ONLY_RE = re.compile(r"^\s*[" + re.escape(_ACCENT_CHARS) + r"]+\s*$")
_ACCENT_LETTER_RE = re.compile(r"\s?([" + re.escape(_ACCENT_CHARS) + r"])\s*([A-Za-z])")


def compose_stacked_accents(text: str) -> str:
    """"P ´ erez-Pe ˜ na" -> "Pérez-Peña": a stacked accent glyph is merged into
    the letter it sits on, so the translator sees the real word."""
    def repl(m: "re.Match") -> str:
        return unicodedata.normalize("NFC", m.group(2) + _SPACING_ACCENTS[m.group(1)])
    return _ACCENT_LETTER_RE.sub(repl, text)


# A line-end hyphen is usually typesetting ("trans-" + "lation" -> "translation"),
# but it can also be the hyphen of a real compound that happened to fall at the
# end of the line ("position-" + "wise", "self-" + "attention"). Dropping it there
# produced words such as "positionwise" or "selfattention". These lists cover the
# compound parts that are frequent in scientific English.
_COMPOUND_SECOND_PARTS = frozenset("""
    wise based like free aware specific dependent independent driven related dimensional
    scale level order term time valued oriented making trained supervised attention art
    domain grained layer head step stage shot fold class world rank sized size dense
    sparse wide end point type defined invariant consistent efficient intensive bound
    """.split())
_COMPOUND_FIRST_PARTS = frozenset("""
    self non multi cross well semi quasi fully state end real large small long short high
    low two three four one first second third zero sub pseudo anti inter intra post pre
    data deep ground closed open fine coarse time space spatio state
    """.split())


_SPLIT_COMPOUND_RE = re.compile(
    r"([A-Za-zÀ-ÿ])- (?!(?:and|or|nor|to|as|et|ou|und|oder)\b)([A-Za-zÀ-ÿ0-9])")


def join_paragraph_lines(lines: List[str]) -> str:
    """Joins line texts, repairing end-of-line hyphenation ("trans-" + "lation")."""
    out = ""
    for raw in lines:
        text = raw.strip()
        if not out:
            out = text
        elif (end := re.search(r"([A-Za-zÀ-ÿ]+)-((?:</[a-z_0-9]+>)*)$", out)) \
                and re.sub(r"^(?:<[a-z_0-9]+>)+", "", text)[:1].islower():
            # Line-end hyphen: a split word ("trans-" + "lation") is joined, but a
            # real compound keeps its hyphen ("English-" + "to-German",
            # "state-" + "of-the-art"): the next part goes on with a hyphen, or
            # the first part is a capitalized word. Color tags around the split
            # ("behav-</color_x>" + "<color_x>ioral") do not hide it.
            last_word = end.group(1)
            core = re.sub(r"^(?:<[a-z_0-9]+>)+", "", text)
            next_word = re.match(r"[^\s<]*", core).group(0)
            next_core = re.sub(r"[^A-Za-zÀ-ÿ]+$", "", next_word).lower()
            if ("-" in next_word or last_word[:1].isupper()
                    or next_core in _COMPOUND_SECOND_PARTS or last_word.lower() in _COMPOUND_FIRST_PARTS):
                out = out + text
            else:
                out = out[:end.start(2) - 1] + end.group(2) + text
        elif re.search(r"[A-Za-zÀ-ÿ]-(?:</[a-z_0-9]+>)*$", out) \
                and re.sub(r"^(?:<[a-z_0-9]+>)+", "", text)[:1].isupper():
            # A compound of names cut after its hyphen ("Foreke-" + "Dschang",
            # "Bafoussam-" + "Dschang") keeps its hyphen and no space.
            out = out + text
        else:
            out = out + " " + text
    return out


_STYLE_CLASS_RE = re.compile(r"(fc|ff|fs|sc|ls|ws)[0-9a-f]+$")


def _style_kind(cls: str) -> Optional[str]:
    """Kind of a pdf2htmlEX style class ("ff" for ffa, "ls" for ls1f), else None."""
    m = _STYLE_CLASS_RE.match(cls)
    return m.group(1) if m else None


def instrument_html(raw_html_path: str, output_html_path: str) -> Tuple[Dict[str, str], Dict[str, int]]:
    """
    Instruments the raw HTML layout by applying the high-fidelity scaled grouping algorithm.
    Groups words into sentences, segregates table columns, and embeds loading screens.

    Args:
        raw_html_path: Path to the raw compiled HTML file.
        output_html_path: Path where the instrumented HTML should be saved.

    Returns:
        Tuple[Dict[str, str], Dict[str, int]]:
            - original_texts_map: Map of unique translation IDs to unified text strings.
            - tid_to_page: Map of unique translation IDs to their zero-based page index.
    """
    with open(raw_html_path, "rb") as f:
        soup = lxml.html.document_fromstring(
            f.read(), parser=lxml.html.HTMLParser(encoding="utf-8", huge_tree=True))

    apply_embedded_font_styles(soup)
    matrix_map: Dict[str, Tuple[float, float]] = parse_matrix_classes(soup)
    rotated_classes = parse_rotated_matrix_classes(soup)
    spacer_map: Dict[str, float] = parse_spacer_widths(soup)
    color_map:  Dict[str, str] = parse_color_classes(soup)
    hidden_colors: Set[str] = parse_hidden_color_classes(soup)
    x_map, y_map = parse_position_classes(soup)

    # Exact rendered geometry of every line (None -> estimate-based fallback)
    from .geometry import measure_line_boxes
    measured_boxes = measure_line_boxes(raw_html_path)
    pages_list = [e for e in soup.iter("div") if "pf" in _cls(e)]
    symbol_fonts: Set[str] = detect_symbol_font_classes(soup)
    font_size_map: Dict[str, float] = parse_font_sizes(soup)

    # Retrieve configuration directly from JSON storage, falling back to constant if undefined
    threshold_px = float(config_db.get("TranslationConfig", "threshold_px", THRESHOLD_PX))

    original_texts_map: Dict[str, str] = {}
    tid_to_page: Dict[str, int] = {}
    idx: List[int] = [0]
    para_idx: List[int] = [0]

    for page_idx, page_el in enumerate(pages_list):
        # 1. Collect all raw line containers on this page
        div_t_elements = [e for e in page_el.iter("div") if e is not page_el and "t" in _cls(e)]
        
        # 2. Extract real geometric positions for layout sorting
        # def get_div_sort_key(div_t_node: Any) -> Tuple[float, float]:
        #     classes = div_t_node.get("class", [])
        #     x_val = 0.0
        #     y_val = 0.0
        #     for cls in classes:
        #         if cls in x_map:
        #             x_val = x_map[cls]
        #         if cls in y_map:
        #             y_val = y_map[cls]
        #     # pdf2htmlEX uses 'bottom' for Y coordinates. Larger values are at the top.
        #     return -y_val, x_val

        # 3. Sort line containers visually from top-to-bottom and left-to-right
        # sorted_div_t = sorted(div_t_elements, key=get_div_sort_key)

        # 3. Preserve the native DOM reading order from pdf2htmlEX to support multi-column layouts
        sorted_div_t = div_t_elements

        # Sideways single words by the dozen are figure axis labels (e.g. the
        # word-by-word attention maps of a transformer paper), not a table:
        # they are left exactly as drawn instead of becoming one segment each.
        def _sideways_word(d: Any) -> bool:
            return (bool(rotated_classes.keys() & set(_cls(d)))
                    and re.fullmatch(r"\S{1,30}", _text(d).strip()) is not None)
        # A table printed sideways also has single words ("mudflow", "Granite"),
        # but among many lines of several words ("Landslide and", "140 cm"):
        # only a page whose sideways lines are nearly all single words is a figure.
        sideways_lines = sum(1 for d in sorted_div_t
                             if rotated_classes.keys() & set(_cls(d)) and _text(d).strip())
        sideways_words = sum(1 for d in sorted_div_t if _sideways_word(d))
        figure_words = sideways_words >= 15 and sideways_words >= 0.8 * sideways_lines
        page_lines: List[Dict[str, Any]] = []
        page_boxes = None
        if measured_boxes is not None and page_idx < len(measured_boxes) \
                and len(measured_boxes[page_idx]) == len(sorted_div_t):
            page_boxes = measured_boxes[page_idx]

        for line_idx, div_t in enumerate(sorted_div_t):
            # Determine line scaling factors (scaleX, scaleY)
            classes = _cls(div_t)
            if figure_words and _sideways_word(div_t):
                continue
            line_spans: List[Tuple[str, Any]] = []
            sx_orig, sy_orig = 1.0, 1.0
            for cls in classes:
                if cls in matrix_map:
                    sx_orig, sy_orig = matrix_map[cls]
                    break
            # Sideways text (rotated table, vertical label): pdf2htmlEX draws it as
            # a normal line turned by its matrix. Its scales are the lengths of the
            # matrix columns (a, d alone read 0), and the line keeps its rotation
            # through data-rot (unit vectors used by the page script).
            line_rot = next((rotated_classes[c] for c in classes if c in rotated_classes), None)
            if line_rot:
                sx_orig, sy_orig = line_rot[0], line_rot[1]
                div_t.set("data-rot", ",".join(f"{v:.6f}" for v in line_rot[2:]))

            # Hidden OCR text over a scan: once translated, the page script
            # paints the new words visibly over a mask hiding the scanned ones.
            if hidden_colors & set(classes):
                div_t.set("data-ocr", "1")

            children = _pieces(div_t)

            # Word-space threshold relative to the rendered font size: a fixed
            # 2.5px merged real word spaces of small fonts (footnotes, author
            # blocks) into kerning ("AshishVaswani"). Kerning stays < ~0.1em.
            line_fs_cls = next((c for c in classes if c.startswith("fs")), None)
            em_px = font_size_map.get(line_fs_cls, 0.0) * abs(sy_orig or 1.0) if line_fs_cls else 0.0
            word_space_px = min(2.5, max(0.8, 0.15 * em_px)) if em_px > 0 else 2.5
            
            # ── 4. RECURSIVE DOM FLATTENING (Surgically exposes nested spacers inside styled spans) ──
            flattened_children: List[Any] = []
            
            def flatten_element(element: Any, active_classes: List[str]) -> None:
                if isinstance(element, str):
                    if element.strip():
                        # Wrap raw text nodes in a cloned span with inherited classes (ff2, fc0, etc.)
                        flattened_children.append(_new("span", {"class": " ".join(active_classes)}, element))
                    else:
                        flattened_children.append(element)
                    return
                element_tag = _tag(element)
                element_classes = _cls(element)
                if element_tag == "span" and element_classes and any(cls.startswith("_") for cls in element_classes):
                    # Spacers are kept flat without wrapping
                    flattened_children.append(element)
                elif element_tag in ["span", "b", "i", "sup", "sub", "em", "strong"]:
                    current_classes = list(active_classes)
                    if element_classes:
                        own = element_classes
                        # The innermost style wins: a black span (fc0) inside a
                        # blue line (fc1) is black. Inherited classes of the same
                        # kind are dropped instead of accumulating. pdf2htmlEX
                        # numbers its classes in hex (ffa, ls1f): with "ffa ff2"
                        # the later CSS rule (ffa) won, and a math span's "ðÞ"
                        # drew as letters; with "ls5 ls0" an equation number
                        # "(2)" kept the parentheses' wide spacing and lost "2)".
                        own_kinds = {_style_kind(c) for c in own} - {None}
                        current_classes = [c for c in current_classes if _style_kind(c) not in own_kinds]
                        current_classes.extend(own)
                    for child_node in _pieces(element):
                        flatten_element(child_node, current_classes)
                else:
                    flattened_children.append(element)

            for child in children:
                # Bare text inherits the LINE's font/size/color explicitly: the
                # translation span placed around it may carry another font
                # (e.g. the line font is a math font whose 'ð' glyph draws '(').
                flatten_element(child, [c for c in classes if c.startswith(("ff", "fs", "fc"))])

            # Re-bind processing contents to our perfectly flattened line nodes
            children = flattened_children
            del div_t[:]
            div_t.text = None

            div_t_text_preview = " ".join(
                _text(c) for c in children
                if not (_tag(c) == "span" and any(k.startswith("_") for k in _cls(c)))
            )
            # Justified-line detection: several wide gaps of near-equal width on
            # one line are stretched word spaces, not table column cuts.
            wide_gaps: List[float] = []
            for ch in children:
                ch_classes = _cls(ch)
                if _tag(ch) == "span" and ch_classes and any(c.startswith("_") for c in ch_classes):
                    w = next((spacer_map[c[1:]] for c in ch_classes if c.startswith("_") and c[1:] in spacer_map), 0.0)
                    w *= sx_orig
                    if w >= min(threshold_px, 0.8 * em_px if em_px else threshold_px):
                        wide_gaps.append(w)
            line_words = div_t_text_preview.split()
            wordy = bool(line_words) and sum(1 for w in line_words if re.search(r"[A-Za-zÀ-ÿ]{2,}", w)) >= 0.8 * len(line_words)
            justified_line = (
                em_px > 0 and len(wide_gaps) >= 3 and wordy
                and max(wide_gaps) <= 1.3 * min(wide_gaps) and max(wide_gaps) < 2.5 * em_px
            )

            current_group_text: List[str] = []
            current_group_elements: List[Any] = []

            def commit_group() -> None:
                nonlocal current_group_text, current_group_elements
                if not current_group_elements:
                    return

                # Fuse the textual values gathered in the current group
                merged_text = merge_color_runs("".join(current_group_text).strip())
                # "grain-" + soft hyphen + "size": the invisible soft hyphen
                # leaves a gap that read as a space ("grain- size",
                # "Foreke- Dschang"). A hyphen, a space and a word make one
                # compound, except a suspended one ("pre- and post-processing").
                merged_text = _SPLIT_COMPOUND_RE.sub(r"\1-\2", merged_text)
                if merged_text:
                    # --- UNIVERSAL ACCENT NORMALIZATION (NFC) ---
                    # Merges split floating accents (like e + ´) into standard unicode characters (like é)
                    normalized_text = unicodedata.normalize('NFC', merged_text)
                    # LaTeX draws \\mapsto as a bar glyph that the text layer exposes as
                    # "7" + "→": re-rendered in another font it read "v 7→ w".
                    normalized_text = _MAPSTO_RE.sub("↦", normalized_text)
                    
                    gid = f"g-{idx[0]}"
                    original_texts_map[gid] = normalized_text
                    tid_to_page[gid] = page_idx

                    # Copy font styles from the children, but DO NOT inherit fc (font color) classes.
                    # This prevents the parent translation span from bleeding a single color over the entire line.
                    # Inherit ONE font family and ONE font size: the ones carrying the
                    # most characters. Inheriting every ff/fs of the group let the
                    # stylesheet's last rule win (e.g. a monospace e-mail font taking
                    # over a whole translated paragraph line).
                    line_ff = next((c for c in classes if c.startswith("ff")), None)
                    line_fs = next((c for c in classes if c.startswith("fs")), None)
                    ff_weight: Dict[str, int] = {}
                    fs_weight: Dict[str, int] = {}
                    for el in current_group_elements:
                        if isinstance(el, str):
                            continue
                        el_classes = _cls(el)
                        weight = len(_text(el).strip())
                        if weight == 0:
                            continue
                        ff = next((c for c in el_classes if c.startswith("ff")), line_ff)
                        fs = next((c for c in el_classes if c.startswith("fs")), line_fs)
                        if ff:
                            ff_weight[ff] = ff_weight.get(ff, 0) + weight
                        if fs:
                            fs_weight[fs] = fs_weight.get(fs, 0) + weight
                    inherited_classes = ["trans-span"]
                    if ff_weight:
                        inherited_classes.append(max(ff_weight, key=ff_weight.get))
                    if fs_weight:
                        inherited_classes.append(max(fs_weight, key=fs_weight.get))
                    # Wrap the unified group in a single localizable span
                    group_span = _new("span", {
                        "class": " ".join(inherited_classes),
                        "data-trans-id": gid,
                        "data-sx": str(sx_orig),
                        "data-sy": str(sy_orig),
                        "style": "display:inline;"
                    })
                    for el in current_group_elements:
                        _append(group_span, el)
                    
                    # --- GEOMETRIC RESTORATION FIX ---
                    # Cache the exact original styled inner HTML inside the DOM.
                    # This ensures we can restore the pristine English text and fonts
                    # without causing layout metrics or scale calculation drift.
                    group_span.set("data-orig-html", _inner_html(group_span))

                    div_t.append(group_span)
                    line_spans.append((gid, group_span))
                    idx[0] += 1
                else:
                    # Fallback for empty spaces or layout floats
                    for el in current_group_elements:
                        _append(div_t, el)

                current_group_text.clear()
                current_group_elements.clear()

            # Iterate through DOM elements to apply scaled grouping
            for child_pos, child in enumerate(children):
                # child_text = child.get_text().strip() if hasattr(child, "get_text") else str(child).strip()
                
                # Silently skip legacy PDF floating accents
                # if child_text in ACCENTS_TO_IGNORE:
                #     continue

                is_spacer = False
                width = 0.0

                # --- FIX : Systematic and defensive initialization of child_classes ---
                child_classes = _cls(child)

                # Now that it's initialized, we can use it safely
                if _tag(child) == "span" and any(cls.startswith("_") for cls in child_classes):
                    is_spacer = True
                    known_width = False
                    for cls in child_classes:
                        if cls.startswith("_") and len(cls) > 1 and cls[1:] in spacer_map:
                            width = spacer_map[cls[1:]]
                            known_width = True
                            break
                    # pdf2htmlEX writes plain word spaces as <span class="_"> </span>
                    # (no width class): a literal blank is always a real word space.
                    if not known_width and _text(child) and not _text(child).strip():
                        current_group_elements.append(child)
                        current_group_text.append(" ")
                        continue

                if is_spacer:
                    # --- SCALED WIDTH CALCULATION (Core geometry fix) ---
                    scaled_width = width * sx_orig

                    # A wide gap right after a sentence end inside prose is the
                    # double space of justified (LaTeX) text, not a table column:
                    # splitting there broke paragraphs and sentences mid-way.
                    # Double space after a sentence end inside PROSE: the text before
                    # ends with . ? ! (not ")" "]" "," — table cells like "(dev)" or
                    # "top-1 err.") and the next word starts a sentence (capital).
                    # Next WORD, read across kerning spacers: "F<kern>urthermore"
                    # must give "Furthermore", not "F" (which failed the capital +
                    # lowercase test and split the line in two segments).
                    next_text = ""
                    for nxt in children[child_pos + 1:]:
                        n_cls = _cls(nxt)
                        piece = _text(nxt)
                        if _tag(nxt) == "span" and n_cls and any(c.startswith("_") for c in n_cls):
                            if piece.strip() == "" and piece and next_text:
                                break          # a real word space: the next word is complete
                            continue           # kerning adjustment inside the word
                        next_text += piece.strip()
                        if len(next_text) >= 2:
                            break
                    before = "".join(current_group_text)
                    sentence_gap = (
                        em_px > 0 and 0 < scaled_width < 2.0 * em_px
                        and re.search(r"[a-zà-ÿ]{2,}[.?!]\s*$", before) is not None
                        # A capital word, or a Greek/math symbol opening the sentence ("σ is ...")
                        and re.match(r"(?:[A-ZÀ-Þ][a-zà-ÿ]|[\u0370-\u03ff\U0001d400-\U0001d7ff])", next_text) is not None
                        # Prose around the gap (3+ words before it, or 4+ on the line:
                        # "uration.  The trained U-FNO models ..." starts with one word)
                        and (len(re.findall(r"[A-Za-zÀ-ÿ]{2,}", before)) >= 3
                             or len(re.findall(r"[A-Za-zÀ-ÿ]{2,}", div_t_text_preview)) >= 6)
                    )
                    # Gaps narrower than 1 em, or regular gaps of a justified line,
                    # are word spaces whatever the column threshold.
                    # A gap below a word space is kerning inside a word: some
                    # publishers (Adobe PDF Library) cut "Dschang" into
                    # "D" + "sch" + "an" + "g" with thin positive gaps, which read
                    # as "D sch an g" and garbled every translation.
                    word_gap = em_px > 0 and word_space_px <= scaled_width and (
                        scaled_width < 1.0 * em_px or (justified_line and scaled_width < 2.5 * em_px))
                    if sentence_gap or word_gap:
                        current_group_elements.append(child)
                        current_group_text.append(" ")
                    elif abs(scaled_width) >= threshold_px:  # Uses the user-defined threshold px
                        # Case 1: Structural spacing -> Commit active group and append Red Cut marker
                        commit_group()
                        _append(div_t, child)
                    elif scaled_width >= word_space_px:
                        # Case 2: Real word spacing -> Accumulate space and continue
                        current_group_elements.append(child)
                        current_group_text.append(" ")
                    else:
                        # Case 3: Kerning / Accent adjustments -> Accumulate elements WITHOUT any space!
                        current_group_elements.append(child)
                else:
                    # Normal styled text spans or strings
                    if isinstance(child, str):
                        current_group_text.append(str(child))
                        current_group_elements.append(child)
                    else:
                        # Extract raw text content
                        text_content = _text(child)
                        # --- NORMALIZATION FIX: broken symbol-font encodings (Elsevier MT/Adv fonts) ---
                        # Only applied to font classes detected as symbol fonts, so real text
                        # such as Icelandic 'Þór' or the fraction '¼' is never corrupted.
                        own_ff = [c for c in child_classes if c.startswith("ff")]
                        effective_ff = own_ff or [c for c in classes if c.startswith("ff")]
                        if symbol_fonts and any(cls in symbol_fonts for cls in effective_ff):
                            text_content = text_content.translate(SYMBOL_GLYPH_FIXES)
                        
                        # Effective color = the LAST (innermost) fc class
                        color_hex = None
                        fc_classes = [c for c in child_classes if re.fullmatch(r"fc\d+", c)]
                        if fc_classes and fc_classes[-1] != "fc0":
                            color_hex = color_map.get(fc_classes[-1])
                        # Near-black is body text, not a color run
                        if color_hex and all(int(color_hex[i:i + 2], 16) < 0x40 for i in (0, 2, 4)):
                            color_hex = None
                        
                        # Wrap text in style XML tag if a special color is detected
                        if color_hex and text_content.strip():
                            styled_text = f"<color_{color_hex}>{text_content}</color_{color_hex}>"
                        else:
                            styled_text = text_content
                            
                        current_group_text.append(styled_text)
                        current_group_elements.append(child)

            commit_group()

            page_lines.append({
                "spans": line_spans,
                "x": next((x_map[c] for c in classes if c in x_map), None),
                "y": next((y_map[c] for c in classes if c in y_map), None),
                "fs": line_fs_cls,
                "m": next((c for c in classes if c in matrix_map), None),
                "sy": abs(sy_orig or 1.0),
                "em": em_px,
                "box": page_boxes[line_idx] if page_boxes else None,
                "gap": getattr(page_boxes[line_idx], "gap", None) if page_boxes else None,
                "first_gap": getattr(page_boxes[line_idx], "first_gap", None) if page_boxes else None,
                "rot": tuple(line_rot[2:]) if line_rot else None,
                "div": div_t,
            })

        # ── PARAGRAPH RECONSTRUCTION (DeepL-style reflow) ──
        # Lines are grouped per orientation: sideways lines in their own frame,
        # never mixed with the horizontal text around them. Without measured
        # boxes, sideways lines stay single lines.
        orientations: Dict[Any, List[Dict[str, Any]]] = {}
        for line in page_lines:
            orientations.setdefault(line.get("rot"), []).append(line)
        page_paragraphs: List[List[Dict[str, Any]]] = []
        framed: List[List[Dict[str, Any]]] = []
        for rot, rot_lines in orientations.items():
            if rot is None:
                page_paragraphs.extend(group_lines_into_paragraphs(rot_lines, original_texts_map))
                if all(l.get("box") for l in rot_lines):
                    framed.append(rot_lines)
            elif all(l.get("box") for l in rot_lines):
                for l in rot_lines:
                    l["box"] = to_line_frame(l["box"], rot)
                    for key in ("gap", "first_gap"):
                        if l.get(key):
                            l[key] = to_line_frame(l[key], rot)
                set_sideways_room(rot_lines)
                page_paragraphs.extend(group_lines_into_paragraphs(rot_lines, original_texts_map))
                framed.append(rot_lines)
        for para in page_paragraphs:
            pid = f"p-{para_idx[0]}"
            para_idx[0] += 1
            texts = []
            for line_no, line in enumerate(para):
                gid, span = line["spans"][0]
                line_text = original_texts_map.pop(gid)
                tid_to_page.pop(gid, None)
                span.set("data-para", pid)
                span.set("data-para-line", str(line_no))
                for piece in sorted(line.get("pieces", []), key=lambda pc: pc.get("x") or 0.0):
                    piece_texts = []
                    for p_gid, p_span in piece["spans"]:
                        piece_texts.append(original_texts_map.pop(p_gid, "").strip())
                        tid_to_page.pop(p_gid, None)
                        p_span.set("data-para", pid)
                        p_span.set("data-para-line", str(line_no))
                        p_span.set("data-para-absorbed", "1")
                    p_text = " ".join(t for t in piece_texts if t)
                    if piece.get("sup"):
                        line_text = line_text.rstrip() + f"<sup>{p_text}</sup>"
                    elif piece.get("sub"):
                        line_text = line_text.rstrip() + f"<sub>{p_text}</sub>"
                    elif p_text[:1] in ",.;:)]":
                        line_text = line_text.rstrip() + p_text
                    else:
                        line_text = line_text.rstrip() + " " + p_text
                texts.append(line_text)
            original_texts_map[pid] = compose_stacked_accents(merge_color_runs(join_paragraph_lines(texts)))
            tid_to_page[pid] = page_idx

        # Table cells written on two lines where one of the lines also holds
        # other cells of the row ("... A/B/C  Translational" + "landslides"):
        # both halves become ONE segment, translated as a whole and split back
        # over the two places by the page script (data-cell-next).
        for frame_lines in framed:
            for (lead_gid, lead_span), (cont_gid, cont_span) in pair_split_cells(frame_lines, original_texts_map):
                if lead_gid not in original_texts_map or cont_gid not in original_texts_map:
                    continue
                original_texts_map[lead_gid] = join_paragraph_lines(
                    [original_texts_map[lead_gid], original_texts_map.pop(cont_gid)])
                tid_to_page.pop(cont_gid, None)
                lead_span.set("data-cell-next", cont_gid)
                cont_span.set("data-cell-joined", lead_gid)
            # Unit symbols cut off a cell's words ("Longitude (" + "°" + " ′ ″)"):
            # one segment, the symbols hidden once the cell is translated.
            for (lead_gid, lead_span), tail, room in glue_symbol_tails(frame_lines, original_texts_map):
                if lead_gid not in original_texts_map:
                    continue
                text = original_texts_map[lead_gid].rstrip()
                for t_gid, t_span in tail:
                    piece = original_texts_map.pop(t_gid, None)
                    if piece is None:
                        piece = _text(t_span)
                    tid_to_page.pop(t_gid, None)
                    text += piece
                    t_span.set("data-glued", lead_gid)
                original_texts_map[lead_gid] = re.sub(r"\s+", " ", text).strip()
                lead_span.set("data-glue-room", f"{room:.2f}")

    # ── 2. EMBED GLASS OVERLAYS ON ALL PAGES ──
    for p_idx, page in enumerate(pages_list):
        glass_div = _new("div", {
            "id": f"glass-overlay-t-{p_idx}",
            "style": (
                "position: absolute; "
                "top: 5%; "
                "left: 5%; "
                "width: 90%; "
                "height: 90%; "
                "background: rgba(250, 250, 252, 0.98); "
                "border: 3px solid rgba(255,255,255,0.8); "
                "border-radius: 16px; "
                "box-shadow: 0 8px 32px rgba(31,38,135,0.15), 0 0 1px rgba(255,255,255,0.8); "
                "z-index: 1000; "
                "display: none; "
                "justify-content: center; "
                "align-items: center; "
                "pointer-events: none; "
                "transform: translate3d(0, 0, 0); "
                "backface-visibility: hidden; "
                "-webkit-backface-visibility: hidden;"
            )
        })

        inner_div = _new("div", {
            "style": (
                "background: rgba(255,255,255,0.92); "
                "padding: 24px 40px; "
                "border-radius: 12px; "
                "text-align: center; "
                "box-shadow: 0 10px 30px rgba(0,0,0,0.15); "
                "display: flex; "
                "flex-direction: column; "
                "align-items: center;"
            )
        })

        loader_div = _new("div", {"class": "circular-loader"})
        inner_div.append(loader_div)

        text_p = _new("p", {
            "style": "color:#1e293b; font-size:14px; font-weight:600; margin:0; font-family: sans-serif;"
        })
        text_p.text = "Waiting for translation..."
        inner_div.append(text_p)

        glass_div.append(inner_div)
        page.append(glass_div)

    # ── 3. INJECT STYLESHEET RULES (Shimmers, Spinners) ──
    style_tag = _new("style")
    style_tag.text = """
        #sidebar { display: none !important; }
        /* pdf2htmlEX lazily hides off-screen pages (display:none): their lines
           would have no geometry for the paragraph reflow. Keep them rendered. */
        .pc { display: block !important; }
        #page-container { left: 0 !important; margin: 0 auto !important; }

        span[data-trans-id].translated {
            word-spacing: 0.25em !important;
            /* justified source lines carry letter-spacing that does not apply to new text */
            letter-spacing: normal !important;
        }

        div.t {
            white-space: nowrap !important;
        }

        /* Printed PDF: exact glyph advances. With hinting, every text run of
           a line ("2," "4," "6," "8") was rounded on its own, and the cell
           after them drifted from its column by up to 3 pt. */
        @media print {
            body { text-rendering: geometricPrecision; }
        }

        /* Scanned page: blank box over the scanned words of a translated line,
           drawn under the line, which then shows its new text as ink. */
        .rt-scan-mask {
            position: absolute;
            background: #ffffff;
            overflow: hidden;
            pointer-events: none;
        }
        /* The hidden OCR font has empty glyphs: the new text needs a real one. */
        div.t[data-masked], div.t[data-masked] span {
            color: #111111 !important;
            font-family: "Times New Roman", "Liberation Serif", "Nimbus Roman", "DejaVu Serif", serif !important;
        }

        /* pdf2htmlEX writes some word spaces as <span class="_"> </span>: nowrap would
           collapse that lone blank (inline-block) and glue words ("KaimingHe"). */
        div.t span._ {
            white-space: pre !important;
        }

       @keyframes loading-shimmer {
            0% { background-position: 100% 0; }
            100% { background-position: 0% 0; }
        }

        /* Skeleton bars: the highlight sweeps the WHOLE line (it used to stop
           after 300 px), with soft, page-neutral tones and rounded ends. */
        .shimmer-line {
            display: inline-block !important;
            background-color: rgba(148, 163, 184, 0.22) !important;
            background-image: linear-gradient(90deg,
                rgba(148, 163, 184, 0) 35%,
                rgba(148, 163, 184, 0.45) 50%,
                rgba(148, 163, 184, 0) 65%) !important;
            background-size: 300% 100% !important;
            background-repeat: no-repeat !important;
            animation: loading-shimmer 1.6s infinite ease-in-out !important;
            will-change: background-position !important;
            transform: translateZ(0) !important;
            border-radius: 999px !important;
            color: transparent !important;
            min-width: 30px;
        }
        @media (prefers-reduced-motion: reduce) {
            .shimmer-line { animation: none !important; }
        }
        .shimmer-line * { color: transparent !important; }

        .circular-loader {
            border: 4px solid #f3f4f6 !important;
            border-top: 4px solid #4f8ef7 !important;
            border-radius: 50% !important;
            width: 36px !important; height: 36px !important;
            animation: spin 1s linear infinite !important;
            margin-bottom: 12px !important;
        }
        @keyframes spin {
            0%   { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
    """
    soup.head.append(style_tag)

    # ── 4. INJECT CLIENT JAVASCRIPT ACTIONS (DOM streams & dynamic page resets) ──
    script_tag = _new("script")
    script_tag.text = r"""

        // ══════════════════════════════════════════════════════════════════
        // PARAGRAPH REFLOW (DeepL-style): a paragraph is translated as ONE text,
        // then its words are redistributed over the ORIGINAL line slots with a
        // single horizontal compression for the whole block, justified when the
        // source paragraph was justified. Inline <color_HEX>, <sup>, <sub>,
        // <b>, <i> tags are rendered as styled runs (never parsed as HTML).
        // ══════════════════════════════════════════════════════════════════
        var rtCanvas = null;
        function rtCtx() {
            if (!rtCanvas) rtCanvas = document.createElement('canvas');
            return rtCanvas.getContext('2d');
        }

        // Original geometry of a line, in PAGE coordinates (unzoomed CSS px).
        // pdf2htmlEX nests lines in clip boxes (div.c) for many publisher PDFs,
        // so offsetLeft is relative to the clip box: page rects are used instead.
        // Transform of a line scaled by (sx along its text, sy across it). A
        // sideways line (data-rot = text and line-advance unit vectors) keeps
        // its rotation; a horizontal line gets matrix(sx,0,0,sy).
        function rtMatrix(divT, sx, sy) {
            var r = divT.getAttribute('data-rot');
            if (!r) return 'matrix(' + sx + ',0,0,' + sy + ',0,0)';
            var u = r.split(',').map(parseFloat);
            return 'matrix(' + (u[0] * sx) + ',' + (u[1] * sx) + ',' + (u[2] * sy) + ',' + (u[3] * sy) + ',0,0)';
        }

        function rtCacheGeometry(divT) {
            if (!divT.hasAttribute('data-orig-sw') && !divT.querySelector('span[data-trans-id]')) {
                // Line that is never translated (numbers, sideways table text...):
                // geometry is READ from its box, its own transform (scale,
                // rotation) must stay untouched.
                var pg = divT.closest('.pf') || document.body;
                var pgr = pg.getBoundingClientRect();
                var kk = (pg.offsetWidth && pgr.width) ? pgr.width / pg.offsetWidth : 1;
                var rr = divT.getBoundingClientRect();
                divT.setAttribute('data-orig-sw', rr.width / kk);
                divT.setAttribute('data-sx-orig', 1);
                divT.setAttribute('data-sy-orig', 1);
            }
            if (!divT.hasAttribute('data-orig-sw')) {
                var span = divT.querySelector('span[data-trans-id]');
                var sx0 = parseFloat((span && span.getAttribute('data-sx')) || '1');
                var sy0 = parseFloat((span && span.getAttribute('data-sy')) || '1');
                divT.style.transform = rtMatrix(divT, sx0, sy0);
                divT.setAttribute('data-orig-sw', divT.scrollWidth);
                divT.setAttribute('data-sx-orig', sx0);
                divT.setAttribute('data-sy-orig', sy0);
            }
            if (!divT.hasAttribute('data-orig-pleft')) {
                var page = divT.closest('.pf') || document.body;
                var pr = page.getBoundingClientRect();
                var k = (page.offsetWidth && pr.width) ? pr.width / page.offsetWidth : 1;
                var r = divT.getBoundingClientRect();
                var rot = divT.getAttribute('data-rot');
                if (rot) {
                    // Start of a sideways line, measured along its own text direction
                    var u = rot.split(',').map(parseFloat);
                    var dots = [[r.left, r.top], [r.right, r.top], [r.left, r.bottom], [r.right, r.bottom]]
                        .map(function (c) { return ((c[0] - pr.left) * u[0] + (c[1] - pr.top) * u[1]) / k; });
                    divT.setAttribute('data-orig-pleft', Math.min.apply(null, dots));
                } else {
                    divT.setAttribute('data-orig-pleft', (r.left - pr.left) / k);
                }
                divT.setAttribute('data-orig-left', divT.offsetLeft);
            }
            var sw = parseFloat(divT.getAttribute('data-orig-sw'));
            var sxo = parseFloat(divT.getAttribute('data-sx-orig'));
            var pleft = parseFloat(divT.getAttribute('data-orig-pleft'));
            return { left: pleft, right: pleft + sw * sxo, sw: sw, offsetLeft: parseFloat(divT.getAttribute('data-orig-left')),
                     sx: sxo, sy: parseFloat(divT.getAttribute('data-sy-orig')) };
        }

        // The mask is not plain white: it shows the page image under it with
        // its dark strokes erased (an SVG morphological closing), so a coloured
        // table cell or a tinted scan
        // keeps its colour under the new words. Without a page image: white.
        function rtEraseFilter(radius) {
            var id = 'rt-erase-' + radius;
            if (document.getElementById(id)) return id;
            var ns = 'http://www.w3.org/2000/svg';
            var holder = document.getElementById('rt-erase-defs');
            if (!holder) {
                holder = document.createElementNS(ns, 'svg');
                holder.setAttribute('id', 'rt-erase-defs');
                holder.setAttribute('width', '0'); holder.setAttribute('height', '0');
                holder.setAttribute('aria-hidden', 'true');
                holder.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';
                holder.appendChild(document.createElementNS(ns, 'defs'));
                document.body.appendChild(holder);
            }
            var f = document.createElementNS(ns, 'filter');
            f.setAttribute('id', id);
            f.setAttribute('x', '0'); f.setAttribute('y', '0');
            f.setAttribute('width', '1'); f.setAttribute('height', '1');
            f.setAttribute('color-interpolation-filters', 'sRGB');
            // Closing (dilate, erode): dark strokes vanish. Opening (erode,
            // dilate, twice as wide): the light halos that JPEG scans leave
            // around letters vanish too. A blur evens out the paper's grain.
            var prim = function (tag, attrs) {
                var e = document.createElementNS(ns, tag);
                Object.keys(attrs).forEach(function (a) { e.setAttribute(a, attrs[a]); });
                f.appendChild(e);
            };
            prim('feMorphology', { operator: 'dilate', radius: String(radius), 'in': 'SourceGraphic', result: 'a' });
            prim('feMorphology', { operator: 'erode', radius: String(radius), 'in': 'a', result: 'b' });
            prim('feMorphology', { operator: 'erode', radius: String(2 * radius), 'in': 'b', result: 'c' });
            prim('feMorphology', { operator: 'dilate', radius: String(2 * radius), 'in': 'c', result: 'd' });
            prim('feGaussianBlur', { stdDeviation: String(radius), 'in': 'd' });
            holder.firstChild.appendChild(f);
            return id;
        }
        function rtFillScanMask(m, cb, cbr, k, mx, my, mw, mh, em) {
            if (!(mw > 0 && mh > 0)) return;
            var imgs = cb.querySelectorAll('img.bi');
            var used = 0;
            // Radius about a fifth of the letter height: wide enough for bold
            // strokes, also once the page is printed at another scale.
            var radius = Math.max(1, Math.min(12, Math.round(0.2 * em)));
            // The filter works on a larger box (margin on every side) clipped by
            // the mask: its edge effects stay outside what is shown.
            var pad = 4 * radius;
            var box = document.createElement('div');
            box.style.cssText = 'position:absolute;left:' + (-100 * pad / mw) + '%;top:' + (-100 * pad / mh) + '%;' +
                'width:' + (100 * (mw + 2 * pad) / mw) + '%;height:' + (100 * (mh + 2 * pad) / mh) + '%';
            mx -= pad; my -= pad; mw += 2 * pad; mh += 2 * pad;
            for (var i = 0; i < imgs.length; i++) {
                var ir = imgs[i].getBoundingClientRect();
                if (!ir.width || !ir.height) continue;
                var ix = (ir.left - cbr.left) / k - cb.clientLeft, iy = (ir.top - cbr.top) / k - cb.clientTop;
                var iw = ir.width / k, ih = ir.height / k;
                if (ix > mx + mw || iy > my + mh || ix + iw < mx || iy + ih < my) continue;
                var c = document.createElement('img');
                c.alt = '';
                c.src = imgs[i].currentSrc || imgs[i].src;
                c.style.cssText = 'position:absolute;margin:0;border:0;max-width:none;max-height:none;' +
                    'left:' + (100 * (ix - mx) / mw) + '%;top:' + (100 * (iy - my) / mh) + '%;' +
                    'width:' + (100 * iw / mw) + '%;height:' + (100 * ih / mh) + '%';
                box.appendChild(c);
                used++;
            }
            if (!used) return;
            box.style.filter = 'url(#' + rtEraseFilter(radius) + ')';
            m.appendChild(box);
            // No white under the image: it showed as a thin light line where
            // the box edge falls between two pixels.
            m.style.background = 'transparent';
        }

        // Scanned page (hidden OCR text, data-ocr): the words the reader sees
        // are pixels of the page image. Before a line gets its translation, a
        // blank box is laid over its ORIGINAL extent (measured once, before any
        // change) and the line becomes visible ink. The box spans the line from
        // just above its cap height to below its descenders, in em of the line.
        function rtMaskScan(divT) {
            if (!divT || !divT.hasAttribute('data-ocr') || divT.hasAttribute('data-masked')) return;
            if (divT.hasAttribute('data-rot')) return;
            var cb = divT.offsetParent;
            if (!cb) return;
            var cbr = cb.getBoundingClientRect();
            var k = (cb.offsetWidth && cbr.width) ? cbr.width / cb.offsetWidth : 1;
            var r = divT.getBoundingClientRect();
            if (!r.width || !r.height) return;
            var span = divT.querySelector('span[data-trans-id]');
            var sy = parseFloat((span && span.getAttribute('data-sy')) || '0');
            if (!sy) { try { sy = new DOMMatrix(getComputedStyle(divT).transform).d; } catch (e) { sy = 1; } }
            var em = (parseFloat(getComputedStyle(divT).fontSize) || 0) * Math.abs(sy || 1);
            if (!em) em = r.height / k;
            var left = (r.left - cbr.left) / k - cb.clientLeft;
            var base = (r.bottom - cbr.top) / k - cb.clientTop;
            // In percent of the page box: pdf2htmlEX prints pages with other
            // units than the screen (its @media print rules), px would drift.
            var W = cb.clientWidth, H = cb.clientHeight;
            if (!W || !H) return;
            var pct = function (v, d) { return (100 * v / d) + '%'; };
            var mx = left - 0.12 * em, my = base - 1.06 * em;
            var mw = r.width / k + 0.36 * em, mh = 1.42 * em;
            var m = document.createElement('div');
            m.className = 'rt-scan-mask';
            m.style.left = pct(mx, W);
            m.style.top = pct(my, H);
            m.style.width = pct(mw, W);
            m.style.height = pct(mh, H);
            rtFillScanMask(m, cb, cbr, k, mx, my, mw, mh, em);
            divT.parentNode.insertBefore(m, divT);
            divT.setAttribute('data-masked', '1');
        }

        // Text column of a page (single-column layouts only): the extent of its
        // wide lines (>= 45% of the page). Two-column pages have no such line,
        // so lone lines there keep their original width. Cached per page.
        function rtColumnBounds(page) {
            if (page.hasAttribute('data-col-left')) {
                var l = parseFloat(page.getAttribute('data-col-left'));
                return isNaN(l) ? null : { left: l, right: parseFloat(page.getAttribute('data-col-right')) };
            }
            var pageW = page.offsetWidth, left = Infinity, right = -Infinity;
            page.querySelectorAll('div.t').forEach(function (d) {
                if (!d.querySelector('span[data-trans-id]') || d.hasAttribute('data-rot')) return;
                var g = rtCacheGeometry(d);
                if (g.right - g.left >= 0.45 * pageW) {
                    left = Math.min(left, g.left);
                    right = Math.max(right, g.right);
                }
            });
            var ok = left < Infinity;
            page.setAttribute('data-col-left', ok ? left : 'none');
            page.setAttribute('data-col-right', ok ? right : 'none');
            return ok ? { left: left, right: right } : null;
        }

        // Do at least 4 other long lines of the page end on this right edge
        // (within 0.3 % of the page width)? True in a justified text column,
        // false in a table column, whose lines are ragged.
        function rtSharedRightEdge(page, left, right, own) {
            if (!page) return true;
            var pageW = page.offsetWidth || 1, n = 0;
            var lines = page.querySelectorAll('div.t');
            for (var i = 0; i < lines.length && n < 4; i++) {
                var d = lines[i];
                if (own.has(d) || !d.querySelector('span[data-trans-id]') || d.hasAttribute('data-rot')) continue;
                var g = rtCacheGeometry(d);
                if (Math.abs(g.right - right) <= 0.003 * pageW && (g.right - g.left) >= 0.5 * (right - left)) n++;
            }
            return n >= 4;
        }

        // Centered = clearly indented on BOTH sides by the same amount. A first
        // line with a paragraph indent that happens to end a little before the
        // margin is not centered.
        function rtCenteredInColumn(g, col, pageW) {
            var gapL = g.left - col.left, gapR = col.right - g.right;
            if (gapL <= 0.04 * pageW || gapR <= 0.04 * pageW) return false;
            if (Math.abs(gapL - gapR) < 0.015 * pageW) return true;
            // Column edges come from line widths that overshoot the margin
            // (justified LaTeX lines measure ~2 % wider): a line centered on the
            // PAGE to 0.5 %, with clear room on both sides, is centered too.
            // Without this the title of "Attention Is All You Need" was not.
            return Math.abs((g.left + g.right) / 2 - pageW / 2) < 0.005 * pageW
                && Math.abs(gapL - gapR) < 0.04 * pageW;
        }

        // Vertical extent of a line in page coordinates (unzoomed px)
        function rtVerticalSpan(divT, page) {
            var pr = page.getBoundingClientRect();
            var k = (page.offsetHeight && pr.height) ? pr.height / page.offsetHeight : 1;
            var r = divT.getBoundingClientRect();
            return { top: (r.top - pr.top) / k, bottom: (r.bottom - pr.top) / k };
        }

        // Extra width (px) a lone line may take on its right: up to the column
        // edge, never over another line of the same row (table cell, equation
        // number...). Two-column pages get 0; a centered line gets room on both sides.
        function rtFreeRoomRight(divT) {
            var page = divT.closest('.pf');
            // Sideways line: room measured in its own frame at instrumentation
            if (divT.hasAttribute('data-rot')) return parseFloat(divT.getAttribute('data-frame-room')) || 0;
            if (!page) return 0;
            var col = rtColumnBounds(page);
            if (!col) return 0;
            var g = rtCacheGeometry(divT);
            if (g.left < col.left - 4 || g.right > col.right + 4) return 0;
            var em = 0.03 * page.offsetWidth;
            var centered = rtCenteredInColumn(g, col, page.offsetWidth);
            var v = rtVerticalSpan(divT, page), limit = col.right, limitL = col.left;
            page.querySelectorAll('div.t').forEach(function (d) {
                if (d === divT || d.hasAttribute('data-rot')) return;
                var dv = rtVerticalSpan(d, page);
                if (Math.min(dv.bottom, v.bottom) - Math.max(dv.top, v.top) <= 0.3 * (v.bottom - v.top)) return;
                var dg = rtCacheGeometry(d);
                if (dg.left >= g.right - 1) limit = Math.min(limit, dg.left - 0.5 * em);
                if (dg.right <= g.left + 1) limitL = Math.max(limitL, dg.right + 0.5 * em);
            });
            // A centered line (title, heading) grows on both sides, then is
            // re-centered: a longer translated title no longer shrinks to the
            // width of the original one.
            if (centered) return Math.max(0, 2 * Math.min(g.left - limitL, limit - g.right));
            return Math.max(0, limit - g.right);
        }

        // Splits translated text into styled words: [{parts:[{t, st}], space}]
        function rtTokenize(text) {
            var tokens = [], cur = null, style = {}, stack = [];
            var re = /<(\/?)(color_([0-9a-fA-F]{6})|color(?:_\w+)?|sup|sub|b|i)>/g, last = 0, m;
            var pieces = [];
            while ((m = re.exec(text)) !== null) {
                if (m.index > last) pieces.push({ t: text.slice(last, m.index), st: Object.assign({}, style) });
                var closing = m[1] === '/', tag = m[2];
                if (!closing) {
                    stack.push(Object.assign({}, style));
                    if (m[3]) style.color = '#' + m[3];
                    else if (tag === 'sup') style.sup = true;
                    else if (tag === 'sub') style.sub = true;
                    else if (tag === 'b') style.b = true;
                    else if (tag === 'i') style.i = true;
                } else {
                    style = stack.length ? stack.pop() : {};
                }
                last = re.lastIndex;
            }
            if (last < text.length) pieces.push({ t: text.slice(last), st: Object.assign({}, style) });

            var pendingSpace = false;
            pieces.forEach(function (p) {
                p.t.split(/(\s+)/).forEach(function (chunk) {
                    if (!chunk) return;
                    if (/^\s+$/.test(chunk)) { pendingSpace = true; cur = null; return; }
                    // Chinese / Japanese have no spaces: a line may break between
                    // any two characters, so each character is its own token.
                    rtBreakUnits(chunk).forEach(function (unit, u) {
                        if (u > 0) {
                            cur = { parts: [], space: false };
                            tokens.push(cur);
                        } else if (!cur || pendingSpace) {
                            cur = { parts: [], space: pendingSpace && tokens.length > 0 };
                            tokens.push(cur);
                            pendingSpace = false;
                        }
                        cur.parts.push({ t: unit, st: p.st });
                    });
                });
            });
            return tokens;
        }

        // Ideographs, kana and full-width forms (Hangul keeps its spaces)
        var RT_CJK = /[\u2e80-\u2fff\u3000-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef]/;
        // Never at the start of a line (closing marks, small kana, prolonged sound)
        var RT_NO_START = /[\u3001\u3002\uff0c\uff0e\u30fb\uff1a\uff1b\uff1f\uff01\u30fc\u300d\u300f\uff09\u3011\u3015\u3009\u300b\u301f\u2019\u201d\uff3d\uff5d\u309d\u309e\u30fd\u30fe\u3005\u3041\u3043\u3045\u3047\u3049\u3063\u3083\u3085\u3087\u308e\u30a1\u30a3\u30a5\u30a7\u30a9\u30c3\u30e3\u30e5\u30e7\u30ee\u30f5\u30f6.,;:!?)\]}%]/;
        // Never at the end of a line (opening marks)
        var RT_NO_END = /[\u300c\u300e\uff08\u3010\u3014\u3008\u300a\u301d\u2018\u201c\uff3b\uff5b(\[{]/;

        // A space-free chunk split where a line may break: after every CJK
        // character, never inside a Latin word or number.
        function rtBreakUnits(chunk) {
            if (!RT_CJK.test(chunk)) return [chunk];
            var chars = Array.from(chunk), units = [], cur = '';
            for (var i = 0; i < chars.length; i++) {
                var ch = chars[i], next = chars[i + 1];
                cur += ch;
                if (next === undefined) break;
                var cjkHere = RT_CJK.test(ch), cjkNext = RT_CJK.test(next);
                var canBreak = (cjkHere || cjkNext) && !RT_NO_START.test(next) && !RT_NO_END.test(ch);
                if (canBreak) { units.push(cur); cur = ''; }
            }
            if (cur) units.push(cur);
            return units;
        }

        function rtFontFor(span, st) {
            var cs = getComputedStyle(span);
            var size = parseFloat(cs.fontSize) * ((st && (st.sup || st.sub)) ? 0.7 : 1);
            var weight = (st && st.b) ? '700' : cs.fontWeight;
            var fstyle = (st && st.i) ? 'italic' : cs.fontStyle;
            return fstyle + ' ' + weight + ' ' + size + 'px ' + cs.fontFamily;
        }

        function rtRenderTokens(span, tokens) {
            while (span.firstChild) span.removeChild(span.firstChild);
            tokens.forEach(function (tok, k) {
                if (k > 0 && tok.space) span.appendChild(document.createTextNode(' '));
                tok.parts.forEach(function (p) {
                    var st = p.st || {};
                    if (!st.color && !st.sup && !st.sub && !st.b && !st.i) {
                        span.appendChild(document.createTextNode(p.t));
                        return;
                    }
                    var el = document.createElement('span');
                    if (st.color) el.style.color = st.color;
                    if (st.b) el.style.fontWeight = '700';
                    if (st.i) el.style.fontStyle = 'italic';
                    if (st.sup || st.sub) {
                        el.style.fontSize = '70%';
                        el.style.verticalAlign = st.sup ? 'super' : 'sub';
                        el.style.lineHeight = '0';
                    }
                    el.textContent = p.t;
                    span.appendChild(el);
                });
            });
        }

        // Original width of a table cell, measured on a hidden copy of its
        // original markup in the same line: measured when the translation is
        // applied, the embedded font may not be loaded yet, and a cell measured
        // with a fallback font pushed the next columns out of place.
        // Splits the translation of a two-line cell between its two halves:
        // null when the text is the original one, else [first, second]; one
        // word stays whole on the first line and the second one is blanked.
        function rtSplitCell(lead, cont, text) {
            var origOf = function (e) {
                var h = e.getAttribute('data-orig-html');
                return h !== null ? (new DOMParser().parseFromString(h, 'text/html').body.textContent || '') : e.textContent;
            };
            var norm = function (t) { return String(t).replace(/<[^>]+>/g, '').replace(/[\s\u00ad-]+/g, ''); };
            if (norm(origOf(lead) + origOf(cont)) === norm(text)) return null;
            var widthOf = function (e) {
                if (!e.hasAttribute('data-split-w')) {
                    var w = e.getAttribute('data-orig-html') !== null ? rtOrigCellWidth(e) : e.offsetWidth;
                    e.setAttribute('data-split-w', w || 1);
                }
                return parseFloat(e.getAttribute('data-split-w')) || 1;
            };
            // Each half may also use the free room after it when it ends its line
            var roomOf = function (e) {
                var d = e.closest('div.t'), segs = d.querySelectorAll('span[data-trans-id]');
                if (segs[segs.length - 1] !== e) return 0;
                return rtFreeRoomRight(d) / (rtCacheGeometry(d).sx || 1);
            };
            // ... but the second half stays in the column of the first one:
            // free room below a cell is no reason to leave its column.
            var cap1 = widthOf(lead) + roomOf(lead);
            var cap2 = Math.min(widthOf(cont) + roomOf(cont), Math.max(widthOf(cont), cap1));
            var words = text.trim().split(/\s+/);
            if (words.length < 2 || /</.test(text)) {
                // One word: on the half that lies on the row's line of cells
                // ("profile" under "Type of" in a header aligned at the bottom)
                var many = function (e) { return e.closest('div.t').querySelectorAll('span[data-trans-id]').length > 1; };
                return (many(cont) && !many(lead)) ? ['\u00a0', text.trim()] : [text.trim(), '\u00a0'];
            }
            var ctx = rtCtx();
            ctx.font = rtFontFor(lead, null);
            var best = null;
            for (var k = 1; k < words.length; k++) {
                var a = words.slice(0, k).join(' '), b = words.slice(k).join(' ');
                var cost = Math.max(ctx.measureText(a).width / cap1, ctx.measureText(b).width / cap2);
                if (!best || cost < best.cost) best = { cost: cost, parts: [a, b] };
            }
            return best.parts;
        }

        function rtOrigCellWidth(span) {
            var orig = span.getAttribute('data-orig-html');
            if (orig === null) return parseFloat(span.getAttribute('data-cell-w')) || 0;
            var probe = span.cloneNode(false);
            probe.removeAttribute('style');
            probe.removeAttribute('data-trans-id');
            // Rebuilt from an inert parse: only spans (with their classes) and
            // text are copied, never markup that could run anything.
            var doc = new DOMParser().parseFromString(orig, 'text/html');
            (function copy(from, to) {
                Array.prototype.forEach.call(from.childNodes, function (n) {
                    if (n.nodeType === 3) to.appendChild(document.createTextNode(n.nodeValue));
                    else if (n.nodeType === 1 && n.tagName === 'SPAN') {
                        var el = document.createElement('span');
                        el.className = n.className;
                        to.appendChild(el);
                        copy(n, el);
                    }
                });
            })(doc.body || doc.createElement('body'), probe);
            probe.style.position = 'absolute';
            probe.style.visibility = 'hidden';
            probe.style.whiteSpace = 'nowrap';
            span.parentNode.appendChild(probe);
            var w = probe.offsetWidth;
            probe.remove();
            return w;
        }

        function rtFitRowCell(span) {
            var divT = span.closest('div.t');
            if (!divT) return;
            var cellW = rtOrigCellWidth(span);
            var cellRoom = parseFloat(span.getAttribute('data-cell-room')) || 0;
            var rowSx = parseFloat(divT.getAttribute('data-sx-orig')) || 1;
            span.style.display = 'inline-block';
            span.style.whiteSpace = 'nowrap';
            span.style.width = 'auto';
            span.style.transform = '';
            var natural = span.offsetWidth;
            var fsPx = parseFloat(getComputedStyle(span).fontSize) || 0;
            // The cell keeps its original width in the layout, so the next
            // columns stay where they were; a longer text may run into the
            // gap that follows it (minus one em, so columns never touch), or
            // into the free page margin after the last cell, before it shrinks.
            var limit = cellW;
            if (cellRoom > 0) limit += cellRoom / rowSx;
            var next = span.nextElementSibling;
            if (next && /(^| )_( |$)/.test(next.className) && !next.hasAttribute('data-trans-id'))
                limit += Math.max(0, next.offsetWidth - fsPx);
            if (cellW > 0) {
                // In em, not px: pdf2htmlEX prints pages in pt with its own
                // @media print rules, so a px width taken on screen came out
                // too narrow on paper and pulled the next columns to the left.
                span.style.width = fsPx > 0 ? (cellW / fsPx) + 'em' : cellW + 'px';
                if (natural > limit) {
                    var r = limit / natural;
                    span.style.transformOrigin = '0 80%';
                    span.style.transform = 'scale(' + r + ',' + Math.max(r, 0.82) + ')';
                }
                // Half of a centered two-line cell: centered on the cell's
                // original middle, like its other half (in em, for print too).
                span.style.textAlign = '';
                span.style.marginLeft = '';
                if (span.hasAttribute('data-cell-center')) {
                    if (natural <= cellW) span.style.textAlign = 'center';
                    else if (fsPx > 0) span.style.marginLeft = (-(Math.min(natural, limit) - cellW) / 2 / fsPx) + 'em';
                }
            }
            var rowPage = divT.closest('.pf');
            if (rowPage) window.scheduleHarmonize(rowPage);
        }

        var rtRelayoutTimer = null;
        function rtRelayoutAll() {
            clearTimeout(rtRelayoutTimer);
            rtRelayoutTimer = setTimeout(function () {
                document.querySelectorAll('span[data-row-cell]').forEach(rtFitRowCell);
                var paras = window.__rtParas || {};
                Object.keys(paras).forEach(function (pid) {
                    // Only paragraphs still shown translated: a paragraph reset to
                    // the original (language switch) must not get its old text back.
                    var slot = document.querySelector('[data-para="' + pid + '"]:not([data-para-absorbed])');
                    if (slot && slot.classList.contains('translated')) window.reflowParagraph(pid, paras[pid]);
                    else delete paras[pid];
                });
                if (window.harmonizeAllPages) window.harmonizeAllPages();
            }, 30);
        }
        if (document.fonts && document.fonts.addEventListener) {
            document.fonts.addEventListener('loadingdone', rtRelayoutAll);
        }

        window.reflowParagraph = function (paraId, translatedText) {
            var all = Array.prototype.slice.call(document.querySelectorAll('[data-para="' + paraId + '"]'));
            if (!all.length) return;
            translatedText = String(translatedText).replace(/\s*\n\s*/g, ' ').trim();
            var lineNo = function (s) { return parseInt(s.getAttribute('data-para-line') || '0', 10); };
            var slots = all.filter(function (s) { return !s.hasAttribute('data-para-absorbed'); })
                           .sort(function (a, b) { return lineNo(a) - lineNo(b); });
            if (!slots.length) return;

            // Original geometry: left edge of each slot, right edge of each visual line
            var rights = {}, paraRight = -Infinity, sxs = [];
            all.forEach(function (s) {
                var g = rtCacheGeometry(s.closest('div.t'));
                var n = lineNo(s);
                rights[n] = Math.max(rights[n] || -Infinity, g.right);
                paraRight = Math.max(paraRight, g.right);
            });
            var geo = slots.map(function (s) {
                var g = rtCacheGeometry(s.closest('div.t'));
                sxs.push(g.sx);
                return g;
            });
            // Scanned page: geometry above was read in the source font, the
            // masked lines now switch to a real one (see rtMaskScan).
            all.forEach(function (s) { rtMaskScan(s.closest('div.t')); });
            var sorted = sxs.slice().sort(function (a, b) { return a - b; });
            var sxBase = sorted[Math.floor(sorted.length / 2)];

            // Common right edge = median of the full lines' right edges (all but
            // the last line). The max was fooled by lines ending with an
            // invisible trailing spacer, which widened the whole block.
            // Never extend past text of ANOTHER column on the same line (tables,
            // side-by-side columns): clamp the block's right edge before it.
            (function () {
                var page = slots[0].closest('.pf');
                if (!page || slots[0].closest('div.t').hasAttribute('data-rot')) return;
                var own = new Set(all.map(function (s) { return s.closest('div.t'); }));
                var pr = page.getBoundingClientRect();
                var k = (page.offsetWidth && pr.width) ? pr.width / page.offsetWidth : 1;
                var limit = Infinity;
                var rects = slots.map(function (s) { return s.closest('div.t').getBoundingClientRect(); });
                page.querySelectorAll('div.t').forEach(function (d) {
                    if (own.has(d) || !d.textContent.trim() || d.hasAttribute('data-rot')) return;
                    var r = d.getBoundingClientRect();
                    var left = (r.left - pr.left) / k;
                    for (var i = 0; i < rects.length; i++) {
                        var a = rects[i];
                        var overlapV = Math.min(a.bottom, r.bottom) - Math.max(a.top, r.top);
                        // A neighbour column starts AFTER this line's own text:
                        // stacked accents (separate glyph boxes over a letter)
                        // lie inside the line and must not shrink the block.
                        var ownRight = (a.right - pr.left) / k;
                        if (overlapV > 0.5 * Math.min(a.height, r.height) && left > ownRight - 2) {
                            limit = Math.min(limit, left - 4);
                        }
                    }
                });
                // A "neighbour" that would leave less than half of the typical
                // line width is the paragraph's own continuation (a word split
                // around a stacked accent), not another column.
                var widths = geo.map(function (g) { return g.right - g.left; }).sort(function (a, b) { return a - b; });
                var typicalWidth = widths[Math.floor(widths.length / 2)] || 0;
                var minLeft = Math.min.apply(null, geo.map(function (g) { return g.left; }));
                if (limit - minLeft < 0.5 * typicalWidth) limit = Infinity;
                if (limit < Infinity && limit < paraRight) paraRight = Math.max(limit, Math.max.apply(null, geo.map(function (g) { return g.left; })) + 20);
            })();

            var lineRights = slots.map(function (s) { return rights[lineNo(s)]; });
            var fullRights = (lineRights.length > 1 ? lineRights.slice(0, -1) : lineRights).slice().sort(function (a, b) { return a - b; });
            var medianRight = fullRights[Math.floor(fullRights.length / 2)];
            paraRight = Math.min(paraRight, Math.max(medianRight, lineRights[lineRights.length - 1] || medianRight));
            var paraLeft = Math.min.apply(null, geo.map(function (g) { return g.left; }));
            var paraWidth = Math.max(1, paraRight - paraLeft);

            // Justified source? (non-last lines reach the common right edge)
            var full = 0;
            for (var i = 0; i < slots.length - 1; i++) {
                if (rights[lineNo(slots[i])] >= paraRight - 0.02 * paraWidth) full++;
            }
            var justified = slots.length >= 2 && full >= Math.max(1, Math.ceil(0.6 * (slots.length - 1)));
            // A short block proves nothing by itself: its first line always
            // "reaches" its own right edge, and half of a few ragged lines reach
            // their median. A ragged table cell was justified, its first line
            // spread with wide gaps. A block of up to 6 lines is justified only
            // when other lines of the page end on the same right edge (a
            // justified text column).
            if (justified && slots.length <= 6) {
                justified = rtSharedRightEdge(slots[0].closest('.pf'),
                    Math.min.apply(null, geo.map(function (g) { return g.left; })), paraRight,
                    new Set(all.map(function (s) { return s.closest('div.t'); })));
            }

            // One font for the whole block: the font carrying the most characters
            // in the source paragraph (not the first line's, which may start
            // with an italic or bold word).
            var ffWeight = {}, ffSpan = {};
            all.forEach(function (s) {
                var cls = (s.getAttribute('data-orig-class') || s.className);
                var ff = (cls.match(/\bff[0-9a-f]+\b/) || ['_'])[0];
                var tmp = new DOMParser().parseFromString(s.getAttribute('data-orig-html') || '', 'text/html');
                var n = ((tmp.body && tmp.body.textContent) || '').length;
                ffWeight[ff] = (ffWeight[ff] || 0) + n;
                if (!ffSpan[ff] && !s.hasAttribute('data-para-absorbed')) ffSpan[ff] = s;
            });
            var bestFf = Object.keys(ffWeight).sort(function (a, b) { return ffWeight[b] - ffWeight[a]; })[0];
            var fontSpan = ffSpan[bestFf] || slots[0];
            var ctx = rtCtx();
            var tokens = rtTokenize(translatedText);
            var fontPx = parseFloat(getComputedStyle(fontSpan).fontSize) || 16;
            ctx.font = rtFontFor(fontSpan, null);
            // Embedded fonts load lazily and document.fonts.check() is not
            // reliable for them: every laid-out paragraph is recorded and laid
            // out again whenever a font finishes loading (see rtFontsSettled).
            window.__rtParas = window.__rtParas || {};
            window.__rtParas[paraId] = translatedText;
            var spaceW = ctx.measureText(' ').width;
            var gap = Math.max(spaceW, 0.25 * fontPx);
            tokens.forEach(function (tok) {
                tok.w = 0;
                tok.parts.forEach(function (p) {
                    ctx.font = rtFontFor(fontSpan, p.st);
                    p.w = ctx.measureText(p.t).width;
                    tok.w += p.w;
                });
            });

            // Largest uniform compression c (<= 1) letting the words fit in the slots
            function layout(c) {
                var lines = [], idx = 0;
                for (var s = 0; s < slots.length; s++) {
                    var cap = (paraRight - geo[s].left) / (sxBase * c) * 0.995;
                    var line = { tokens: [], width: 0, cap: cap };
                    while (idx < tokens.length) {
                        var tok = tokens[idx];
                        var add = (line.tokens.length && tok.space ? gap : 0) + tok.w;
                        if (line.tokens.length && line.width + add > cap) break;
                        line.tokens.push(tok);
                        line.width += add;
                        idx++;
                    }
                    lines.push(line);
                }
                return { lines: lines, rest: tokens.slice(idx) };
            }
            var c = 1.0, plan = layout(c);
            while (plan.rest.length && c > 0.6) {
                c = Math.round((c - 0.02) * 100) / 100;
                plan = layout(c);
            }
            if (plan.rest.length) {      // still too long: keep every word, last line overflows
                var lastLine = plan.lines[plan.lines.length - 1];
                lastLine.tokens = lastLine.tokens.concat(plan.rest);
            }
            var lastUsed = -1;
            plan.lines.forEach(function (l, k) { if (l.tokens.length) lastUsed = k; });

            var commonFfs = bestFf && bestFf !== '_' ? bestFf : null;
            // Shrink proportionally (like a smaller font) rather than squeezing
            // glyphs horizontally; below 0.82 the extra reduction is horizontal only.
            var cy = Math.max(c, 0.82);
            slots.forEach(function (span, s) {
                var divT = span.closest('div.t');
                var line = plan.lines[s];
                if (!span.hasAttribute('data-orig-class')) span.setAttribute('data-orig-class', span.className);
                if (commonFfs) {
                    span.className = span.className.replace(/\bff[0-9a-f]+\b/g, '').trim() + ' ' + commonFfs;
                }
                rtRenderTokens(span, line.tokens);
                span.classList.add('translated');
                span.classList.remove('shimmer-line');
                var ws = gap - spaceW;
                var gaps = 0;
                line.tokens.forEach(function (t, k) { if (k > 0 && t.space) gaps++; });
                if (justified && s < lastUsed && gaps > 0) {
                    var extra = (line.cap - line.width) / gaps;
                    if (extra > 0 && extra < 1.6 * fontPx) ws += extra;
                }
                span.style.setProperty('word-spacing', ws + 'px', 'important');
                span.style.setProperty('letter-spacing', 'normal', 'important');
                divT.style.transform = rtMatrix(divT, (sxBase * c), (geo[s].sy * cy));
                divT.removeAttribute('data-fit');
                // Safety: never spill past the paragraph's right edge
                var shown = divT.scrollWidth * sxBase * c;
                var allowed = paraRight - geo[s].left;
                if (shown > allowed * 1.01 && shown > 0) {
                    divT.style.transform = rtMatrix(divT, (sxBase * c * allowed / shown), (geo[s].sy * cy));
                }
            });
            all.forEach(function (span) {
                if (span.hasAttribute('data-para-absorbed')) {
                    while (span.firstChild) span.removeChild(span.firstChild);
                    span.classList.add('translated');
                    span.classList.remove('shimmer-line');
                }
            });
        };

        // Single lines: re-center a translated line that was centered on its page
        // (titles, headings, captions), instead of leaving it flush left.
        function rtRecenterIfCentered(divT, span) {
            var page = divT.closest('.pf');
            if (!page || divT.hasAttribute('data-rot')) return;
            // Only lone lines (titles, headings): never a table row or a line with several cells
            if (divT.querySelectorAll('span[data-trans-id]').length !== 1) return;
            var g = rtCacheGeometry(divT);
            var pageW = page.offsetWidth;
            var origW = g.sw * g.sx;
            var center = g.left + origW / 2;
            if (origW > 0.85 * pageW || Math.abs(center - pageW / 2) > 0.02 * pageW) return;
            // An indented line ending before the right margin is not centered:
            // its two margins inside the text column must be similar too.
            var col = rtColumnBounds(page);
            if (col && !rtCenteredInColumn(g, col, pageW)) return;
            var m = /matrix\(([-\d.e]+)/.exec(divT.style.transform || '');
            var curSx = m ? parseFloat(m[1]) : g.sx;
            var newW = divT.scrollWidth * curSx;
            var leftPx = g.offsetLeft + (origW - newW) / 2;
            // In % of the page box: printing lays pages out in pt (.x3 { left:
            // 282pt } against 275px on screen), and a left in px drew the
            // re-centered title of a printed PDF off to the left.
            var box = divT.offsetParent;
            divT.style.left = (box && box.offsetWidth) ? (100 * leftPx / box.offsetWidth) + '%' : leftPx + 'px';
        }

        // A page that receives text is no longer "waiting": drop its overlay
        // even if the 'preparePage' signal was missed (iframe reload race).
        window.rtRevealPageOf = function(el) {
            var pf = el && el.closest ? el.closest('.pf') : null;
            if (!pf) return;
            var pages = document.querySelectorAll('.pf');
            var idx = Array.prototype.indexOf.call(pages, pf);
            var glass = document.getElementById('glass-overlay-t-' + idx);
            if (glass && glass.style.display !== 'none') glass.style.display = 'none';
        };

        window.applyTranslation = function(transId, translatedText) {
            try {
                window.rtRevealPageOf(document.querySelector('[data-trans-id="' + transId + '"]'));
                // Empty = untranslatable segment (number, formula): keep the original
                if (translatedText === '' || translatedText === null || translatedText === undefined) {
                    var keep = document.querySelector('[data-trans-id="' + transId + '"]');
                    if (keep) keep.classList.remove('shimmer-line');
                    return;
                }
                // A table cell written on two lines, one of them holding other
                // cells too (see pair_split_cells): translated as a whole, the
                // text is split back over both places at the word boundary that
                // best fits their original widths.
                var lead = document.querySelector('[data-trans-id="' + transId + '"][data-cell-next]');
                var cont = lead && document.querySelector('[data-trans-id="' + lead.getAttribute('data-cell-next') + '"]');
                if (lead && cont) {
                    var split = rtSplitCell(lead, cont, String(translatedText));
                    if (!split) {           // unchanged by the translator: both halves stay
                        lead.classList.remove('shimmer-line');
                        cont.classList.remove('shimmer-line');
                        return;
                    }
                    window.applyTranslation(cont.getAttribute('data-trans-id'), split[1]);
                    translatedText = split[0];
                }
                // Unchanged by the translator (author names, affiliations, codes):
                // the original line stays untouched, so its superscripts and
                // exact glyph positions are preserved.
                var srcEls = document.querySelectorAll('[data-trans-id="' + transId + '"], [data-para="' + transId + '"]');
                if (srcEls.length) {
                    var parser = new DOMParser(), src = '';
                    srcEls.forEach(function (e) {
                        var h = e.getAttribute('data-orig-html');
                        src += ' ' + (h !== null ? (parser.parseFromString(h, 'text/html').body.textContent || '') : e.textContent);
                    });
                    var norm = function (t) { return String(t).replace(/<[^>]+>/g, '').replace(/[\s\u00ad-]+/g, ''); };
                    if (norm(src) === norm(translatedText)) {
                        srcEls.forEach(function (e) { e.classList.remove('shimmer-line'); });
                        window.rtRevealPageOf(srcEls[0]);
                        return;
                    }
                }
                if (String(transId).indexOf('p-') === 0) {
                    window.reflowParagraph(transId, translatedText);
                    return;
                }
                // Find the target translation span using its unique routing ID
                var span = document.querySelector('[data-trans-id="' + transId + '"]');
                if (!span) return;
                // A layout line cannot hold line breaks
                translatedText = String(translatedText).replace(/\s*\n\s*/g, ' ');

                // Performance optimization: Skip DOM updates if the translated text is identical to current content
                if (span.textContent.trim() === translatedText.trim()) {
                    span.classList.remove('shimmer-line');
                    return;
                }

                // Locate the closest text block container. pdf2htmlEX wraps lines in 'div.t' wrappers.
                var divT = span.closest('div.t');
                if (!divT) return;

                // Cache original geometric matrix scaling values (scaleX, scaleY)
                var sxOrig = parseFloat(span.getAttribute('data-sx') || '1');
                var syOrig = parseFloat(span.getAttribute('data-sy') || '1');

                // Initialize metrics backup on the first translation pass to prevent multi-pass calculation drift
                if (!divT.hasAttribute('data-orig-sw')) {
                    // Temporarily restore the original scale matrix to measure the true native scrollWidth
                    divT.style.transform = rtMatrix(divT, sxOrig, syOrig);
                    divT.setAttribute('data-orig-sw', divT.scrollWidth);
                    divT.setAttribute('data-sx-orig', sxOrig);
                    divT.setAttribute('data-sy-orig', syOrig);
                }
                rtMaskScan(divT);
                // A lone line ("Within each layer ..., we have" before an equation)
                // may grow into the free room on its right instead of shrinking
                // a longer translation into its original width. Measured once,
                // on the original layout. In a line holding several segments
                // (a table row "1   Equal"), only its LAST segment may grow, up
                // to the next cell: "Importance" no longer shrinks to the width
                // of "Equal" while the cell's second line keeps full size.
                if (!divT.hasAttribute('data-room')) {
                    var segs = divT.querySelectorAll('span[data-trans-id]');
                    var lone = segs.length === 1 || segs[segs.length - 1] === span;
                    divT.setAttribute('data-room', (lone ? rtFreeRoomRight(divT) : 0)
                        + (parseFloat(span.getAttribute('data-glue-room')) || 0));
                }

                // Retrieve cached metric baselines
                var origSW = parseFloat(divT.getAttribute('data-orig-sw'));
                var sx     = parseFloat(divT.getAttribute('data-sx-orig'));
                var sy     = parseFloat(divT.getAttribute('data-sy-orig'));

                // Robust Color Formatting: Transform <color_HEX>...</color_HEX> tags into visual inline spans.
                // Uses [\s\S]*? to handle line breaks, and allows lazy LLM formatting variations (e.g. simplified </color> closure) [1.2.6].
                // SECURITY: the translation is untrusted (LLM output fed by PDF text).
                // It is NEVER parsed as HTML: only <color_HEX> tags are rebuilt via DOM nodes,
                // every other character is inserted as plain text.
                // Table row written as ONE line (cells separated by spacers),
                // sideways or not: each cell keeps its own original width, so the
                // columns stay aligned and only an overflowing cell is compressed.
                // The whole row used to shrink together: every cell got tiny, and
                // a longer site name pushed the numbers after it out of their
                // columns.
                var rowSegs = divT.querySelectorAll('span[data-trans-id]');
                var rowCells = !divT.querySelector('[data-para]') && rowSegs.length > 1;
                if (rowCells && !span.hasAttribute('data-cell-w')) {
                    span.setAttribute('data-cell-w', span.offsetWidth);
                    // The row's last cell may grow into the free room on its
                    // right ("Equal" -> "Importance"), up to the next text.
                    var lastCell = rowSegs[rowSegs.length - 1] === span;
                    span.setAttribute('data-cell-room', (lastCell ? rtFreeRoomRight(divT) : 0)
                        + (parseFloat(span.getAttribute('data-glue-room')) || 0));
                }
                while (span.firstChild) span.removeChild(span.firstChild);
                var colorRe = /<color_([0-9a-fA-F]{6})>([\s\S]*?)<\/color(?:_\w+)?>/g;
                var lastIdx = 0, m;
                while ((m = colorRe.exec(translatedText)) !== null) {
                    if (m.index > lastIdx) {
                        span.appendChild(document.createTextNode(translatedText.slice(lastIdx, m.index)));
                    }
                    var colored = document.createElement('span');
                    colored.style.color = '#' + m[1];
                    colored.textContent = m[2];
                    span.appendChild(colored);
                    lastIdx = colorRe.lastIndex;
                }
                if (lastIdx < translatedText.length) {
                    span.appendChild(document.createTextNode(translatedText.slice(lastIdx)));
                }

                span.classList.add('translated');
                // Unit symbols glued to this cell (glue_symbol_tails) now come
                // with its text: their original glyphs are hidden (opacity, as
                // pdf2htmlEX font classes set visibility:visible on the glyphs).
                document.querySelectorAll('[data-glued="' + transId + '"]').forEach(function (g) {
                    g.style.setProperty('opacity', '0', 'important');
                    g.classList.remove('shimmer-line');
                });

                // Clear skeletal loading animations once real DOM content is injected [1.2.6]
                span.classList.remove('shimmer-line');

                // Word gap of 0.25 em in all, as in reflowed paragraphs: the
                // stylesheet's 0.25 em came on top of the font's own space,
                // so translated titles and footers read "L'attention  est  tout".
                try {
                    var wsCtx = rtCtx();
                    wsCtx.font = rtFontFor(span, null);
                    var wsPx = parseFloat(getComputedStyle(span).fontSize) || 16;
                    var wsExtra = Math.max(0, 0.25 * wsPx - wsCtx.measureText(' ').width);
                    span.style.setProperty('word-spacing', wsExtra + 'px', 'important');
                } catch (wsErr) { /* keep the stylesheet's spacing */ }

                if (rowCells) {
                    span.setAttribute('data-row-cell', '1');
                    rtFitRowCell(span);
                    return;
                }

                // Compute adaptive horizontal scaling to fit the translated text within physical boundaries
                var newSW = divT.scrollWidth;

                if (newSW > 0 && origSW > 0) {
                    var roomSW = (parseFloat(divT.getAttribute('data-room')) || 0) / sx;
                    var newSx = sx * ((origSW + roomSW) / newSW);
                    // Cap horizontal scaling to prevent unnecessary stretching of short text
                    newSx = Math.min(newSx, sx);
                    var ratio = newSx / sx;
                    divT.style.transform = rtMatrix(divT, newSx, (sy * Math.max(ratio, 0.82)));
                    divT.setAttribute('data-fit', String(newSx / sx));
                    // Half of a centered two-line table cell, alone on its
                    // line: centered again on its original middle.
                    if (span.hasAttribute('data-cell-center')) {
                        var cfs = parseFloat(getComputedStyle(span).fontSize) || 0;
                        var shift = (origSW - newSW * ratio) / (2 * ratio);
                        span.style.marginLeft = cfs > 0 ? (shift / cfs) + 'em' : shift + 'px';
                    }
                }
                rtRecenterIfCentered(divT, span);
                var pageEl = divT.closest('.pf');
                if (pageEl) window.scheduleHarmonize(pageEl);
            } catch (e) {
                console.error("Error in applyTranslation:", e);
            }
        };

        // ── PARAGRAPH HARMONIZATION ──
        // Each translated line is fitted to its original width on its own, so a
        // paragraph used to alternate compressed and full-size lines. Lines of
        // the same column/font/matrix share one compression level: lines that
        // need more than the group's 20th-percentile ratio keep their own fit
        // (never overflow); all others are aligned on it.
        window.harmonizePage = function(page) {
            try {
                var groups = {};
                page.querySelectorAll('div.t[data-fit]').forEach(function(d) {
                    var cls = d.className;
                    var key = ((cls.match(/\bx[0-9a-f]+\b/) || [''])[0]) + '|' +
                              ((cls.match(/\bfs[0-9a-f]+\b/) || [''])[0]) + '|' +
                              ((cls.match(/\bm[0-9a-f]+\b/) || [''])[0]);
                    (groups[key] = groups[key] || []).push(d);
                });
                Object.keys(groups).forEach(function(key) {
                    var lines = groups[key];
                    if (lines.length < 3) return;
                    var ratios = lines.map(function(d) { return parseFloat(d.getAttribute('data-fit')); })
                                      .sort(function(a, b) { return a - b; });
                    var target = ratios[Math.floor(0.2 * (ratios.length - 1))];
                    lines.forEach(function(d) {
                        var own = parseFloat(d.getAttribute('data-fit'));
                        var ratio = Math.min(own, target);
                        var sx = parseFloat(d.getAttribute('data-sx-orig'));
                        var sy = parseFloat(d.getAttribute('data-sy-orig'));
                        d.style.transform = rtMatrix(d, (sx * ratio), (sy * Math.max(ratio, 0.82)));
                    });
                });
            } catch (e) { console.error('harmonizePage', e); }
        };

        var harmonizeTimers = new Map();
        window.scheduleHarmonize = function(page) {
            if (harmonizeTimers.has(page)) clearTimeout(harmonizeTimers.get(page));
            harmonizeTimers.set(page, setTimeout(function() {
                harmonizeTimers.delete(page);
                window.harmonizePage(page);
            }, 60));
        };

        window.harmonizeAllPages = function() {
            document.querySelectorAll('.pf').forEach(function(p) { window.harmonizePage(p); });
        };

        window.preparePageForTranslation = function(pageIdx) {
            var pages = document.querySelectorAll('.pf');
            var page = pages[pageIdx];
            if (!page) return;

            // Smoothly fade out and hide the waiting overlay to reveal the underlying page structure [1.2.6]
            var glass = document.getElementById('glass-overlay-t-' + pageIdx);
            if (glass) {
                glass.style.transition = 'opacity 0.3s ease-out';
                glass.style.opacity = '0';
                setTimeout(function() { glass.style.display = 'none'; }, 300);
            }

            // Apply shimmer skeletal loaders to all targeted translation units on this page [1.2.6]
            page.querySelectorAll('span[data-trans-id]').forEach(function(span) {
                span.classList.add('shimmer-line');
            });
        };

        window.resetPageToWaiting = function(pageIdx) {
            var pages = document.querySelectorAll('.pf');
            var page = pages[pageIdx];
            if (!page) return;

            // Remove shimmering animation states to clean up DOM rendering [1.2.6]
            page.querySelectorAll('span[data-trans-id]').forEach(function(span) {
                span.classList.remove('shimmer-line');
            });

            // Reconstruct the waiting overlay if missing, or restore its visibility.
            // This prevents unrendered pages from displaying blank gaps if translation halts midway.
            var glass = document.getElementById('glass-overlay-t-' + pageIdx);
            if (!glass) {
                glass = document.createElement('div');
                glass.id = 'glass-overlay-t-' + pageIdx;
                glass.style.cssText = "position: absolute; top: 5%; left: 5%; width: 90%; height: 90%; background: linear-gradient(135deg, rgba(255,255,255,0.45), rgba(255,255,255,0.15)); backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px); border: 1px solid rgba(255,255,255,0.5); border-radius: 16px; box-shadow: 0 8px 32px rgba(31,38,135,0.25), 0 0 1px rgba(255,255,255,0.5); z-index: 1000; display: flex; justify-content: center; align-items: center; pointer-events: none;";
                
                var inner = document.createElement('div');
                inner.style.cssText = "background: rgba(255,255,255,0.92); padding: 24px 40px; border-radius: 12px; text-align: center; box-shadow: 0 10px 30px rgba(0,0,0,0.15); display: flex; flex-direction: column; align-items: center;";
                
                var loader = document.createElement('div');
                loader.className = 'circular-loader';
                
                var text_p = document.createElement('p');
                text_p.style.cssText = "color:#1e293b; font-size:14px; font-weight:600; margin:0; font-family: sans-serif;";
                text_p.textContent = window.RT_WAITING_TEXT || "Waiting for translation...";
                
                inner.appendChild(loader);
                inner.appendChild(text_p);
                glass.appendChild(inner);
                page.appendChild(glass);
            }
            // The page shows its original text until translated (no overlay)
            glass.style.display = 'none';
        };

        // Secure message bus routing to receive events and updates from parent window contexts
        window.addEventListener('message', function(event) {
            var msg = event.data;
            if (!msg) return;

            if (msg.action === 'applyTranslation') {
                window.applyTranslation(msg.transId, msg.translatedText);
            } else if (msg.action === 'preparePage') {
                window.preparePageForTranslation(msg.pageIdx);
            } else if (msg.action === 'resetPage') {
                window.resetPageToWaiting(msg.pageIdx);
            }
        });



        // ── FEATURE : BILINGUAL HOVER PEEK WITH CTRL KEY (High Performance Event Delegation) ──
        var hoveredSpan = null;

        // Create and append the dynamic tooltip box on document load
        var tooltip = document.createElement('div');
        tooltip.id = 'rt-bilingual-tooltip';
        tooltip.style.cssText = "position: absolute; display: none; background: rgba(15, 23, 42, 0.96); backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px); color: #ffffff; padding: 10px 14px; border-radius: 6px; font-size: 11px; max-width: 420px; box-shadow: 0 10px 15px -3px rgba(0,0,0,0.3); z-index: 5000; border: 1px solid rgba(255,255,255,0.15); line-height: 1.5; pointer-events: none; transition: opacity 0.1s ease; opacity: 0; font-family: 'Segoe UI', -apple-system, sans-serif; white-space: pre-line;";
        document.body.appendChild(tooltip);

        // Shown while Ctrl is held, or always when "Show the original text on
        // hover" is enabled in the settings (window.RT_HOVER_ORIGINAL, set by
        // the app). Only translated text shows a bubble.
        var peekOn = function (e) { return e.ctrlKey || window.RT_HOVER_ORIGINAL === true; };
        var peekTarget = function (el) {
            var span = el && el.closest ? el.closest('span[data-trans-id]') : null;
            if (!span) return null;
            var pid = span.getAttribute('data-para');
            var translated = pid
                ? document.querySelector('[data-para="' + pid + '"].translated, [data-para="' + pid + '"] .translated, [data-para="' + pid + '"][data-rt-reflowed]')
                : (span.classList.contains('translated') ? span : null);
            return (translated || (pid && window.__rtParas && window.__rtParas[pid])) ? span : null;
        };

        document.addEventListener('mouseover', function(e) {
            var span = peekTarget(e.target);
            if (span && peekOn(e)) {
                hoveredSpan = span;
                showTooltip(span);
                positionTooltip(e);
            }
        });

        document.addEventListener('mousemove', function(e) {
            if (hoveredSpan && peekOn(e)) {
                positionTooltip(e);
            } else if (hoveredSpan) {
                hideTooltip();
            }
        });

        document.addEventListener('mouseout', function(e) {
            var span = e.target.closest('span[data-trans-id]');
            if (span && span === hoveredSpan) {
                hideTooltip();
                hoveredSpan = null;
            }
        });

        // Handle situations where the user presses or releases Control while hovering
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Control' && hoveredSpan) {
                showTooltip(hoveredSpan);
            }
        });

        document.addEventListener('keyup', function(e) {
            if (e.key === 'Control' && window.RT_HOVER_ORIGINAL !== true) {
                hideTooltip();
            }
        });

        function showTooltip(span) {
            // A reflowed paragraph shows its WHOLE original text, in line order
            var pid = span.getAttribute('data-para');
            var parts = pid
                ? Array.prototype.slice.call(document.querySelectorAll('[data-para="' + pid + '"]'))
                    .sort(function (a, b) { return (+a.getAttribute('data-para-line') || 0) - (+b.getAttribute('data-para-line') || 0); })
                : [span];
            var parser = new DOMParser();
            // DOMParser documents are inert: no script or onerror handler can run
            var cleanText = parts.map(function (el) {
                var h = el.getAttribute('data-orig-html');
                return h ? ((parser.parseFromString(h, 'text/html').body || {}).textContent || '') : '';
            }).join(' ').replace(/\s+/g, ' ').replace(/(\w)- (\w)/g, '$1$2').trim();

            if (!cleanText) return;

            tooltip.textContent = (window.RT_ORIGINAL_LABEL || "Original") + " : " + cleanText;
            tooltip.style.display = 'block';
            setTimeout(function() { tooltip.style.opacity = '1'; }, 10);
        }

        function positionTooltip(e) {
            // Smoothly position the tooltip near the active mouse pointer
            // Fixed to the viewport; the app zooms <body>, so viewport
            // coordinates are divided by that zoom.
            var z = parseFloat(document.body.style.zoom) || 1;
            tooltip.style.position = 'fixed';
            var x = (e.clientX + 15) / z, y = (e.clientY - 15) / z - tooltip.offsetHeight;
            var maxX = window.innerWidth / z - tooltip.offsetWidth - 8;
            tooltip.style.left = Math.max(4, Math.min(x, maxX)) + 'px';
            tooltip.style.top = (y < 4 ? (e.clientY + 20) / z : y) + 'px';
        }

        function hideTooltip() {
            tooltip.style.opacity = '0';
            tooltip.style.display = 'none';
            hoveredSpan = null;
        }

        // ── ROTATED VIEW (toolbar ↺ ↻) ──
        // The reader may turn the pages with a style #rt-rotate. Every layout
        // computation (page-relative boxes, widths) is made on the unrotated
        // page: the style is switched off for the duration of the call, within
        // the same task, so nothing is painted in between.
        function rtWithoutRotation(fn, self, args) {
            var st = document.getElementById('rt-rotate');
            if (!st || st.disabled || !st.textContent) return fn.apply(self, args);
            st.disabled = true;
            try { return fn.apply(self, args); } finally { st.disabled = false; }
        }
        ['applyTranslation', 'reflowParagraph', 'harmonizePage'].forEach(function (name) {
            var inner = window[name];
            if (typeof inner !== 'function') return;
            window[name] = function () { return rtWithoutRotation(inner, this, arguments); };
        });
    """
    soup.body.append(script_tag)

    # ── 5. SAVE INSTRUMENTED HTML ──
    with open(output_html_path, "w", encoding="utf-8") as f:
        f.write(lxml.html.tostring(soup.getroottree(), encoding="unicode"))

    return original_texts_map, tid_to_page