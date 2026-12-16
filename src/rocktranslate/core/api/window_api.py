"""
RockTranslate — Window controls and the custom title bar (Windows)
Path: src/rocktranslate/core/api/window_api.py

The main window draws its own title bar: the ribbon tabs, the command search
and the minimize / maximize / close buttons share the top row, like Office.

On Windows the window keeps its normal resizable frame (so Snap, Aero Shake,
the taskbar's maximize area and the invisible resize borders all stay native)
and only the system caption is removed, by answering WM_NCCALCSIZE through a
window subclass. Dragging the title bar hands the mouse to the system move
loop, exactly as a real caption does, so the window snaps to the screen
edges. If anything fails, the window simply keeps its classic caption and the
UI hides its own buttons. The preference "classic_titlebar" forces that mode.

On macOS and Linux the system title bar is kept.

License: MIT License
"""

import sys
from typing import Any, Dict, Optional

from loguru import logger

from ..config_manager import config_db

# Win32 messages and codes
_WM_NCCALCSIZE = 0x0083
_WM_NCLBUTTONDOWN = 0x00A1
_WM_SYSCOMMAND = 0x0112
_HTCAPTION = 2
_SC_SIZE = 0xF000
_VK_LBUTTON = 0x01
_SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020   # NOSIZE NOMOVE NOZORDER NOACTIVATE FRAMECHANGED
_SM_CYFRAME, _SM_CXPADDEDBORDER = 33, 92
_SUBCLASS_ID = 0x5254   # "RT"

# Edge -> WMSZ_* code for SC_SIZE
_EDGES = {"left": 1, "right": 2, "top": 3, "top-left": 4, "top-right": 5,
          "bottom": 6, "bottom-left": 7, "bottom-right": 8}


class _WindowsCaption:
    """Removes the system caption of a WinForms window and drives the native move/size loops."""

    def __init__(self, form: Any) -> None:
        import ctypes
        from ctypes import wintypes
        self._ctypes = ctypes
        self.form = form
        self.hwnd = int(form.Handle.ToInt64())
        self.user32 = ctypes.windll.user32
        self.comctl32 = ctypes.windll.comctl32

        u = self.user32
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.IsZoomed.argtypes = [wintypes.HWND]
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]

        self._proc_type = ctypes.WINFUNCTYPE(wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                             wintypes.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
        self.comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, self._proc_type, ctypes.c_size_t, ctypes.c_size_t]
        self.comctl32.SetWindowSubclass.restype = wintypes.BOOL
        self.comctl32.RemoveWindowSubclass.argtypes = [wintypes.HWND, self._proc_type, ctypes.c_size_t]
        self.comctl32.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.comctl32.DefSubclassProc.restype = wintypes.LPARAM

        class NCCALCSIZE_PARAMS(ctypes.Structure):
            _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]

        self._params_ptr = ctypes.POINTER(NCCALCSIZE_PARAMS)
        self._proc = self._proc_type(self._window_proc)     # kept alive on self
        self.installed = False

    # ── Runs on the UI thread ────────────────────────────────────────────────
    def _border(self) -> int:
        """Height of the sizing border at the window's DPI (the part pushed off screen when maximized)."""
        u = self.user32
        try:
            dpi = u.GetDpiForWindow(self.hwnd)
            return u.GetSystemMetricsForDpi(_SM_CYFRAME, dpi) + u.GetSystemMetricsForDpi(_SM_CXPADDEDBORDER, dpi)
        except Exception:
            return u.GetSystemMetrics(_SM_CYFRAME) + u.GetSystemMetrics(_SM_CXPADDEDBORDER)

    def _window_proc(self, hwnd, msg, wparam, lparam, _id, _ref):
        try:
            if msg == _WM_NCCALCSIZE and wparam:
                params = self._ctypes.cast(lparam, self._params_ptr).contents
                top = params.rgrc[0].top
                result = self.comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)
                # Keep the side and bottom borders (native resizing, shadow),
                # drop the caption. Maximized, the frame lies off screen: start
                # the client area at the screen's edge instead.
                params.rgrc[0].top = top + (self._border() if self.user32.IsZoomed(hwnd) else 0)
                return result
        except Exception:     # never let an error escape into the message loop
            pass
        return self.comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)

    def _on_ui(self, fn) -> None:
        from System import Func, Type   # pythonnet, present with the WinForms backend
        self.form.Invoke(Func[Type](fn))

    def install(self) -> bool:
        def do() -> None:
            if self.comctl32.SetWindowSubclass(self.hwnd, self._proc, _SUBCLASS_ID, 0):
                self.installed = True
                self.user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, _SWP_FLAGS)
        self._on_ui(do)
        return self.installed

    def uninstall(self) -> None:
        def do() -> None:
            self.comctl32.RemoveWindowSubclass(self.hwnd, self._proc, _SUBCLASS_ID)
            self.installed = False
            self.user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, _SWP_FLAGS)
        self._on_ui(do)

    def _button_down(self) -> bool:
        return bool(self.user32.GetAsyncKeyState(_VK_LBUTTON) & 0x8000)

    def start_move(self) -> None:
        def do() -> None:
            if not self._button_down():      # the click is already over: no move loop
                return
            from ctypes import wintypes
            pt = wintypes.POINT()
            self.user32.GetCursorPos(self._ctypes.byref(pt))
            self.user32.ReleaseCapture()
            self.user32.PostMessageW(self.hwnd, _WM_NCLBUTTONDOWN, _HTCAPTION,
                                     (pt.y & 0xFFFF) << 16 | (pt.x & 0xFFFF))
        self._on_ui(do)

    def start_size(self, edge: str) -> None:
        code = _EDGES.get(edge)
        if not code:
            return

        def do() -> None:
            if not self._button_down() or self.user32.IsZoomed(self.hwnd):
                return
            self.user32.ReleaseCapture()
            self.user32.PostMessageW(self.hwnd, _WM_SYSCOMMAND, _SC_SIZE + code, 0)
        self._on_ui(do)

    def is_maximized(self) -> bool:
        return bool(self.user32.IsZoomed(self.hwnd))

    def close(self) -> None:
        # Form.Close goes through FormClosing: the usual "quit?" confirmation still shows
        self._on_ui(self.form.Close)


class WindowApiMixin:
    """Minimize / maximize / close / move / resize for the HTML title bar."""

    _caption: Optional[_WindowsCaption] = None

    def _setup_custom_titlebar(self) -> bool:
        """
        Called once the main window exists (Windows only). Returns True when the
        HTML title bar replaces the system caption.
        """
        if sys.platform != "win32" or self._classic_titlebar():
            return False
        form = getattr(getattr(self, "_window", None), "native", None)
        if form is None or not hasattr(form, "Handle"):
            return False
        try:
            caption = _WindowsCaption(form)
            if caption.install():
                self._caption = caption
                logger.info("Custom title bar enabled.")
                return True
        except Exception as e:
            logger.warning(f"Custom title bar unavailable, keeping the system caption: {e}")
        self._caption = None
        return False

    @staticmethod
    def _classic_titlebar() -> bool:
        return bool(config_db.get("SystemConfig", "classic_titlebar", False))

    def get_window_state(self) -> Dict[str, Any]:
        """What the HTML title bar needs: draw its own buttons or not, and the maximized state."""
        caption = self._caption
        return {
            "custom": bool(caption and caption.installed),
            "maximized": bool(caption and caption.is_maximized()),
            "platform": {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux"),
            "classic": self._classic_titlebar(),
        }

    def window_minimize(self) -> None:
        if self._window:
            self._window.minimize()

    def window_toggle_maximize(self) -> Dict[str, Any]:
        if not self._window:
            return self.get_window_state()
        caption = self._caption
        maximized = caption.is_maximized() if caption else bool(getattr(self, "_rt_maximized", False))
        if maximized:
            self._window.restore()
        else:
            self._window.maximize()
        self._rt_maximized = not maximized
        return self.get_window_state()

    def _push_window_state(self) -> None:
        """Tells the title bar (maximize / restore icon)."""
        try:
            import json
            if self._window and getattr(self, "_ui_ready", True):
                self._window.evaluate_js("window.dispatchEvent(new CustomEvent('rt-window-state', { detail: "
                                         + json.dumps(self.get_window_state()) + " }))")
        except Exception:
            pass

    def window_force_close(self) -> None:
        """
        Exposed to the UI: closes the window once the user has answered
        "Save changes?" (saved or discarded), without asking again.
        """
        self._force_close = True
        self._unsaved_changes = False
        if self._window:
            try:
                self._window.confirm_close = False
            except Exception:
                pass
        self.window_close()

    def window_close(self) -> None:
        caption = self._caption
        if caption:
            try:
                caption.close()
                return
            except Exception as e:
                logger.debug(f"Form.Close failed, destroying the window: {e}")
        if self._window:
            self._window.destroy()

    def window_start_drag(self) -> None:
        """Mouse down on the title bar: the system move loop takes over (Snap included)."""
        if self._caption:
            try:
                self._caption.start_move()
            except Exception as e:
                logger.debug(f"Title bar drag failed: {e}")

    def window_start_resize(self, edge: str) -> None:
        """Mouse down on the top edge (the other edges are native)."""
        if self._caption:
            try:
                self._caption.start_size(str(edge))
            except Exception as e:
                logger.debug(f"Window resize failed: {e}")

    def set_classic_titlebar(self, enabled: bool) -> Dict[str, Any]:
        """Preference: system caption instead of the HTML title bar. Applies at once when possible."""
        enabled = bool(enabled)
        config_db.set("SystemConfig", "classic_titlebar", enabled)
        caption = self._caption
        try:
            if enabled and caption and caption.installed:
                caption.uninstall()
                self._caption = None
            elif not enabled and not caption:
                self._setup_custom_titlebar()
        except Exception as e:
            logger.warning(f"Title bar switch failed (applies at the next start): {e}")
        return self.get_window_state()
