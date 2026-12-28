"""One copy of the assistant at a time. Opening it again brings back the one that is already running."""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QTimer

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateMutexW.restype = k32.CreateEventW.restype = wintypes.HANDLE
k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.SetEvent.argtypes = k32.CloseHandle.argtypes = [wintypes.HANDLE]
EXISTS = 183
NAME = "FM27Assistant"


class Single:
    """first: whether this is the only copy. show is called when another copy is opened."""

    def __init__(self, name=NAME):
        self.lock = k32.CreateMutexW(None, False, f"{name}.running")
        self.first = ctypes.get_last_error() != EXISTS
        self.bell, self.ear = k32.CreateEventW(None, False, False, f"{name}.show"), None  # rings once, then resets itself

    def ring(self):
        """Ask the copy already running to show itself."""
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        k32.SetEvent(self.bell)

    def listen(self, show):
        self.ear = QTimer(interval=400, timeout=lambda: k32.WaitForSingleObject(self.bell, 0) or show())  # 0: it rang
        self.ear.start()

    def release(self):
        """Let the next copy start, before this one closes to be replaced by an update."""
        if self.ear:
            self.ear.stop()
        for h in (self.lock, self.bell):
            if h:
                k32.CloseHandle(h)
        self.lock = self.bell = None
