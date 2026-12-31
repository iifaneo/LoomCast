"""Pure JSON, path sandbox, and parameter validation helpers. No Qt or Krita dependencies."""
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import uuid
import weakref

MAX_PACKET = 16 * 1024 * 1024
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


def _get_thread_lock(key: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def file_lock(lock_path: Path | str, timeout: float = 10.0):
    """Cross-thread and cross-process advisory exclusive file lock."""
    p = Path(lock_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    tlock = _get_thread_lock(str(p))
    deadline = time.monotonic() + float(timeout)
    if not tlock.acquire(timeout=max(0.0, float(timeout))):
        raise TimeoutError(f"Timed out waiting for the thread lock on {p}")
    fd: int | None = None
    locked = False
    try:
        fd = os.open(str(p), os.O_CREAT | os.O_RDWR)
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"0")
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for the file lock on {p}")
                    time.sleep(0.005)
        else:
            import fcntl
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for the file lock on {p}")
                    time.sleep(0.005)
        yield p
    finally:
        if fd is not None:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass
        tlock.release()


def _replace_with_retry(src: Path, dst: Path, retries: int = 12) -> None:
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt >= retries - 1:
                raise
            time.sleep(0.005 * (attempt + 1))


def read_json(path: Path | str):
    p = Path(path)
    if p.stat().st_size > MAX_PACKET:
        raise ValueError("JSON exceeds 16 MiB. Split it into smaller batches")
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write_json(path: Path | str, value) -> Path:
    p = Path(path)
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
    if len(data) > MAX_PACKET:
        raise ValueError("Message exceeds 16 MiB. Split it into smaller batches")
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix(p.suffix + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_bytes(data)
        _replace_with_retry(temp, p)
    except OSError:
        temp.unlink(missing_ok=True)
        raise
    return p


@contextmanager
def atomic_binary_writer(path: Path | str):
    """Publish complete streams only, including when an encoder fails midway."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix(p.suffix + "." + uuid.uuid4().hex + ".tmp")
    handle = temp.open("xb")
    try:
        with handle:
            yield handle
        _replace_with_retry(temp, p)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def write_bytes_atomic(path: Path | str, data: bytes) -> Path:
    with atomic_binary_writer(path) as handle:
        handle.write(data)
    return Path(path)


def write_text_atomic(path: Path | str, text: str, encoding: str = "utf-8") -> Path:
    return write_bytes_atomic(path, text.encode(encoding))


def label(value):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or len(value) > 128 or any(ord(c) < 32 for c in value)):
        raise ValueError("Use 1–128 characters without leading or trailing spaces")
    return value


def slug(value):
    label(value)
    if (len(value) > 60 or not re.fullmatch(r"[\w -]+", value)
            or value.upper() in {"CON", "PRN", "AUX", "NUL"}
            or re.fullmatch(r"(COM|LPT)[0-9]", value.upper())):
        raise ValueError(f"Use up to 60 English letters, Chinese characters, digits, spaces, underscores or hyphens. Got {value!r}")
    return value


def child(root: Path | str, *parts: str) -> Path:
    """Reject path traversal and links escaping the root, including Windows junctions."""
    base = Path(root).resolve()
    path = base.joinpath(*parts)
    resolved = path.resolve()
    if not resolved.is_relative_to(base):
        raise ValueError("The destination lies outside the allowed directory")
    if resolved != base.joinpath(*parts):
        raise ValueError("Paths cannot pass through a link or directory junction")
    return resolved


def number(value, low, high, field, integer=False):
    if type(value) not in ((int,) if integer else (int, float)) or not (
            low <= value <= high and math.isfinite(value)):
        raise ValueError(f"{field} must be between {low} and {high}" + (" and must be an integer" if integer else ""))
    return value


def keys(data, allowed):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    unknown = set(data) - set(allowed)
    if unknown:
        raise ValueError("Unknown field " + ", ".join(sorted(unknown)))


def fingerprint(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode("utf-8")).hexdigest()


def file_sha256(path: Path | str) -> str:
    h = sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
