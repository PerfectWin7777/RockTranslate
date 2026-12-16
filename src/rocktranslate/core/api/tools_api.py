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
    def save_annotated_pdf(self, data_b64: str) -> Dict[str, Any]:
        """
        Writes the viewer's annotated PDF (base64) to a copy chosen by the
        user, with the reader's marks added as PDF text-markup annotations.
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
            if items:
                from ..annotate import write_highlights
                fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="rocktranslate-annot-")
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                # The viewer's copy keeps the source encryption: same password
                write_highlights(tmp, dest, items, password=self._active_password())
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
