# -*- coding: utf-8 -*-

import hashlib
import json
import os
import time
from pathlib import Path

from . import core

def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def atomic_write(path, body):
    import uuid
    path = Path(path)
    tmp = path.with_name('%s.%d.%s.tmp' % (path.name, os.getpid(), uuid.uuid4().hex[:8]))
    try:
        data = body.encode('utf-8') if isinstance(body, str) else body
        with open(tmp, 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise

def state_path(pid):
    core._validate_pid(pid)
    return core.ROOT / pid / 'state.json'

def _pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 4096
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def _acquire(lock, tries=80, delay=0.02, stale_seconds=120):
    """通用独占文件锁原语（保留供 #113 .memory.lock 复用；项目状态写入已切至 projects.db）。"""
    for _ in range(tries):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode('ascii'))
            os.close(fd)
            return True
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(str(lock))
                raw = Path(lock).read_text(encoding='ascii').strip()
                holder = int(raw) if raw.isdigit() else 0
                if age >= stale_seconds and (not _pid_alive(holder)):
                    os.unlink(str(lock))
                    continue
            except OSError:
                pass
            time.sleep(delay)
    return False

def _release(lock):
    try:
        os.unlink(str(lock))
    except FileNotFoundError:
        pass
