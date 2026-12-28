"""Finds the FM27 window and captures only that window's area of the screen."""
import ctypes
import os
from ctypes import wintypes
from datetime import datetime

import numpy as np

user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
WNDENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class CaptureError(Exception):
    pass


def _exe(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # query name only; no access to game memory
    if not h:
        return ""
    buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    ok = kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    kernel32.CloseHandle(h)
    return buf.value if ok else ""


def find_game():
    """(hwnd, exe path, client rect) of the largest visible fm.exe window."""
    found = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            exe = _exe(hwnd)
            if os.path.basename(exe).lower() == "fm.exe":
                r, pt = wintypes.RECT(), wintypes.POINT(0, 0)
                user32.GetClientRect(hwnd, ctypes.byref(r))
                user32.ClientToScreen(hwnd, ctypes.byref(pt))
                found.append((r.right * r.bottom, hwnd, exe, (pt.x, pt.y, r.right, r.bottom)))
        return True

    user32.EnumWindows(WNDENUM(cb), 0)
    if not found:
        raise CaptureError("Can't find Football Manager. Is it running?")
    _, hwnd, exe, rect = max(found)
    return hwnd, exe, rect


def game_build(exe):
    """Date of the game's main code file, which changes when the game is patched."""
    for f in (os.path.join(os.path.dirname(exe), "GameAssembly.dll"), exe):
        if os.path.exists(f):
            return datetime.fromtimestamp(os.path.getmtime(f)).strftime("%Y-%m-%d")
    return None


def _render(hwnd, w, h, rows=None):
    """rows: only this many from the top, which is far less to copy. Ask Windows for this window's own pixels, so anything covering the game is never captured."""
    gdi = ctypes.windll.gdi32
    for f, res, args in ((user32.GetDC, wintypes.HDC, [wintypes.HWND]),
                         (gdi.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
                         (gdi.CreateCompatibleBitmap, wintypes.HBITMAP, [wintypes.HDC, ctypes.c_int, ctypes.c_int]),
                         (gdi.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
                         (user32.PrintWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
                         (gdi.GetDIBits, ctypes.c_int, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                                        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]),
                         (gdi.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]),
                         (gdi.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
                         (user32.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC])):
        f.restype, f.argtypes = res, args
    rows = rows or h
    dc = user32.GetDC(hwnd)
    mem = gdi.CreateCompatibleDC(dc)
    bmp = gdi.CreateCompatibleBitmap(dc, w, rows)  # Windows leaves out whatever does not fit
    old = gdi.SelectObject(mem, bmp)
    try:
        ok = user32.PrintWindow(hwnd, mem, 3)  # client area only, including GPU-drawn content
        header = (ctypes.c_uint32 * 10)(40, w, ctypes.c_uint32(-rows).value, 1 | 32 << 16)
        img = np.zeros((rows, w, 4), np.uint8)
        gdi.SelectObject(mem, old)
        lines = gdi.GetDIBits(dc, bmp, 0, rows, img.ctypes.data, header, 0)
    finally:
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mem)
        user32.ReleaseDC(hwnd, dc)
    if not ok or lines != rows:
        raise CaptureError("Windows couldn't capture the game window.")
    return img[:, :, :3].copy()


def grab(top=1.0):
    """-> (BGR image, game build). top: how much of the window to copy, from the top down"""
    hwnd, exe, (_, _, w, h) = find_game()
    if user32.IsIconic(hwnd) or w < 200 or h < 200:
        raise CaptureError("Football Manager is minimised. Bring it up and scan again.")
    img = _render(hwnd, w, h, round(h * top))
    if img.max() < 12:
        raise CaptureError("The capture came out black. Set FM27 to borderless or windowed mode.")
    return img, game_build(exe)
