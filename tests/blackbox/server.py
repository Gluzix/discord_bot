"""A local HTTP server that serves the test audio by ranges and misbehaves on request.

It listens on 127.0.0.1, on a port the system picks, in a thread of the
test process, and keeps every request it got, per path. No pytest in here.

A path is /<n>/<rule>/<file>: n keeps one url's requests apart from any
other's (Server.url() hands out a new one each time), file names one of the
files the server was given, and rule says how to answer a request for it:

    ok                   serve
    refuse               403, always
    refuse-after-K       serve the first K requests, 403 for every later one
    refuse-in-A-B        403 for a range that starts in [A, B)
    end-early-A-N        a range that starts at A ends halfway, its first N times
    fail-in-A-B          500 for a range that starts in [A, B)
    no-size              serve with Content-Range: bytes A-B, no total, and no Content-Length

A served range is a 206 with Content-Range and Content-Length, as YouTube's
media hosts answer the reader's bounded requests; under no-size, its body
ends where the connection closes.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

# Writes of this size, so that a range that ends early has sent some of itself.
WRITE_BYTES = 64 * 1024

_RANGE = re.compile(r'bytes=(\d+)-(\d*)')
_RULES = {
    'ok': re.compile(r'ok'),
    'refuse': re.compile(r'refuse'),
    'refuse-after': re.compile(r'refuse-after-(\d+)'),
    'refuse-in': re.compile(r'refuse-in-(\d+)-(\d+)'),
    'end-early': re.compile(r'end-early-(\d+)-(\d+)'),
    'fail-in': re.compile(r'fail-in-(\d+)-(\d+)'),
    'no-size': re.compile(r'no-size'),
}


@dataclass(frozen=True)
class Request:
    """One request as the server saw it and answered it."""
    range: str  # the Range header, empty when there was none
    status: int
    ended_early: bool = False

    @property
    def start(self) -> Optional[int]:
        match = _RANGE.fullmatch(self.range)
        return int(match.group(1)) if match else None

    @property
    def end(self) -> Optional[int]:
        """The last byte asked for, or None when the range names no end."""
        match = _RANGE.fullmatch(self.range)
        return int(match.group(2)) if match and match.group(2) else None


def _parse_rule(rule: str) -> Optional[Tuple[str, Tuple[int, ...]]]:
    for name, pattern in _RULES.items():
        match = pattern.fullmatch(rule)
        if match:
            return name, tuple(int(group) for group in match.groups())
    return None


class Server:
    """The server, running from construction until close()."""

    def __init__(self, files: Mapping[str, bytes]) -> None:
        self._files = dict(files)
        self._lock = threading.Lock()
        self._requests: Dict[str, List[Request]] = {}
        self._next_url = 0
        self._http = ThreadingHTTPServer(('127.0.0.1', 0), self._handler())
        self._http.daemon_threads = True
        self.port = self._http.server_address[1]
        self._thread = threading.Thread(target=self._http.serve_forever, name='test server', daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._http.shutdown()
        self._http.server_close()
        self._thread.join()

    def url(self, rule: str, file: str = 'song') -> str:
        """A url nobody has asked for yet, answered by rule with file."""
        if _parse_rule(rule) is None:
            raise ValueError(f'no such rule: {rule}')
        if file not in self._files:
            raise ValueError(f'no such file: {file}')
        with self._lock:
            self._next_url += 1
            n = self._next_url
        return f'http://127.0.0.1:{self.port}/{n}/{rule}/{file}'

    def requests(self, url: str) -> List[Request]:
        """Every request for url so far, in the order they came."""
        with self._lock:
            return list(self._requests.get(urlsplit(url).path, []))

    def _record(self, path: str, request: Request) -> None:
        with self._lock:
            self._requests.setdefault(path, []).append(request)

    def _handler(self) -> type:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, format: str, *args: object) -> None:
                pass  # what the tests look at is kept in server.requests()

            def do_GET(self) -> None:
                self.close_connection = True
                server._answer(self)

        return Handler

    def _answer(self, handler: BaseHTTPRequestHandler) -> None:
        path = urlsplit(handler.path).path
        header = handler.headers.get('Range', '')
        parts = path.strip('/').split('/')
        parsed = _parse_rule(parts[1]) if len(parts) == 3 else None
        if parsed is None or parts[2] not in self._files:
            self._record(path, Request(header, 404))
            _empty(handler, 404)
            return
        rule, numbers = parsed
        data = self._files[parts[2]]
        total = len(data)

        start, end = 0, total - 1
        if header:
            match = _RANGE.fullmatch(header)
            if not match:
                self._record(path, Request(header, 416))
                _empty(handler, 416)
                return
            start = int(match.group(1))
            end = min(int(match.group(2)), total - 1) if match.group(2) else total - 1
            if start > end:
                self._record(path, Request(header, 416))
                _empty(handler, 416, {'Content-Range': f'bytes */{total}'})
                return

        earlier = self.requests(path)
        ends_early = (rule == 'end-early' and start == numbers[0]
                      and sum(1 for request in earlier if request.start == start) < numbers[1])
        status = 206 if header else 200
        if rule == 'refuse' or (rule == 'refuse-after' and len(earlier) >= numbers[0]):
            status = 403
        elif rule == 'refuse-in' and numbers[0] <= start < numbers[1]:
            status = 403
        elif rule == 'fail-in' and numbers[0] <= start < numbers[1]:
            status = 500
        # Kept before the answer goes out: once the tool has its answer, the test may look.
        self._record(path, Request(header, status, ends_early))
        if status not in (200, 206):
            _empty(handler, status)
            return

        body = data[start:end + 1]
        handler.send_response(status)
        handler.send_header('Content-Type', 'audio/wav')
        handler.send_header('Accept-Ranges', 'bytes')
        if rule == 'no-size':
            # FFmpeg refuses an answer at an offset with no Content-Range before
            # the reader's check, so the range is named and only the total left out.
            handler.send_header('Content-Range', f'bytes {start}-{end}')
        else:
            if header:
                handler.send_header('Content-Range', f'bytes {start}-{end}/{total}')
            handler.send_header('Content-Length', str(len(body)))
        handler.send_header('Connection', 'close')
        handler.end_headers()
        if ends_early:
            body = body[:len(body) // 2]
        try:
            for offset in range(0, len(body), WRITE_BYTES):
                handler.wfile.write(body[offset:offset + WRITE_BYTES])
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # the reader hung up; what it got is its business


def _empty(handler: BaseHTTPRequestHandler, status: int, headers: Optional[Mapping[str, str]] = None) -> None:
    handler.send_response(status)
    for name, value in (headers or {}).items():
        handler.send_header(name, value)
    handler.send_header('Content-Length', '0')
    handler.send_header('Connection', 'close')
    handler.end_headers()
