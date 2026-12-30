# -*- coding: utf-8 -*-
"""Repository-level OS named mutex (mirrors tool/wf-runner/project_lock.py).

No lock file is created on disk; process exit or crash releases the OS handle
automatically, so stale locks cannot occur. Non-Windows hosts fail closed with
CAPABILITY_UNAVAILABLE.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
from ctypes import wintypes
from pathlib import Path

WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258


class MutexError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_repo_root(target: Path | str) -> tuple[str, str]:
    p = Path(target)
    try:
        rp = p.resolve()
    except OSError:
        rp = p
    s = str(rp).replace("\\", "/")
    parts = s.split("/")
    if parts and len(parts[0]) == 2 and parts[0][1] == ":":
        parts[0] = parts[0].upper()
    s = "/".join(parts).rstrip("/") or "/"
    key = hashlib.sha256(s.encode("utf-8")).hexdigest()[:32]
    return s, key


class UpdateMutex:
    """Exclusive per-repo update lock shared across update_*.py commands."""

    def __init__(self, repo_root: Path | str, wait_seconds: float = 0):
        self.canonical, self.key = normalize_repo_root(repo_root)
        self.name = "Local\\ai-item-update-" + self.key
        self._wait_ms = max(0, int(wait_seconds * 1000))
        self._handle = None

    def acquire(self) -> "UpdateMutex":
        if os.name != "nt":
            raise MutexError(
                "CAPABILITY_UNAVAILABLE",
                "UpdateMutex named-mutex is Windows-only in this backend",
            )
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        handle = k32.CreateMutexW(None, False, self.name)
        if not handle:
            raise MutexError(
                "POSTCHECK_FAILED",
                "CreateMutexW failed: " + str(ctypes.GetLastError()),
            )
        status = k32.WaitForSingleObject(wintypes.HANDLE(handle), self._wait_ms)
        if status == WAIT_OBJECT_0:
            self._handle = handle
            return self
        k32.CloseHandle(wintypes.HANDLE(handle))
        if status == WAIT_TIMEOUT:
            raise MutexError(
                "RESOURCE_BUSY",
                "Another update command is holding the repository mutex: " + self.canonical,
            )
        raise MutexError(
            "RESOURCE_BUSY",
            "Update mutex wait failed with status " + str(status) + " for " + self.canonical,
        )

    def release(self) -> None:
        if self._handle:
            k32 = ctypes.windll.kernel32
            k32.ReleaseMutex(wintypes.HANDLE(self._handle))
            k32.CloseHandle(wintypes.HANDLE(self._handle))
            self._handle = None

    def __enter__(self) -> "UpdateMutex":
        return self.acquire()

    def __exit__(self, *exc) -> bool:
        self.release()
        return False
