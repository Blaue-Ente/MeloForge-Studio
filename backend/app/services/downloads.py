"""Download a generated file robustly: parallel byte ranges, each resumed after a cut.

Why: the ACE-Step server on Modal sends one stream at only ~65-95 KB/s and sometimes cuts it
long before the end (``RemoteProtocolError``). A 5-minute WAV (57.6 MB) then took 10-15 minutes,
kept the paid GPU container alive, and could be lost for good: the file lives in the container's
/tmp and is gone once the container stops. The endpoint answers Range requests, and 8 ranges in
parallel fetch the same file in under two minutes.

How: a ``Range: bytes=0-0`` probe asks for the size. A 206 with the full size splits the file into
up to ``PARTS`` ranges fetched concurrently into pieces next to the target
(``<target>.<first>-<last>``); each piece resumes from its own end after a cut, and the pieces are
joined at the end. A piece left by an earlier, failed call is resumed too. A server without Range
support gets one stream; after a cut it is asked for the rest with Range and the download starts
over when it ignores that.

Redirects are never followed, so an Authorization header only reaches the host the caller chose.
Nothing here logs headers or full addresses.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

PARTS = 8
MIN_PART_BYTES = 1024 * 1024  # smaller files use fewer ranges
MAX_STALLS = 8  # failed attempts in a row without a new byte before a range gives up
RETRY_DELAY = 1.0  # seconds; doubles per stalled attempt, at most 15 s
TIMEOUT = httpx.Timeout(120.0, connect=20.0)

# Cut connections and stalls: another request can get past them.
_TRANSIENT = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


class DownloadTooLarge(ValueError):
    """The file is larger than the caller's limit."""


class _Retry(RuntimeError):
    """An answer worth another request: a 5xx, or a range other than the one asked for."""


class _Stopped(Exception):
    """Another range failed for good; this one stops too."""


def download_file(url: str, target: Path, *, headers: dict[str, str] | None = None, max_bytes: int,
                  parts: int = PARTS) -> int:
    """Download ``url`` to ``target`` and return its size. Raises on a 3xx/4xx answer, when the
    file is larger than ``max_bytes``, or when a cut cannot be resumed."""
    # Byte offsets must count the file itself, not a compressed copy of it.
    headers = {**(headers or {}), "Accept-Encoding": "identity"}
    target.parent.mkdir(parents=True, exist_ok=True)
    host = urlparse(url).hostname or "?"
    started = time.monotonic()
    total = _probe(url, headers)
    if total is not None and total > max_bytes:
        raise DownloadTooLarge(f"File is larger than the {max_bytes} byte limit.")
    if total:
        count = max(1, min(parts, -(-total // MIN_PART_BYTES)))
        size = _fetch_ranges(url, target, headers, total, count)
        how = f"{count} ranges"
    else:
        size = _fetch_stream(url, target, headers, max_bytes)
        how = "one stream"
    logger.info("Downloaded %.1f MB from %s in %.0f s (%s)", size / 1e6, host, time.monotonic() - started, how)
    return size


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False)


def _content_range(response: httpx.Response) -> tuple[int, int, int | None] | None:
    """(first, last, total) from ``Content-Range: bytes first-last/total``; total None for ``*``."""
    unit, _, rest = response.headers.get("content-range", "").strip().partition(" ")
    span, _, size = rest.partition("/")
    first, _, last = span.partition("-")
    try:
        bounds = int(first), int(last)
    except ValueError:
        return None
    if unit.lower() != "bytes":
        return None
    return bounds[0], bounds[1], int(size) if size.strip().isdigit() else None


def _raise_status(response: httpx.Response) -> None:
    """A 5xx is retried; a redirect or 4xx (e.g. 404: the file is gone) fails at once."""
    if response.status_code >= 500:
        raise _Retry(f"server answered {response.status_code}")
    response.raise_for_status()


def _retrying(attempt: Callable[[], bool], progress: Callable[[], int], label: str,
              stop: threading.Event | None = None) -> None:
    """Run ``attempt`` until it returns True (complete). Cuts and short answers are retried; the
    count of failures resets whenever an attempt brought new bytes."""
    stalls = 0
    while True:
        if stop is not None and stop.is_set():
            raise _Stopped
        before = progress()
        error: Exception | None = None
        try:
            if attempt():
                return
        except (*_TRANSIENT, _Retry) as exc:
            error = exc
        if stop is not None and stop.is_set():
            raise _Stopped
        stalls = 0 if progress() > before else stalls + 1
        if stalls >= MAX_STALLS:
            if error is not None:
                raise error
            raise RuntimeError(f"{label} stopped short of its end")
        delay = min(15.0, RETRY_DELAY * 2 ** max(0, stalls - 1))
        logger.warning("%s interrupted at %d bytes (%s); trying again in %.0f s", label, progress(),
                       type(error).__name__ if error else "short answer", delay)
        if stop is not None:
            stop.wait(delay)
        elif delay:
            time.sleep(delay)


def _probe(url: str, headers: dict[str, str]) -> int | None:
    """The file's size when the server answers byte ranges; None when it does not (or hides it)."""
    total: int | None = None

    def attempt() -> bool:
        nonlocal total
        with _client() as client, client.stream("GET", url, headers={**headers, "Range": "bytes=0-0"}) as response:
            if response.status_code == 206:
                span = _content_range(response)
                total = span[2] if span else None
                return True
            if response.status_code == 416 or response.status_code == 200:
                return True  # no ranges here (or an empty file): one stream; the body is not read
            _raise_status(response)
            raise _Retry(f"unexpected status {response.status_code}")

    _retrying(attempt, lambda: 0, "Size probe")
    return total


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def _fetch_ranges(url: str, target: Path, headers: dict[str, str], total: int, count: int) -> int:
    step = -(-total // count)
    spans = [(first, min(total, first + step) - 1) for first in range(0, total, step)]
    pieces = [target.with_name(f"{target.name}.{first}-{last}") for first, last in spans]
    stop = threading.Event()

    def run(index: int) -> None:
        try:
            _fetch_piece(url, headers, pieces[index], *spans[index], stop, f"Range {index + 1}/{len(spans)}")
        except BaseException:
            stop.set()
            raise

    with ThreadPoolExecutor(len(spans), thread_name_prefix="download") as pool:
        futures = [pool.submit(run, index) for index in range(len(spans))]
    errors = [future.exception() for future in futures]
    failure = next((error for error in errors if error is not None and not isinstance(error, _Stopped)), None)
    if failure is not None:
        raise failure  # the pieces stay: a later call resumes them

    with target.open("wb") as output:
        for piece in pieces:
            with piece.open("rb") as source:
                shutil.copyfileobj(source, output, 1024 * 1024)
    size = _size(target)
    if size != total:
        raise RuntimeError(f"Joined download has {size} of {total} bytes")
    for piece in pieces:
        piece.unlink(missing_ok=True)
    return size


def _fetch_piece(url: str, headers: dict[str, str], piece: Path, first: int, last: int,
                 stop: threading.Event, label: str) -> None:
    length = last - first + 1
    if _size(piece) > length:
        piece.unlink()  # not a piece of this range

    def attempt() -> bool:
        done = _size(piece)
        if done >= length:
            return True
        with _client() as client, client.stream(
            "GET", url, headers={**headers, "Range": f"bytes={first + done}-{last}"}
        ) as response:
            if response.status_code != 206:
                _raise_status(response)
                raise _Retry(f"server answered {response.status_code} to a byte range")
            span = _content_range(response)
            if not span or span[0] != first + done:
                raise _Retry("server sent another byte range than asked")
            with piece.open("ab") as output:
                for chunk in response.iter_bytes():
                    if stop.is_set():
                        return False
                    chunk = chunk[: length - done]
                    output.write(chunk)
                    done += len(chunk)
                    if done >= length:
                        break
        return done >= length

    _retrying(attempt, lambda: _size(piece), label, stop)


def _fetch_stream(url: str, target: Path, headers: dict[str, str], max_bytes: int) -> int:
    total: int | None = None
    target.write_bytes(b"")

    def attempt() -> bool:
        nonlocal total
        done = _size(target)
        asked = {**headers, "Range": f"bytes={done}-"} if done else headers
        with _client() as client, client.stream("GET", url, headers=asked) as response:
            if done and response.status_code == 206:
                span = _content_range(response)
                if not span or span[0] != done:
                    raise _Retry("server sent another byte range than asked")
                total = span[2] if span[2] is not None else total
                mode = "ab"
            elif response.status_code == 200:
                if done:
                    logger.warning("Server ignores Range; downloading again from the start (had %d bytes)", done)
                done = 0
                length = response.headers.get("content-length", "")
                total = int(length) if length.isdigit() else None
                mode = "wb"
            else:
                _raise_status(response)
                raise _Retry(f"unexpected status {response.status_code}")
            if total is not None and total > max_bytes:
                raise DownloadTooLarge(f"File is larger than the {max_bytes} byte limit.")
            with target.open(mode) as output:
                for chunk in response.iter_bytes():
                    done += len(chunk)
                    if done > max_bytes:
                        raise DownloadTooLarge(f"File is larger than the {max_bytes} byte limit.")
                    output.write(chunk)
        return total is None or done >= total

    _retrying(attempt, lambda: _size(target), "Download")
    return _size(target)
