"""
RockTranslate — OCR of scanned pages, exposed to the viewer
Path: src/rocktranslate/core/api/ocr_api.py

The viewer finds the pages with no text (a scan), renders each one to an
image and sends it here; a vision model of the user's own AI provider reads
its lines. Once every page is read, ocr_save writes a copy of the PDF with
an invisible text layer (core/ocr.py) chosen in a save dialog, then opens
it: the copy can be searched, selected and translated like any PDF. The
source PDF is never modified.

Author: RockTranslate Contributors
License: MIT License
"""

import base64
import binascii
import json
import os
from typing import Any, Dict

from loguru import logger

from ..config_manager import config_db

# Largest page image accepted from the viewer (base64 crosses the JS bridge)
MAX_PAGE_IMAGE_BYTES = 25 * 1024 * 1024
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")


class OcrApiMixin:
    """Make scanned pages readable: read with an AI key, write the text layer."""

    def _ocr_keys(self) -> Dict[str, str]:
        keys = config_db.get("APIConfig", "api_keys_by_provider", {})
        if isinstance(keys, str):
            try:
                keys = json.loads(keys)
            except ValueError:
                keys = {}
        return keys if isinstance(keys, dict) else {}

    def ocr_engines(self) -> Dict[str, Any]:
        """
        The engines able to read a page: the AI provider that would be used
        (never its key) and the offline models (downloaded or not, with sizes).
        """
        from .. import ocr_local
        from ..ocr_llm import vision_route
        route = vision_route(self._ocr_keys(), config_db.get("APIConfig", "provider", None))
        try:
            local = ocr_local.status()
        except Exception as e:
            logger.warning(f"Offline OCR status: {e}")
            local = None
        return {"status": "success",
                "ai": {"provider": route[0], "model": route[1]} if route else None,
                "local": local,
                "downloading": getattr(self, "_ocr_download", None) is not None}

    # ── Offline models: plan, download, delete ──────────────────────────────
    def ocr_download_plan(self, size: str) -> Dict[str, Any]:
        """The exact size of what downloading the model `size` brings (runtime included when missing)."""
        from .. import ocr_local
        if size not in ocr_local.SIZES:
            return {"status": "error", "error": "unknown_model"}
        try:
            plan = ocr_local.download_plan(size)
        except Exception as e:
            logger.warning(f"OCR download plan ({size}): {e}")
            return {"status": "error", "error": str(e)[:300]}
        model = sum(f["bytes"] for f in plan["files"] if f["kind"] == "model")
        return {"status": "success", "size": size, "bytes": plan["bytes"], "model_bytes": model,
                "runtime_bytes": plan["bytes"] - model}

    def ocr_download_model(self, size: str) -> Dict[str, Any]:
        """Downloads the model `size` in the background; progress goes to the 'ocr-download' event."""
        import threading
        import time
        from .. import ocr_local
        if size not in ocr_local.SIZES:
            return {"status": "error", "error": "unknown_model"}
        if getattr(self, "_ocr_download", None) is not None:
            return {"status": "error", "error": "busy"}
        cancel = threading.Event()
        self._ocr_download = cancel
        last = [0.0]

        def emit(detail: Dict[str, Any]) -> None:
            self._send_js("window.dispatchEvent(new CustomEvent('ocr-download', { detail: "
                          + json.dumps(detail) + " }))")

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last[0] >= 0.25 or done >= total:
                last[0] = now
                emit({"size": size, "state": "progress", "done": done, "total": total})

        def run() -> None:
            try:
                result = ocr_local.download(size, progress, cancel)
                logger.info(f"Offline OCR model {size} downloaded ({result['bytes']} bytes)")
                emit({"size": size, "state": "done"})
            except InterruptedError:
                emit({"size": size, "state": "cancelled"})
            except Exception as e:
                logger.warning(f"Offline OCR download ({size}) failed: {e}")
                emit({"size": size, "state": "error", "error": str(e)[:300]})
            finally:
                self._ocr_download = None

        threading.Thread(target=run, daemon=True).start()
        return {"status": "started", "size": size}

    def ocr_cancel_download(self) -> Dict[str, Any]:
        cancel = getattr(self, "_ocr_download", None)
        if cancel is not None:
            cancel.set()
        return {"status": "success"}

    def ocr_delete_model(self, size: str) -> Dict[str, Any]:
        from .. import ocr_local
        if size not in ocr_local.SIZES:
            return {"status": "error", "error": "unknown_model"}
        if getattr(self, "_ocr_download", None) is not None:
            return {"status": "error", "error": "busy"}
        return {"status": "success", "deleted": ocr_local.delete_model(size)}

    def ocr_read_page_local(self, page_index: int, gray_b64: str, width: int, height: int,
                            size: str) -> Dict[str, Any]:
        """Reads one page (raw 8-bit grey pixels, base64) with the offline model `size`."""
        from .. import ocr_local
        if size not in ocr_local.SIZES:
            return {"status": "error", "error": "unknown_model"}
        try:
            data = base64.b64decode(str(gray_b64 or ""), validate=True)
        except (binascii.Error, ValueError):
            return {"status": "error", "error": "bad_image"}
        if not data or len(data) > MAX_PAGE_IMAGE_BYTES:
            return {"status": "error", "error": "bad_image"}
        try:
            lines = ocr_local.read_gray(data, int(width), int(height), size)
        except ocr_local.OcrUnavailable:
            return {"status": "error", "error": "model_missing"}
        except ValueError:
            return {"status": "error", "error": "bad_image"}
        except Exception as e:
            logger.warning(f"Offline OCR of page {page_index} failed: {e}")
            return {"status": "error", "error": str(e)[:300]}
        return {"status": "success", "page": int(page_index), "lines": lines,
                "model": f"PP-OCRv6 {size}", "provider": "offline", "cost": 0.0}

    def ocr_read_page(self, page_index: int, image_b64: str, mime: str = "image/png") -> Dict[str, Any]:
        """
        Reads one rendered page with the user's AI key. Returns the lines
        ({"text", "box"} as page fractions), the model and the cost of the call.
        """
        from ..llm_client import LLMClient
        from ..ocr_llm import read_page, vision_route
        mime = mime if mime in IMAGE_TYPES else "image/png"
        try:
            image = base64.b64decode(str(image_b64 or "").split(",")[-1], validate=True)
        except (binascii.Error, ValueError):
            return {"status": "error", "error": "bad_image"}
        if not image or len(image) > MAX_PAGE_IMAGE_BYTES:
            return {"status": "error", "error": "bad_image"}
        route = vision_route(self._ocr_keys(), config_db.get("APIConfig", "provider", None))
        if route is None:
            return {"status": "error", "error": "no_vision_key"}
        provider, model, key = route
        client = LLMClient(model=model, api_key=key, max_retries=2)
        try:
            lines = read_page(image, client, mime)
        except Exception as e:
            logger.warning(f"OCR of page {page_index} failed ({model}): {e}")
            return {"status": "error", "error": str(e)[:300], "model": model}
        return {"status": "success", "page": int(page_index), "lines": lines, "model": model,
                "provider": provider, "cost": client.usage.get("cost_usd", 0.0)}

    def ocr_save(self, pages: Any) -> Dict[str, Any]:
        """
        Writes the read lines ({"<page index>": [lines]}) as an invisible text
        layer in a copy of the open PDF chosen in a save dialog, then opens it.
        """
        from ..ocr import add_text_layer, lines_from_json
        pdf = getattr(self, "_active_pdf_path", None)
        if not pdf:
            self._send_toast_i18n("toast_export_no_doc", "warning")
            return {"status": "error"}
        if isinstance(pages, str):
            try:
                pages = json.loads(pages)
            except ValueError:
                pages = {}
        layer: Dict[int, Any] = {}
        for index, lines in (pages.items() if isinstance(pages, dict) else []):
            try:
                layer[int(index)] = lines_from_json(lines if isinstance(lines, list) else [])
            except (TypeError, ValueError):
                continue
        if not any(layer.values()):
            return {"status": "error", "error": "no_text"}
        stem = os.path.splitext(os.path.basename(pdf))[0]
        dest = self._save_dialog(f"{stem}_ocr.pdf", ("PDF (*.pdf)", "All files (*.*)"))
        if not dest:
            return {"status": "cancelled"}
        if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(os.path.abspath(pdf)):
            self._send_toast_i18n("rd_hl_export_same_file", "error")
            return {"status": "error"}
        try:
            written = add_text_layer(pdf, dest, layer, password=self._active_password())
        except Exception as e:
            logger.warning(f"OCR layer failed: {e}")
            self._send_toast_i18n("rd_error", "error", variables={"error": str(e)[:200]})
            return {"status": "error"}
        logger.info(f"OCR copy written: {dest} ({written} lines on {len(layer)} pages)")
        self._remember_password_for(dest)
        self.extract_pdf(dest)
        return {"status": "success", "path": dest, "lines": written, "pages": len(layer)}

    def _remember_password_for(self, path: str) -> None:
        """The copy keeps the source's encryption: it opens with the same password."""
        password = self._active_password()
        if password:
            passwords = getattr(self, "_pdf_passwords", None)
            if isinstance(passwords, dict):
                passwords[os.path.abspath(path)] = password

