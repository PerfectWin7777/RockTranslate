"""
RockTranslate — Main Web Application Launcher (Absolute File Server Version)
Path: src/rocktranslate/web_gui.py

Initializes the secure environment, configures file logger rotations,
spins up the local same-origin HTTP assets server with absolute file routing,
subscribes to secure Python-side DOM Drag & Drop events, and launches the primary
pywebview Chromium viewport window.

Author: RockTranslate Contributors
License: MIT License
Version: 1.1.0
"""

import os
import sys
import datetime
import threading
from loguru import logger

# Safe dynamic import check to prevent crash if pywebview was not installed via extras
try:
    import webview
    from webview.dom import DOMEventHandler
except ImportError:
    print(
        "\n❌ Error: The 'pywebview' library is required to launch the Graphical User Interface (GUI).\n"
        "Please install the package with GUI support enabled using your terminal:\n"
        "   pip install \"rocktranslate[gui]\"\n"
    )
    sys.exit(1)


# ── TIKTOKEN PYINSTALLER RUNTIME HOOK ──
if hasattr(sys, "_MEIPASS"):
    try:
        import tiktoken.registry
        import tiktoken_ext.openai_public
        tiktoken.registry.ENCODING_CONSTRUCTORS = dict(
            tiktoken_ext.openai_public.ENCODING_CONSTRUCTORS
        )
    except ImportError:
        pass
# ───────────────────────────────────────

# ── DYNAMIC SYSTEM PATH RESOLUTION ──
current_dir = os.path.dirname(os.path.abspath(__file__))  # src/rocktranslate
src_parent_dir = os.path.dirname(current_dir)             # src

if src_parent_dir not in sys.path:
    sys.path.insert(0, src_parent_dir)
# ────────────────────────────────────

from rocktranslate.core.constants import DEFAULT_ASSETS_DIR
from rocktranslate.core.web_api import RockTranslateAPI
from rocktranslate.core.config_manager import config_db
from rocktranslate.core.local_server import (
    SESSION_TOKEN, allow_directory, find_free_port, start_local_server
)


def main() -> None:
    # Release check of this very build, without a window (see selftest.py)
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        from rocktranslate.selftest import run
        sys.exit(run(sys.argv[2:]))

    # Accurately record the Splash Screen startup time
    start_time = datetime.datetime.now()

    # "Open with RockTranslate" / double-click on a PDF: if the app is already
    # running, the file opens in that window and this launch stops here.
    from rocktranslate.core.single_instance import documents_from_argv, hand_off, serve
    startup_documents = documents_from_argv(sys.argv[1:])
    if hand_off(startup_documents):
        print("RockTranslate is already running: document sent to the open window.")
        return

    try:
        if hasattr(sys, "_MEIPASS"):
            if os.name == "nt":
                app_data_dir = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
                log_dir = os.path.join(app_data_dir, "RockTranslate", "logs")
            else:
                log_dir = os.path.expanduser("~/.config/rocktranslate/logs")
        else:
            log_dir = os.path.join(current_dir, "logs")
            
        os.makedirs(log_dir, exist_ok=True)
        logger.add(
            os.path.join(log_dir, "app.log"),
            rotation="10 MB",
            retention="5 days",
            level="INFO",
            encoding="utf-8"
        )
    except Exception as e:
        print(f"Failed to initialize file logger: {e}")

    logger.info("Initializing RockTranslate Web UI lifecycle...")

    port = find_free_port()
    # Only the workspace cache (and documents explicitly opened) can be streamed
    allow_directory(str(config_db.get_cache_dir()))
    server_ready = threading.Event()
    server_thread = threading.Thread(
        target=start_local_server, 
        args=(port, DEFAULT_ASSETS_DIR, server_ready), 
        daemon=True
    )
    server_thread.start()
    server_ready.wait(timeout=5)

    api = RockTranslateAPI()
    api._ui_ready = False   # UI messages are dropped until the main window has loaded

    # Robust coordinate calculation for perfect Splash Screen centering
    splash_width, splash_height = 850, 520
    splash_x, splash_y = None, None
    try:
        screens = webview.screens
        if screens:
            primary = screens[0]
            splash_x = (primary.width - splash_width) // 2
            splash_y = (primary.height - splash_height) // 2
    except Exception:
        pass

    # 1. Create a lightweight, frameless splash screen window
    splash = webview.create_window(
        title="RockTranslate Loading",
        url=f"http://127.0.0.1:{port}/ui/splash.html",
        width=splash_width,
        height=splash_height,
        x=splash_x,
        y=splash_y,
        frameless=True,
        easy_drag=True,
        background_color='#f7fafc'
    )

    # 2. Create the main workspace window (hidden on load)
    window = webview.create_window(
        title="RockTranslate",
        url=f"http://127.0.0.1:{port}/ui/index.html?t={SESSION_TOKEN}",
        width=1440,
        height=900,
        min_size=(1024, 768),
        js_api=api,
        confirm_close=True, # Option C : Native anti-crash closing prompt
        hidden=True         # Keep invisible until index.html is fully compiled
    )

    api._window = window

    # Option C : Silently execute cleanup operations upon complete app termination
    def on_window_closed() -> None:
        try:
            logger.info("Window closed natively. Initiating silent workspace cache cleanup...")
            api.close_document()
        except Exception as e:
            logger.error(f"Error during post-close cache cleanup: {e}")

    window.events.closed += on_window_closed

    # Unsaved annotations: the interface asks "Save changes?" (Save / Don't
    # save / Cancel) and closes the window itself once answered.
    def on_window_closing():
        if getattr(api, "_unsaved_changes", False) and not getattr(api, "_force_close", False):
            def ask() -> None:
                try:
                    window.evaluate_js("window.dispatchEvent(new CustomEvent('confirm-leave', "
                                       "{ detail: { action: 'quit' } }))")
                except Exception as e:
                    logger.error(f"Could not ask about unsaved changes: {e}")
            # Off the closing handler: evaluate_js waits on the UI thread
            threading.Thread(target=ask, daemon=True).start()
            return False
        return True

    window.events.closing += on_window_closing

    # 3. Double-layer transition: Close splash and reveal main window upon completion
    def on_window_loaded() -> None:
        api._ui_ready = True
        # Calculate elapsed time since program startup
        elapsed = (datetime.datetime.now() - start_time).total_seconds()
        # Keep the splash visible just long enough to avoid a flash (min 0.1s)
        remaining_delay = max(0.1, 0.6 - elapsed)
        
        def reveal_main_window():
            try:
                # Windows: the HTML title bar (ribbon tabs + window buttons)
                # replaces the system caption; any failure keeps the caption.
                try:
                    api._setup_custom_titlebar()
                except Exception as e:
                    logger.warning(f"Custom title bar skipped: {e}")
                splash.destroy()
                window.show()
                window.maximize()
                api._push_window_state()
                logger.info("Workspace viewport successfully rendered. Splash screen closed.")
            except Exception as e:
                logger.error(f"Error transferring focus from splash screen: {e}")

        # Timer non bloquant s'exécutant sur le thread d'interface
        threading.Timer(remaining_delay, reveal_main_window).start()

        # Drag & drop handlers need a STARTED main window (its DOM is reached
        # through evaluate_js): binding them at webview.start() time, while the
        # window was still hidden behind the splash, raised "Main window failed
        # to start" and left drag & drop disabled.
        threading.Thread(target=bind_native_events_safely, name="rocktranslate-dnd", daemon=True).start()

        # Exact line geometry (paragraph reflow) needs chrome-headless-shell:
        # fetched once in the background so it is ready for the next documents.
        def ensure_measuring_engine() -> None:
            try:
                from rocktranslate.core.downloader import (
                    check_and_download_headless_shell, find_downloaded_headless_shell)
                if not find_downloaded_headless_shell():
                    logger.info("Fetching chrome-headless-shell in the background (exact layout measurement)...")
                    check_and_download_headless_shell()
            except Exception as e:
                logger.warning(f"Background chrome-headless-shell download failed: {e}")

        threading.Thread(target=ensure_measuring_engine, name="rocktranslate-engine-fetch", daemon=True).start()

        # litellm is imported lazily (about 2 s) so the window shows at once;
        # warm it now in the background so the first request does not wait.
        def warm_llm_library() -> None:
            try:
                from rocktranslate.core.llm_client import litellm
                litellm.available()
            except Exception as e:
                logger.debug(f"litellm warm-up skipped: {e}")

        threading.Thread(target=warm_llm_library, name="rocktranslate-llm-warmup", daemon=True).start()

    window.events.loaded += on_window_loaded

    # Maximize / restore icon of the HTML title bar
    for _evt in ("maximized", "restored", "minimized"):
        _event = getattr(window.events, _evt, None)
        if _event is not None:
            _event += lambda *_a: api._push_window_state()

    # Documents given on the command line, then those sent by later launches
    def open_documents(documents) -> None:
        for doc in documents:
            if doc.lower().startswith(("http://", "https://")):
                api.open_pdf_url(doc)
            else:
                api.extract_pdf(doc)
        try:
            window.restore()
            window.show()
        except Exception:
            pass

    instance_started = threading.Event()

    def on_ui_ready_open() -> None:
        if instance_started.is_set():      # 'loaded' fires again on a UI reload
            return
        instance_started.set()
        serve(open_documents)
        if startup_documents:
            # Leave the UI a moment to bind its bridge before the first document
            threading.Timer(1.8, open_documents, args=(startup_documents,)).start()

    window.events.loaded += on_ui_ready_open

    dnd_bound = threading.Event()

    def bind_native_events_safely() -> None:
        if dnd_bound.is_set():
            return
        for attempt in range(5):
            try:
                bind_native_events(window)
                dnd_bound.set()
                logger.info("Drag & drop handlers bound to the main window.")
                return
            except Exception as e:
                logger.warning(f"Drag & drop binding not ready yet (attempt {attempt + 1}/5): {e}")
                threading.Event().wait(1.0)
        logger.error("Drag & drop could not be enabled; use File > Open instead.")

    # Callback to register native Python-side event handlers on Webview DOM
    def bind_native_events(window):

        def on_drag(e):
            pass # No-op, simply used to prevent default browser page opening behaviors
            
        def on_drop(e):
            files = e.get('dataTransfer', {}).get('files', [])
            if files and len(files) > 0:
                file_path = files[0].get('pywebviewFullPath')
                if file_path and file_path.lower().endswith('.pdf'):
                    # Start extraction natively with the verified absolute system path
                    api.extract_pdf(file_path)

        # Intercept HTML5 drag and drop events directly in Python to bypass JS security sandboxes
        window.dom.document.events.dragenter += DOMEventHandler(on_drag, prevent_default=True, stop_propagation=True)
        window.dom.document.events.dragover += DOMEventHandler(on_drag, prevent_default=True, stop_propagation=True, debounce=500)
        window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)

    
    try:
        logger.info("Launching pywebview main loop...")
        # Start application on splash, with the main window context passed as master loop
        # Persistent WebView profile: no temp profile left behind at exit
        # ("Failed to delete user data folder") and UI preferences survive restarts.
        webview_profile = str(config_db.config_dir / "webview")
        os.makedirs(webview_profile, exist_ok=True)
        webview.start(
            debug=not hasattr(sys, "_MEIPASS"),
            private_mode=False,
            storage_path=webview_profile,
        )
    except Exception as e:
        import traceback
        error_info = traceback.format_exc()
        logger.critical(f"Unhandled critical exception in webview loop: {e}")
        
        crash_file_path = os.path.join(os.path.expanduser("~"), "Desktop", "rocktranslate_crash_report.txt")
        try:
            with open(crash_file_path, "w", encoding="utf-8") as f:
                f.write("=== ROCKTRANSLATE EMERGENCY CRASH REPORT ===\n")
                f.write(f"Date: {datetime.datetime.now()}\n\n")
                f.write(error_info)
        except Exception:
            with open("rocktranslate_crash_report.txt", "w", encoding="utf-8") as f:
                f.write(error_info)
        sys.exit(1)


if __name__ == "__main__":
    main()