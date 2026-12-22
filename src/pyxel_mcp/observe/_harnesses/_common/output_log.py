"""Bounded capture of what a script prints."""

from __future__ import annotations

import io
import threading
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout

# Enough for a line or two per frame in a typical run. A print inside a runaway
# loop would otherwise return hundreds of megabytes to the client.
_HEAD_BYTES = 32 * 1024
_TAIL_BYTES = 32 * 1024


class _Stream(io.BufferedIOBase):
    """The byte stream behind a script's sys.stdout or sys.stderr."""

    def __init__(self, log: OutputLog, fd: int):
        self._log = log
        self._fd = fd

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        data = bytes(data)
        self._log.append(data)
        return len(data)

    def fileno(self) -> int:
        # faulthandler and child processes need a real descriptor.
        return self._fd

    def close(self) -> None:
        # Scripts may wrap sys.stdout.buffer and drop the wrapper, which would
        # otherwise close the log for every later print.
        pass


class OutputLog:
    """Keep the beginning and the end of the output in memory."""

    def __init__(self):
        self._head = bytearray()
        self._tail = bytearray()
        self._size = 0
        self._lock = threading.RLock()

    def append(self, data: bytes) -> None:
        with self._lock:
            self._size += len(data)
            room = _HEAD_BYTES - len(self._head)
            self._head += data[:room]
            self._tail += data[room:]
            # Trim in batches so that short prints stay cheap.
            if len(self._tail) > 2 * _TAIL_BYTES:
                del self._tail[:-_TAIL_BYTES]

    def note(self, message: str) -> None:
        self.append(f"[pyxel-mcp] {message}\n".encode("utf-8", "backslashreplace"))

    def text(self) -> str:
        with self._lock:
            tail = self._tail[-_TAIL_BYTES:]
            omitted = self._size - len(self._head) - len(tail)
            if omitted <= 0:
                return (self._head + tail).decode("utf-8", "replace")
            # A cut may split a character at either edge.
            return (
                f"{self._head.decode('utf-8', 'ignore')}\n"
                f"[pyxel-mcp] {omitted} bytes of output omitted here. "
                "Print less, or write to a file to keep everything.\n"
                f"{tail.decode('utf-8', 'ignore')}"
            )

    @contextmanager
    def capture(self) -> Iterator[None]:
        """Redirect Python output. Both streams share one log to keep their order."""

        def stream(fd: int) -> io.TextIOWrapper:
            return io.TextIOWrapper(
                _Stream(self, fd),
                encoding="utf-8",
                errors="backslashreplace",
                newline="\n",
                write_through=True,
            )

        with redirect_stdout(stream(1)), redirect_stderr(stream(2)):
            yield
