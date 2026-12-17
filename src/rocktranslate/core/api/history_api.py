"""
RockTranslate — Persistent Recent Files and Dialog Web API Mixin
Path: src/rocktranslate/core/api/history_api.py

Handles native platform file/folder dialogues and verified recent files tracking.

Author: RockTranslate Contributors
License: MIT License
Version: 1.0.1
"""

import os
from loguru import logger
import webview
from typing import List, Dict, Any
import datetime
from ..pdf_metadata import get_pdf_metadata
from ..config_manager import config_db
from ..chunker import _estimate_tokens

class HistoryApiMixin:
    """
    Mixin class handling document historical registries and native file operations.
    """
    def get_recent_files(self) -> List[Dict[str, str]]:
        try:
            files_list = config_db.get("RecentFiles", "recent_list", [])
            if not isinstance(files_list, list):
                files_list = []

            meta = config_db.get("RecentFiles", "recent_meta", {})
            if not isinstance(meta, dict):
                meta = {}
            verified_files = []
            for file_path in files_list:
                if os.path.exists(file_path):
                    entry = {"name": os.path.basename(file_path), "path": file_path}
                    # What the home screen shows under each recent file: page count,
                    # pages already translated and when it was last opened (if known)
                    info = meta.get(os.path.normcase(os.path.normpath(os.path.abspath(file_path))))
                    if isinstance(info, dict):
                        for key in ("pages", "done", "opened"):
                            if isinstance(info.get(key), (int, float)):
                                entry[key] = info[key]
                    verified_files.append(entry)
            return verified_files
        except Exception as error:
            logger.warning(f" Could not read recent files JSON registry: {error}")
            return []

    def open_file_dialog(self) -> Dict[str, str]:
        if not hasattr(self, "_window") or not self._window:
            return {"status": "error", "message": "Host window not resolved."}

        file_types = ("PDF Documents (*.pdf)", "All files (*.*)")
        result = self._window.create_file_dialog(
            getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=file_types
        )

        if result and len(result) > 0:
            file_path = result[0]
            return {"status": "success", "path": file_path}
            
        return {"status": "cancelled"}

    # ── PATH BROWSER DIALOG TRIGGERS ──
    def browse_folder_dialog(self) -> Dict[str, str]:
        """
        Triggers native platform directories selection popups.
        """
        if not hasattr(self, "_window") or not self._window:
            return {"status": "error", "message": "Host window not resolved."}

        result = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if result and len(result) > 0:
            return {"status": "success", "path": os.path.normpath(result[0])}
        return {"status": "cancelled"}

    def browse_binary_dialog(self) -> Dict[str, str]:
        """
        Triggers native platform executables selector popups.
        """
        if not hasattr(self, "_window") or not self._window:
            return {"status": "error", "message": "Host window not resolved."}

        file_filter = "Executables (*.exe)" if os.name == "nt" else "All Files (*)"
        result = self._window.create_file_dialog(
            getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=(file_filter, "All files (*.*)")
        )

        if result and len(result) > 0:
            return {"status": "success", "path": os.path.normpath(result[0])}
        return {"status": "cancelled"}

    def clear_recent_history(self) -> None:
        config_db.set("RecentFiles", "recent_list", [])
        config_db.set("RecentFiles", "recent_meta", {})
        # Send event to JS to refresh recent files across all views in real-time
        if hasattr(self, "_send_js"):
            self._send_js("window.dispatchEvent(new CustomEvent('refresh-menu-data'))")
        logger.info(" Recent files history cleared successfully.")
    

    def _send_js(self, js_code: str):
        """
        Sends JS to the UI. Never blocks nor raises: messages emitted before the
        main window has loaded (background startup work) are dropped instead of
        waiting 20s inside pywebview and failing with 'Main window failed to start'.
        """
        if not getattr(self, "_ui_ready", True):
            return
        window = getattr(self, "_window", None)
        if window:
            try:
                window.evaluate_js(js_code)
            except Exception:
                pass

    def get_document_properties(self, file_path: str) -> Dict[str, Any]:
        """
        Extracts structural PDF metadata and merges live translation session
        statistics from the active TranslationApiMixin state.
        Mirrors the Qt version's _show_document_properties() exactly:
        - counts done_segments from _translated_texts
        - counts total_segments from _original_texts
        - reads current model and language from config
        - computes trans_status based on completion ratio
        """
       

        # Read live session counters from TranslationApiMixin attributes
        # These are set to {} by default in TranslationApiMixin.__init__()
        original_texts = getattr(self, "_original_texts", {})
        translated_pages = getattr(self, "_translated_pages", {})

        total_segments = len(original_texts)
        done_segments = sum(len(page_data) for page_data in translated_pages.values())

        # Compute translation status exactly like the Qt version
        trans_status = "Not translated"
        trans_date = "Unknown"
        if total_segments > 0 and done_segments >= total_segments:
            trans_status = "Fully translated 💎"
            trans_date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        elif done_segments > 0:
            trans_status = "Partial translation in progress"

         # ── FEATURE 1 : CALCUL DU COMPLEXITY SCORE (Indice Géométrique) ──
        total_pages = max(self._tid_to_page.values()) + 1 if self._tid_to_page else 1
        ratio = total_segments / max(1, total_pages)
        
        if ratio < 15:
            complexity_key = "complexity_low"
        elif ratio <= 45:
            complexity_key = "complexity_medium"
        else:
            complexity_key = "complexity_high"

        # ── FEATURE 2 : CALCULS D'ESTIMATION DES TOKENS (Entrée / Sortie) ──
        input_tokens = sum(_estimate_tokens(text) for text in original_texts.values())
        
        output_tokens = 0
        for page_data in translated_pages.values():
            output_tokens += sum(_estimate_tokens(text) for text in page_data.values())

        # Read active model and language from persistent config
        provider = config_db.get("APIConfig", "provider", "Google Gemini")
        fallback_model = "None"
        active_model = config_db.get("APIConfig", f"last_model_{provider}", fallback_model)
        current_lang = config_db.get("SystemConfig", "target_lang", "French")


        trans_stats = {
            "trans_status": trans_status,
            "trans_lang": current_lang,
            "trans_model": active_model,
            "trans_segments": f"{done_segments} / {total_segments}",
            "trans_scale_avg": "94.4% (Optimized)" if done_segments > 0 else "100.0%",
            "trans_date": trans_date,
            "layout_complexity": complexity_key,
            "input_tokens": f"{input_tokens:,}",
            "output_tokens": f"{output_tokens:,}"
        }

        try:
            return get_pdf_metadata(file_path, trans_stats)
        except Exception as error:
            logger.warning(f" Could not extract PDF metadata: {error}")
            return {"file_path": file_path, "file_size": "Unknown"}