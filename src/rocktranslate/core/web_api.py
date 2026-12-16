"""
RockTranslate — Unified pywebview Desktop Host API Bridge
Path: src/rocktranslate/core/web_api.py

Aggregates modular mixin classes (History, Config, and Translation)
to expose unified endpoints to the Web UI context.

Author: RockTranslate Contributors
License: MIT License
Version: 1.0.1
"""

import webview
from typing import Optional
import webbrowser
from loguru import logger
from .config_manager import config_db

# Import our decoupled mixins from the api package folder
from .api import (HistoryApiMixin, ConfigApiMixin, TranslationApiMixin, PreferencesApiMixin, ReaderApiMixin,
                  WindowApiMixin, ToolsApiMixin, OcrApiMixin)


class RockTranslateAPI(HistoryApiMixin, ConfigApiMixin, PreferencesApiMixin, ReaderApiMixin, TranslationApiMixin,
                       WindowApiMixin, ToolsApiMixin, OcrApiMixin):
    """
    Main host API bridge communicating with JavaScript.
    Inherits methods and attributes from history, configuration, and translation components.
    """
    def __init__(self) -> None:
        super().__init__()
        
        # Private window reference to prevent WebView2 recursive serialization loops
        self._window: Optional[webview.Window] = None

        # Automatically start background LiteLLM model catalog sync at startup
        try:
            self.start_background_model_sync()
        except Exception as e:
            logger.warning(f"Failed to start background model sync: {e}")

    # ── APPEARANCE ──
    def get_ui_theme(self) -> str:
        """Saved appearance: 'light', 'dark' or 'system'."""
        mode = str(config_db.get("SystemConfig", "ui_theme", "system") or "system")
        return mode if mode in ("light", "dark", "system") else "system"

    def save_ui_theme(self, mode: str) -> bool:
        if mode not in ("light", "dark", "system"):
            return False
        config_db.set("SystemConfig", "ui_theme", mode)
        return True

    # ── EXPOSED TRANSLATION ENDPOINTS ──
    def start_translation(self) -> None:
        """Starts a full translation run on the active document."""
        self.start_full_translation()

    def translate_pages(self, range_str: str) -> None:
        """Starts a range translation run on selected pages."""
        self.start_range_translation(range_str)

    def cancel_translation(self) -> None:
        """Stops the active translation background thread."""
        self.stop_translation()

    def reset_translation_state(self, range_str: Optional[str] = None) -> None:
        """Clears translation memory and restores original document DOM for specified range."""
        self.reset_translation_range(range_str, forget_saved=True)
    
    def is_range_translated(self, range_str: Optional[str]) -> bool:
        """Exposed endpoint to check if any of the target range pages are already translated."""
        return super().is_range_translated(range_str)
    
    def open_external_link(self, url: str) -> None:
        """
        Safely opens an external hyperlink inside the host machine's 
        default native web browser, protecting the workspace session.
        """
        try:
            logger.info(f"Opening external link in system browser: {url}")
            webbrowser.open(url)
        except Exception as e:
            logger.error(f"Failed to open external link: {e}")

    # ── EXPOSED WINDOW MANAGEMENT ENDPOINTS ──
    def toggle_fullscreen(self) -> None:
        """
        Bascule l'état d'affichage de l'application en mode plein écran 
        ou en affichage fenêtré standard.
        """
        if self._window:
            self._window.toggle_fullscreen()

    def quit_application(self) -> None:
        """
        Ferme proprement l'application de bureau et libère toutes les ressources.
        L'interface a déjà demandé confirmation (et « Enregistrer les modifications ? »).
        """
        self._force_close = True
        if self._window:
            self._window.destroy()

    
    def close_document(self) -> None:
        """Exposed endpoint to close the active document and run cache cleanup."""
        super().close_document()
    
   