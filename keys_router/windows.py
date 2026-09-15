"""Native Windows keyboard I/O. No administrator service or third-party hook library."""

import ctypes
from ctypes import wintypes
import os
import sys
import threading
import time
from typing import Callable

from .hotkeys import HotkeyMatcher, Shortcut, Trigger
from .keyboard import KeyInput, KeyStroke, KeyTransition


INPUT_TAG = 0x4B525452  # KRTR; emitted input is also marked injected by Windows.
MODIFIER_KEYS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("type", wintypes.DWORD), ("value", INPUT_UNION)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class WindowsAPI:
    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("Keyboard playback currently requires Windows.")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.HookProc = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        def bind(library, name, arguments, result):
            function = getattr(library, name)
            function.argtypes = arguments
            function.restype = result
            return function

        user = self.user32
        self.SendInput = bind(user, "SendInput", [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int], wintypes.UINT)
        self.GetAsyncKeyState = bind(user, "GetAsyncKeyState", [ctypes.c_int], ctypes.c_short)
        self.GetKeyState = bind(user, "GetKeyState", [ctypes.c_int], ctypes.c_short)
        self.GetForegroundWindow = bind(user, "GetForegroundWindow", [], wintypes.HWND)
        self.GetWindowThreadProcessId = bind(user, "GetWindowThreadProcessId", [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD)
        self.GetKeyboardLayout = bind(user, "GetKeyboardLayout", [wintypes.DWORD], wintypes.HANDLE)
        self.VkKeyScanExW = bind(user, "VkKeyScanExW", [wintypes.WCHAR, wintypes.HANDLE], ctypes.c_short)
        self.MapVirtualKeyExW = bind(user, "MapVirtualKeyExW", [wintypes.UINT, wintypes.UINT, wintypes.HANDLE], wintypes.UINT)
        self.SetWindowsHookExW = bind(user, "SetWindowsHookExW", [ctypes.c_int, self.HookProc, wintypes.HINSTANCE, wintypes.DWORD], wintypes.HHOOK)
        self.CallNextHookEx = bind(user, "CallNextHookEx", [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM], LRESULT)
        self.UnhookWindowsHookEx = bind(user, "UnhookWindowsHookEx", [wintypes.HHOOK], wintypes.BOOL)
        self.GetMessageW = bind(user, "GetMessageW", [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
        self.PeekMessageW = bind(user, "PeekMessageW", [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
        self.PostThreadMessageW = bind(user, "PostThreadMessageW", [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL)
        self.GetCurrentThreadId = bind(self.kernel32, "GetCurrentThreadId", [], wintypes.DWORD)
        self.GetModuleHandleW = bind(self.kernel32, "GetModuleHandleW", [wintypes.LPCWSTR], wintypes.HMODULE)

    def foreground(self) -> tuple[int, int]:
        window = self.GetForegroundWindow()
        process = wintypes.DWORD()
        thread = self.GetWindowThreadProcessId(window, ctypes.byref(process)) if window else 0
        return thread, process.value


class WindowsTransport:
    def __init__(self, api: WindowsAPI, *, blocked_process_id: int | None = None, input_tag: int = INPUT_TAG):
        self.api = api
        self.blocked_process_id = blocked_process_id
        self.input_tag = input_tag
        self._layout = api.GetKeyboardLayout(0)

    def map_characters(self, keys: tuple[KeyInput, ...]) -> tuple[KeyStroke, ...]:
        thread, process = self.api.foreground()
        if process == self.blocked_process_id:
            return ()  # Editing/control clicks must not type notes into our own UI.
        if not thread:
            raise RuntimeError("Focus the target app, then trigger the channel.")
        self._layout = self.api.GetKeyboardLayout(thread)
        caps_lock = bool(self.api.GetKeyState(0x14) & 1)
        result = []
        for char in keys:
            if isinstance(char, KeyStroke):
                # Extended piano notes describe physical keys, not text. Keep
                # Ctrl explicit, independent of Caps Lock/character layout.
                result.append(char)
                continue
            mapped = self.api.VkKeyScanExW(char, self._layout)
            if mapped == -1 or (mapped >> 8) & ~7:
                raise RuntimeError(f"The target keyboard layout cannot emit {char!r}.")
            vk, flags = mapped & 0xFF, (mapped >> 8) & 7
            if char.isascii() and char.isalpha() and caps_lock:
                flags ^= 1
            modifiers = frozenset(key for bit, key in ((1, 0xA0), (2, 0xA2), (4, 0xA4)) if flags & bit)
            result.append(KeyStroke(vk, modifiers))
        return tuple(result)

    def held_modifiers(self) -> frozenset[int]:
        return frozenset(key for key in MODIFIER_KEYS if self.api.GetAsyncKeyState(key) & 0x8000)

    def send(self, transitions: list[KeyTransition]) -> None:
        if not transitions:
            return
        inputs = (INPUT * len(transitions))()
        for item, transition in zip(inputs, transitions):
            scan = self.api.MapVirtualKeyExW(transition.key, 4, self._layout)
            flags = 0 if transition.down else 0x0002  # KEYEVENTF_KEYUP
            if scan:
                flags |= 0x0008  # KEYEVENTF_SCANCODE for game keyboard input.
                if scan & 0xFF00:
                    flags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
            item.type = 1
            item.ki = KEYBDINPUT(0 if scan else transition.key, scan & 0xFF, flags, 0, self.input_tag)
        sent = self.api.SendInput(len(inputs), inputs, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            error = ctypes.get_last_error()
            raise RuntimeError(
                f"Windows accepted {sent}/{len(inputs)} key events (error {error}). "
                "Check that the target app accepts synthetic input and runs at the same privilege level."
            )


class WindowsHotkeys:
    def __init__(self, api: WindowsAPI, on_trigger: Callable[[Trigger, float], None], on_error: Callable[[str], None]):
        self.api = api
        self.on_trigger = on_trigger
        self.on_error = on_error
        self.matcher = HotkeyMatcher()
        self.armed = False
        self._ready = threading.Event()
        self._thread_id = 0
        self._startup_error: Exception | None = None
        self._callback = api.HookProc(self._handle)
        self._hook = None
        self._thread = threading.Thread(target=self._listen, name="keys-router-hotkeys", daemon=True)

    def configure(self, bindings: dict[Shortcut, Trigger], *, armed: bool) -> None:
        self.armed = False
        self.matcher.configure(bindings)
        self.armed = armed

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=3):
            raise RuntimeError("The Windows keyboard hook did not start.")
        if self._startup_error:
            raise self._startup_error

    def _handle(self, code: int, message: int, address: int) -> int:
        if code >= 0 and message in (0x100, 0x101, 0x104, 0x105):
            try:
                event = ctypes.cast(address, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(event.flags & 0x10) or event.dwExtraInfo == INPUT_TAG
                # Do not eat editing keystrokes while this process has focus.
                active = self.armed and self.api.foreground()[1] != os.getpid()
                suppress, triggers = self.matcher.handle(event.vkCode, message in (0x100, 0x104), injected=injected, active=active)
                timestamp = time.monotonic()
                for trigger in triggers:
                    self.on_trigger(trigger, timestamp)  # The app only queues work here.
                if suppress:
                    return 1
            except Exception as error:
                self.on_error(str(error))
        return self.api.CallNextHookEx(self._hook, code, message, address)

    def _listen(self) -> None:
        try:
            self._thread_id = self.api.GetCurrentThreadId()
            message = wintypes.MSG()
            self.api.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # Create the thread message queue.
            self.matcher.seed_physical_keys(frozenset(key for key in range(8, 256)
                                                     if key not in (0x10, 0x11, 0x12)
                                                     and self.api.GetAsyncKeyState(key) & 0x8000))
            self._hook = self.api.SetWindowsHookExW(13, self._callback, self.api.GetModuleHandleW(None), 0)
            if not self._hook:
                raise ctypes.WinError(ctypes.get_last_error())
            self._ready.set()
            while True:
                result = self.api.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
        except Exception as error:
            if not self._ready.is_set():
                self._startup_error = error
            else:
                self.on_error(str(error))
        finally:
            self._ready.set()
            if self._hook:
                self.api.UnhookWindowsHookEx(self._hook)
                self._hook = None

    def close(self) -> None:
        self.armed = False
        if self._thread.is_alive():
            self.api.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            self._thread.join(timeout=2)
