"""
RockTranslate — Document tools exposed to the 2.09 ribbon
Path: src/rocktranslate/core/api/tools_api.py

- save_annotated_pdf: the PDF bytes PDF.js produced with its annotations
  (text boxes, pen, signatures, images, filled form fields), with the
  reader's highlights / underlines / strike-outs merged in, written to a
  copy chosen in a save dialog (the source PDF is never modified).
- export_structure: the local extractor (no LLM, no key) from the GUI:
  JSON + Markdown, tables as CSV, figures as PNG, RAG chunks.

Author: RockTranslate Contributors
License: MIT License
"""

import base64
import csv
import json
import os
import tempfile
import threading
from typing import Any, Dict, Optional

from loguru import logger

try:
    import webview
except ImportError:  # pragma: no cover - the GUI always has it
    webview = None  # type: ignore

# Largest PDF accepted from the viewer (base64 crosses the JS bridge)
MAX_ANNOTATED_BYTES = 300 * 1024 * 1024
MAX_SHAPES = 5000
MAX_SHAPES_JSON = 4 * 1024 * 1024


def _parse_shapes(shapes_json: Any) -> list:
    """The viewer's shapes (JSON list of dicts); anything else gives no shape."""
    if not shapes_json or not isinstance(shapes_json, str) or len(shapes_json) > MAX_SHAPES_JSON:
        return []
    try:
        shapes = json.loads(shapes_json)
    except ValueError:
        return []
    if not isinstance(shapes, list):
        return []
    return [s for s in shapes[:MAX_SHAPES] if isinstance(s, dict)]

STRUCTURE_KINDS = ("json_md", "tables", "figures", "chunks")


class ToolsApiMixin:
    """Ribbon document tools (annotated copy, structured extraction)."""

    # ── helpers ──────────────────────────────────────────────────────────────
    def _save_dialog(self, filename: str, types: tuple) -> Optional[str]:
        if not getattr(self, "_window", None) or webview is None:
            return None
        dest = self._window.create_file_dialog(
            getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG,
            save_filename=filename, file_types=types)
        if not dest:
            return None
        return dest[0] if isinstance(dest, (list, tuple)) else dest

    def _folder_dialog(self) -> Optional[str]:
        if not getattr(self, "_window", None) or webview is None:
            return None
        dest = self._window.create_file_dialog(
            getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG)
        if not dest:
            return None
        return dest[0] if isinstance(dest, (list, tuple)) else dest

    def _active_password(self) -> Optional[str]:
        pdf = getattr(self, "_active_pdf_path", None)
        if not pdf:
            return None
        return (getattr(self, "_pdf_passwords", {}) or {}).get(os.path.abspath(pdf))

    def _busy(self, on: bool) -> None:
        self._send_js("window.dispatchEvent(new CustomEvent('app-busy', { detail: { on: %s } }))"
                      % ("true" if on else "false"))

    # ── annotated copy ───────────────────────────────────────────────────────
    def save_annotated_pdf(self, data_b64: str, shapes_json: str = "") -> Dict[str, Any]:
        """
        Writes the viewer's annotated PDF (base64) to a copy chosen by the
        user, with the reader's marks added as PDF text-markup annotations
        and the shapes drawn in the viewer (JSON list, js/shapes.js) as
        /Square, /Circle and /Line annotations.
        """
        pdf = getattr(self, "_active_pdf_path", None)
        if not pdf:
            self._send_toast_i18n("toast_export_no_doc", "warning")
            return {"status": "error"}
        try:
            data = base64.b64decode(data_b64 or "", validate=True)
        except (ValueError, TypeError):
            self._send_toast_i18n("rb_save_failed", "error")
            return {"status": "error"}
        if not data.startswith(b"%PDF") or len(data) > MAX_ANNOTATED_BYTES:
            self._send_toast_i18n("rb_save_failed", "error")
            return {"status": "error"}
        shapes = _parse_shapes(shapes_json)
        stem = os.path.splitext(os.path.basename(pdf))[0]
        dest = self._save_dialog(f"{stem}_annotated.pdf", ("PDF (*.pdf)", "All files (*.*)"))
        if not dest:
            return {"status": "cancelled"}
        if os.path.abspath(dest) == os.path.abspath(pdf):
            self._send_toast_i18n("rd_hl_export_same_file", "error")
            return {"status": "error"}
        items = []
        try:
            items = self._library_read().get("highlights") or []
        except Exception:
            items = []
        tmp = None
        try:
            if items or shapes:
                from ..annotate import write_annotations
                fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="rocktranslate-annot-")
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                # The viewer's copy keeps the source encryption: same password
                write_annotations(tmp, dest, items, shapes, password=self._active_password())
            else:
                with open(dest, "wb") as f:
                    f.write(data)
        except Exception as e:
            logger.warning(f"Annotated copy failed: {e}")
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        self._send_toast_i18n("rb_save_done", "success", variables={"path": dest})
        return {"status": "success", "path": dest}

    # ── structured extraction ────────────────────────────────────────────────
    def export_structure(self, kind: str) -> Dict[str, Any]:
        """
        Runs the local extractor on the open PDF and writes:
          json_md  -> <name>.md + <name>.json (+ <name>_images/ figures)
          tables   -> one CSV per table in a chosen folder
          figures  -> one PNG per captioned figure in a chosen folder
          chunks   -> <name>.chunks.json (RAG-ready passages)
        The extraction runs in a worker thread; the result is a toast.
        """
        pdf = getattr(self, "_active_pdf_path", None)
        if kind not in STRUCTURE_KINDS:
            return {"status": "error"}
        if not pdf:
            self._send_toast_i18n("toast_export_no_doc", "warning")
            return {"status": "error"}
        stem = os.path.splitext(os.path.basename(pdf))[0]
        if kind == "json_md":
            dest = self._save_dialog(f"{stem}.md", ("Markdown (*.md)", "All files (*.*)"))
        elif kind == "chunks":
            dest = self._save_dialog(f"{stem}.chunks.json", ("JSON (*.json)", "All files (*.*)"))
        else:
            dest = self._folder_dialog()
        if not dest:
            return {"status": "cancelled"}
        password = self._active_password()

        def worker() -> None:
            from ...api import extract
            self._busy(True)
            self._send_toast_i18n("rb_extract_running", "info")
            try:
                doc = extract(pdf, password=password, images=kind in ("json_md", "figures"))
                written = 0
                if kind == "json_md":
                    base = os.path.splitext(dest)[0]
                    doc.to_markdown(base + ".md")
                    doc.to_json(base + ".json")
                    written = 2
                    where = base + ".md"
                elif kind == "chunks":
                    chunks = doc.chunks()
                    with open(dest, "w", encoding="utf-8") as f:
                        json.dump([c.to_dict() for c in chunks], f, ensure_ascii=False, indent=2)
                    written = len(chunks)
                    where = dest
                elif kind == "tables":
                    counts: Dict[int, int] = {}
                    for table in doc.tables:
                        rows = table.table or []
                        if not rows:
                            continue
                        counts[table.page] = counts.get(table.page, 0) + 1
                        target = os.path.join(dest, f"{stem}_page{table.page:03d}_table{counts[table.page]}.csv")
                        # utf-8-sig: Excel opens accents correctly
                        with open(target, "w", encoding="utf-8-sig", newline="") as f:
                            csv.writer(f).writerows(rows)
                        written += 1
                    where = dest
                else:
                    written = doc.save_images(os.path.join(dest, f"{stem}_figures"))
                    where = os.path.join(dest, f"{stem}_figures")
                if not written:
                    self._send_toast_i18n("rb_extract_empty", "warning")
                else:
                    self._send_toast_i18n("rb_extract_done", "success", variables={"n": written, "path": where},
                                          duration=7000)
            except Exception as e:
                logger.error(f"Structured export ({kind}) failed: {e}")
                self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            finally:
                self._busy(False)

        threading.Thread(target=worker, name=f"rocktranslate-extract-{kind}", daemon=True).start()
        return {"status": "started"}

    # ── pages: extract, merge ────────────────────────────────────────────────
    def _open_pdf_reader(self, path: str):
        from pypdf import PdfReader
        reader = PdfReader(path)
        if reader.is_encrypted:
            password = (getattr(self, "_pdf_passwords", {}) or {}).get(os.path.abspath(path)) or ""
            if not reader.decrypt(password):
                raise PermissionError(os.path.basename(path))
        return reader

    def extract_pages(self, range_str: str) -> Dict[str, Any]:
        """Copies the chosen pages of the open PDF ("3, 5-8") to a new PDF chosen in a save dialog."""
        pdf = getattr(self, "_active_pdf_path", None)
        if not pdf:
            self._send_toast_i18n("toast_export_no_doc", "warning")
            return {"status": "error"}
        try:
            reader = self._open_pdf_reader(pdf)
        except PermissionError:
            self._send_toast_i18n("rb_pdf_locked", "error", variables={"name": os.path.basename(pdf)})
            return {"status": "error"}
        except Exception as e:
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        indices = self._parse_page_range(str(range_str or ""), len(reader.pages))
        if not indices:
            self._send_toast_i18n("enter_valid_page_range", "warning")
            return {"status": "error"}
        stem = os.path.splitext(os.path.basename(pdf))[0]
        label = "".join(ch for ch in str(range_str) if ch.isdigit() or ch in ",-").replace(",", "_")[:30]
        dest = self._save_dialog(f"{stem}_p{label or 'pages'}.pdf", ("PDF (*.pdf)", "All files (*.*)"))
        if not dest:
            return {"status": "cancelled"}
        if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(os.path.abspath(pdf)):
            self._send_toast_i18n("rd_hl_export_same_file", "error")
            return {"status": "error"}
        try:
            from pypdf import PdfWriter
            writer = PdfWriter()
            for i in indices:
                writer.add_page(reader.pages[i])
            with open(dest, "wb") as f:
                writer.write(f)
        except Exception as e:
            logger.warning(f"Page extraction failed: {e}")
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        self._send_toast_i18n("rb_pages_done", "success", 7000, {"n": len(indices), "path": dest})
        return {"status": "success", "path": dest, "pages": len(indices)}

    def merge_pdfs(self, paths: Any, include_active: bool = False) -> Dict[str, Any]:
        """
        Merges PDFs in the given order (the open PDF first when include_active)
        into a new file chosen in a save dialog. Sources are never modified.
        """
        files = []
        active = getattr(self, "_active_pdf_path", None)
        if include_active and active:
            files.append(os.path.abspath(active))
        for p in paths or []:
            p = os.path.abspath(str(p))
            if p.lower().endswith(".pdf") and os.path.isfile(p) and \
                    os.path.normcase(p) not in {os.path.normcase(f) for f in files}:
                files.append(p)
        if len(files) < 2:
            self._send_toast_i18n("rb_merge_need_two", "warning")
            return {"status": "error"}
        first = os.path.splitext(os.path.basename(files[0]))[0]
        dest = self._save_dialog(f"{first}_merged.pdf", ("PDF (*.pdf)", "All files (*.*)"))
        if not dest:
            return {"status": "cancelled"}
        if os.path.normcase(os.path.abspath(dest)) in {os.path.normcase(f) for f in files}:
            self._send_toast_i18n("rd_hl_export_same_file", "error")
            return {"status": "error"}
        pages = 0
        try:
            from pypdf import PdfWriter
            writer = PdfWriter()
            for path in files:
                reader = self._open_pdf_reader(path)
                writer.append(reader)
                pages += len(reader.pages)
            with open(dest, "wb") as f:
                writer.write(f)
        except PermissionError as e:
            self._send_toast_i18n("rb_pdf_locked", "error", variables={"name": str(e)})
            return {"status": "error"}
        except Exception as e:
            logger.warning(f"Merge failed: {e}")
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        self._send_toast_i18n("rb_merge_done", "success", 7000, {"n": len(files), "pages": pages, "path": dest})
        return {"status": "success", "path": dest, "files": len(files), "pages": pages}

    # ── default PDF reader (Windows) ─────────────────────────────────────────
    def _launch_command(self) -> Optional[str]:
        """Command line that opens a PDF in this RockTranslate (installer, PyInstaller or pip)."""
        import shutil
        import sys
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" "%1"'
        script = shutil.which("rocktranslate-gui")
        if script:
            return f'"{script}" "%1"'
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.isfile(pythonw) else sys.executable
        return f'"{exe}" -m rocktranslate.web_gui "%1"'

    def default_reader_status(self) -> Dict[str, Any]:
        """{supported, is_default}: only Windows lets the user pick the default app from here."""
        if os.name != "nt":
            return {"supported": False, "is_default": False}
        prog_id = ""
        try:
            import winreg
            base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf"
            for sub in ("UserChoiceLatest", "UserChoice"):
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + "\\" + sub) as key:
                        prog_id = str(winreg.QueryValueEx(key, "ProgId")[0] or "")
                        break
                except OSError:
                    continue
        except Exception as e:
            logger.debug(f"Default PDF app unknown: {e}")
        low = prog_id.lower()
        return {"supported": True, "is_default": low == "rocktranslate.pdf" or "rocktranslate" in low}

    def make_default_reader(self) -> Dict[str, Any]:
        """
        Windows only lets the user choose the default PDF app. This registers
        RockTranslate for .pdf for this user (as the installer does, when it is
        missing: pip installs) and opens Settings > Default apps on its page.
        """
        if os.name != "nt":
            return {"status": "unsupported"}
        try:
            import winreg
            cu = winreg.HKEY_CURRENT_USER

            def missing(path: str) -> bool:
                try:
                    with winreg.OpenKey(cu, path) as key:
                        value = str(winreg.QueryValueEx(key, "")[0] or "")
                    exe = value.split('"')[1] if value.startswith('"') else value.split(" ")[0]
                    return not os.path.isfile(exe)
                except (OSError, IndexError):
                    return True

            def put(path: str, name: str, value: str) -> None:
                with winreg.CreateKey(cu, path) as key:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

            command_key = r"Software\Classes\RockTranslate.PDF\shell\open\command"
            if missing(command_key):
                command = self._launch_command()
                put(r"Software\Classes\RockTranslate.PDF", "", "PDF - RockTranslate")
                put(command_key, "", command)
                put(r"Software\Classes\.pdf\OpenWithProgids", "RockTranslate.PDF", "")
            caps = r"Software\RockTranslate\Capabilities"
            put(caps, "ApplicationName", "RockTranslate")
            put(caps, "ApplicationDescription", "PDF reader with translation and AI")
            put(caps + r"\FileAssociations", ".pdf", "RockTranslate.PDF")
            put(r"Software\RegisteredApplications", "RockTranslate", caps)
            try:
                import ctypes
                # SHCNE_ASSOCCHANGED: Explorer reloads the associations
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
            except Exception:
                pass
            os.startfile("ms-settings:defaultapps?registeredAppUser=RockTranslate")  # type: ignore[attr-defined]
        except Exception as e:
            logger.warning(f"Default reader setup failed: {e}")
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        self._send_toast_i18n("rb_default_reader_hint", "info", 9000)
        return {"status": "opened"}

    # ── updates ──────────────────────────────────────────────────────────────
    RELEASES_API = "https://api.github.com/repos/PerfectWin7777/RockTranslate/releases/latest"
    RELEASES_PAGE = "https://github.com/PerfectWin7777/RockTranslate/releases/"

    @staticmethod
    def _version_tuple(text: str):
        import re
        return tuple(int(n) for n in re.findall(r"\d+", str(text or ""))[:4]) or (0,)

    def check_for_updates(self) -> Dict[str, Any]:
        """Latest GitHub release vs this version: {status: latest|available|error, current, latest, url}."""
        import urllib.request
        from ... import __version__
        try:
            request = urllib.request.Request(self.RELEASES_API, headers={
                "Accept": "application/vnd.github+json", "User-Agent": f"RockTranslate/{__version__}"})
            with urllib.request.urlopen(request, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception as e:
            logger.info(f"Update check failed: {e}")
            return {"status": "error", "current": __version__, "error": str(e)[:200]}
        latest = str(data.get("tag_name") or "").lstrip("vV")
        url = str(data.get("html_url") or "")
        if not url.startswith(self.RELEASES_PAGE):
            url = self.RELEASES_PAGE + "latest"
        newer = self._version_tuple(latest) > self._version_tuple(__version__)
        return {"status": "available" if newer else "latest", "current": __version__, "latest": latest, "url": url}
