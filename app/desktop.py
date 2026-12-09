from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

from app import downloads


class DesktopBridge:
    def __init__(self) -> None:
        self._window = None
        self._save_dialog_lock = threading.Lock()

    def double_click_time_ms(self) -> int:
        if sys.platform == "darwin":
            return _mac_double_click_time()
        if os.name != "nt":
            return _linux_double_click_time()
        return ctypes.windll.user32.GetDoubleClickTime()

    def show_download_history(self) -> dict:
        window = self._window
        form = getattr(window, "native", None) if window is not None else None
        control = getattr(form, "webview", None) if form is not None else None
        if control is None:
            return {"ok": False, "error": "窗口还没准备好"}
        holder: dict[str, str] = {}

        def open_dialog() -> None:
            try:
                control.CoreWebView2.OpenDefaultDownloadDialog()
            except Exception as exc:
                holder["error"] = str(exc) or "打不开下载记录"

        try:
            from System import Action

            if control.InvokeRequired:
                control.Invoke(Action(open_dialog))
            else:
                open_dialog()
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "打不开下载记录"}
        if holder.get("error"):
            return {"ok": False, "error": holder["error"]}
        return {"ok": True}

    def choose_save_path(self, filename: str = "") -> dict:
        if not self._save_dialog_lock.acquire(blocking=False):
            return {"ok": False, "cancelled": True}
        try:
            if os.name != "nt":
                return self._choose_save_path_posix(filename)
            return self._choose_save_path_windows(filename)
        finally:
            self._save_dialog_lock.release()

    def _choose_save_path_windows(self, filename: str) -> dict:
        window = self._window
        form = getattr(window, "native", None) if window is not None else None
        if window is None or form is None:
            return {"ok": False, "error": "窗口还没准备好"}
        from webview import FileDialog

        holder: dict[str, object] = {}

        def ask() -> None:
            try:
                holder["result"] = window.create_file_dialog(
                    FileDialog.SAVE,
                    directory=_initial_save_dir(),
                    save_filename=filename or "download",
                )
            except Exception as exc:
                holder["error"] = str(exc) or "无法选择保存位置"

        try:
            from System import Action

            if form.InvokeRequired:
                form.Invoke(Action(ask))
            else:
                ask()
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "无法选择保存位置"}
        return _save_choice(holder.get("result"), holder.get("error"))

    def _choose_save_path_posix(self, filename: str) -> dict:
        window = self._window
        if window is None:
            return {"ok": False, "error": "窗口还没准备好"}
        from webview import FileDialog

        # pywebview's Cocoa (macOS) and GTK (Linux) backends already dispatch
        # create_file_dialog onto the GUI main loop and block the calling thread
        # on an internal semaphore. Marshalling this call onto the main thread
        # here causes a permanent main-thread deadlock.
        try:
            result = window.create_file_dialog(
                FileDialog.SAVE,
                directory=_initial_save_dir(),
                save_filename=filename or "download",
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "无法选择保存位置"}
        return _save_choice(result, None)


def _initial_save_dir() -> str:
    candidate = downloads.downloads_dir()
    if candidate and os.path.isdir(candidate):
        return candidate
    return str(Path.home())


def _save_choice(result: object, error: object) -> dict:
    if error:
        return {"ok": False, "error": str(error)}
    if not result:
        return {"ok": False, "cancelled": True}
    path = result[0] if isinstance(result, (list, tuple)) else str(result)
    if not path:
        return {"ok": False, "cancelled": True}
    return {"ok": True, "token": downloads.issue(path), "path": path}


def _mac_double_click_time() -> int:
    try:
        result = subprocess.run(
            ["defaults", "read", "-g", "com.apple.mouse.doubleClickThreshold"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        seconds = float((result.stdout or "").strip())
        millis = int(seconds * 1000)
        if 100 <= millis <= 2000:
            return millis
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 500


def _linux_double_click_time() -> int:
    try:
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.peripherals.mouse", "double-click"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        value = int((result.stdout or "").strip())
        if 100 <= value <= 2000:
            return value
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 400
