"""Shared Modal HTTP transport for OpenAI-compatible JSON completions and SSE."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
import http.client
import json
import os
import queue
import random
import ssl
import threading
import time
from urllib.parse import urlsplit


_CAPACITY = threading.BoundedSemaphore(16)


def _modal_config():
    url = os.environ.get('MODAL_LLM_BASE_URL', '').strip()
    if not url:
        raise ValueError('MODAL_LLM_BASE_URL is not configured')
    try:
        base = urlsplit(url)
        port = base.port
        if (base.scheme not in ('http', 'https') or not base.hostname or port == 0
                or base.username is not None or base.query or base.fragment
                or any(c.isspace() for c in url)):
            raise ValueError
    except ValueError:
        raise ValueError('MODAL_LLM_BASE_URL must be an HTTP(S) base URL without credentials, query or fragment') from None
    if base.scheme == 'http' and base.hostname not in ('127.0.0.1', '::1', 'localhost'):
        raise ValueError('MODAL_LLM_BASE_URL must use HTTPS for non-loopback hosts')
    model = os.environ.get('MODAL_LLM_MODEL', '').strip()
    if not model:
        raise ValueError('MODAL_LLM_MODEL is not configured')
    key = os.environ.get('MODAL_LLM_API_KEY', '').strip()
    return base, model, key


@lru_cache(maxsize=1)
def _tls_context():
    return ssl.create_default_context()


def _retry_delay(header):
    if header:
        try:
            return max(0, int(header))
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return random.uniform(0.15, 0.35)


class NexusTransport:
    def __init__(self, timeout, pool_size, connection_factory=None):
        self._base, self.model, key = _modal_config()
        prefix = self._base.path.rstrip('/')
        if not prefix.endswith('/v1'):
            prefix += '/v1'
        self._path = prefix + '/chat/completions'
        self._timeout = timeout
        self._pool = queue.LifoQueue(maxsize=pool_size)
        self._factory = connection_factory or self._new_conn
        self.headers = {'Content-Type': 'application/json'}
        if key:
            self.headers['Authorization'] = 'Bearer ' + key

    def _new_conn(self, timeout):
        host, port = self._base.hostname, self._base.port
        if self._base.scheme == 'https':
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=_tls_context())
        return http.client.HTTPConnection(host, port, timeout=timeout)

    def _checkout(self, timeout, fresh=False):
        while not fresh:
            try:
                conn, idle_since = self._pool.get_nowait()
            except queue.Empty:
                break
            if time.monotonic() - idle_since < 30:
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
                return conn
            conn.close()
        return self._factory(timeout)

    @staticmethod
    def _set_deadline(conn, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Nexus request deadline exceeded')
        if conn.sock is not None:
            conn.sock.settimeout(remaining)

    def _read_chunk(self, conn, response, deadline, size):
        self._set_deadline(conn, deadline)
        return response.read1(size)

    def _release(self, conn):
        try:
            self._pool.put_nowait((conn, time.monotonic()))
        except queue.Full:
            conn.close()

    def prewarm(self, count=10):
        count = max(0, min(count, self._pool.maxsize, 16) - self._pool.qsize())
        if not count:
            return

        def connect(_):
            with _CAPACITY:
                conn = self._factory(self._timeout)
                try:
                    conn.connect()
                except (OSError, http.client.HTTPException):
                    conn.close()
                else:
                    self._release(conn)

        with ThreadPoolExecutor(max_workers=count) as ex:
            list(ex.map(connect, range(count)))

    def close(self):
        while True:
            try:
                conn, _ = self._pool.get_nowait()
            except queue.Empty:
                break
            conn.close()

    def _post(self, body, timeout=None):
        deadline = time.monotonic() + (self._timeout if timeout is None else timeout)
        if not _CAPACITY.acquire(timeout=max(0, deadline - time.monotonic())):
            raise TimeoutError('Nexus concurrency limit')
        try:
            for attempt in range(2):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('Nexus request deadline exceeded')
                conn = self._checkout(remaining, fresh=bool(attempt))
                keep = False
                try:
                    conn.request('POST', self._path, body, self.headers)
                    self._set_deadline(conn, deadline)
                    response = conn.getresponse()
                    if response.status == 200:
                        chunks = []
                        while chunk := self._read_chunk(conn, response, deadline, 65_536):
                            chunks.append(chunk)
                        raw = b''.join(chunks)
                        if response.length:
                            raise http.client.IncompleteRead(raw, response.length)
                        keep = not response.will_close and response.isclosed()
                        return raw
                    error = RuntimeError(f'Nexus HTTP {response.status}')
                    retry = response.status == 429 or response.status >= 500
                    delay = _retry_delay(response.getheader('Retry-After')) if retry else 0
                except (TimeoutError, http.client.IncompleteRead):
                    raise
                except (OSError, http.client.HTTPException) as exc:
                    error, retry, delay = exc, True, _retry_delay(None)
                finally:
                    if keep:
                        self._release(conn)
                    else:
                        conn.close()
                if attempt or not retry or delay >= deadline - time.monotonic():
                    raise error
                time.sleep(delay)
        finally:
            _CAPACITY.release()

    def _request_body(self, payload):
        return json.dumps({**payload, 'model': self.model}, ensure_ascii=False).encode('utf-8')

    def chat(self, payload, timeout=None):
        return json.loads(self._post(self._request_body(payload), timeout))

    @contextmanager
    def stream(self, payload, timeout=25):
        deadline = time.monotonic() + timeout
        if not _CAPACITY.acquire(timeout=timeout):
            raise TimeoutError('Nexus concurrency limit')
        conn = None
        try:
            headers = {**self.headers, 'Accept': 'text/event-stream'}
            body = self._request_body(payload)
            for attempt in range(2):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('Nexus stream deadline exceeded')
                conn = self._checkout(remaining, fresh=bool(attempt))
                try:
                    conn.request('POST', self._path, body, headers)
                    self._set_deadline(conn, deadline)
                    response = conn.getresponse()
                    if response.status == 200:
                        break
                    error = RuntimeError(f'Nexus HTTP {response.status}')
                    retry = response.status == 429 or response.status >= 500
                    delay = _retry_delay(response.getheader('Retry-After')) if retry else 0
                except TimeoutError:
                    raise
                except (OSError, http.client.HTTPException) as exc:
                    error, retry, delay = exc, True, _retry_delay(None)
                conn.close()
                conn = None
                if attempt or not retry or delay >= deadline - time.monotonic():
                    raise error
                time.sleep(delay)
            yield lambda size: self._read_chunk(conn, response, deadline, size)
        finally:
            if conn is not None:
                conn.close()
            _CAPACITY.release()
