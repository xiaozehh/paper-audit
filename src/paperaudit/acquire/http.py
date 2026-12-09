"""HTTP layer with an on-disk cache that doubles as a record/replay store (tasks ACQ-01, ACQ-08).

Modes (``PAPERAUDIT_HTTP_MODE`` or the ``mode`` argument):

* ``online``  — use the cache, fetch on a miss and store the response (default);
* ``offline`` — use the cache only; a miss raises :class:`NotRecorded`. Tests run in this mode, so
  they never touch the network;
* ``refresh`` — always fetch and overwrite the cache.

Secrets never reach the cache: query parameters listed in :data:`SECRET_PARAMS` are removed from
the cache key and from the stored URL, so cache directories can be shared or committed as
fixtures without leaking anyone's API key or e-mail address.

Only the standard library is used for HTTP.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .. import __version__

SECRET_PARAMS = frozenset({"api_key", "mailto", "email", "key", "token"})
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MODES = ("online", "offline", "refresh")


class NotRecorded(LookupError):
    """Offline mode and the response is not in the cache."""


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int, message: str = ""):
        super().__init__(f"HTTP {status} for {url} {message}".strip())
        self.url, self.status = url, status


@dataclass
class Response:
    url: str                      # without secret parameters
    status: int
    body: bytes
    fetched_at: str
    from_cache: bool = False
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class Transport(Protocol):
    def get(self, url: str, headers: dict[str, str]) -> tuple[int, bytes, dict[str, str]]: ...


def public_url(url: str, params: dict[str, str] | None = None) -> str:
    """URL with params merged, sorted, and secret parameters removed."""
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    query.update(params or {})
    kept = sorted((k, v) for k, v in query.items() if k not in SECRET_PARAMS)
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(kept)))


def full_url(url: str, params: dict[str, str] | None = None) -> str:
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    query.update(params or {})
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(sorted(query.items()))))


class UrllibTransport:
    """Polite stdlib transport: per-host minimum interval, retries with backoff, Retry-After."""

    def __init__(self, timeout: float = 30.0, retries: int = 3, min_interval: float = 0.2,
                 max_backoff: float = 60.0):
        self.timeout, self.retries = timeout, retries
        self.min_interval, self.max_backoff = min_interval, max_backoff
        self._last: dict[str, float] = {}

    def _throttle(self, host: str) -> None:
        wait = self._last.get(host, 0.0) + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()

    def get(self, url: str, headers: dict[str, str]) -> tuple[int, bytes, dict[str, str]]:
        host = urllib.parse.urlsplit(url).netloc
        delay = 1.0
        for attempt in range(self.retries + 1):
            self._throttle(host)
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return r.status, r.read(), dict(r.headers.items())
            except urllib.error.HTTPError as e:
                if e.code in RETRY_STATUSES and attempt < self.retries:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    pause = float(retry_after) if retry_after and retry_after.isdigit() else delay
                    time.sleep(min(pause, self.max_backoff))
                    delay *= 2
                    continue
                return e.code, e.read() if e.fp else b"", dict(e.headers.items()) if e.headers else {}
            except urllib.error.URLError:
                if attempt < self.retries:
                    time.sleep(min(delay, self.max_backoff))
                    delay *= 2
                    continue
                raise
        raise AssertionError("unreachable")


class HttpClient:
    def __init__(self, cache_dir: str | Path, mode: str | None = None,
                 transport: Transport | None = None, mailto: str | None = None):
        mode = mode or os.environ.get("PAPERAUDIT_HTTP_MODE", "online")
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode
        self.cache_dir = Path(cache_dir)
        self.transport = transport or UrllibTransport()
        self.mailto = mailto or os.environ.get("PAPERAUDIT_MAILTO")

    def _path(self, key_url: str) -> Path:
        h = hashlib.sha256(key_url.encode("utf-8")).hexdigest()
        return self.cache_dir / h[:2] / f"{h}.json"

    def get(self, url: str, params: dict[str, str] | None = None) -> Response:
        key_url = public_url(url, params)
        path = self._path(key_url)
        if self.mode != "refresh" and path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            body = (base64.b64decode(rec["body_b64"]) if "body_b64" in rec
                    else rec["body"].encode("utf-8"))
            return Response(url=rec["url"], status=rec["status"], body=body,
                            fetched_at=rec["fetched_at"], from_cache=True)
        if self.mode == "offline":
            raise NotRecorded(key_url)

        ua = f"paper-audit/{__version__} (+https://github.com/xiaozehh/paper-audit"
        ua += f"; mailto:{self.mailto})" if self.mailto else ")"
        status, body, headers = self.transport.get(full_url(url, params), {"User-Agent": ua})
        resp = Response(url=key_url, status=status, body=body,
                        fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
                        headers=headers)
        if status in (200, 404):   # 404 is a stable answer worth caching
            path.parent.mkdir(parents=True, exist_ok=True)
            rec = {"url": key_url, "status": status, "fetched_at": resp.fetched_at}
            try:
                rec["body"] = body.decode("utf-8")
            except UnicodeDecodeError:          # binary (PDF): keep it exact
                rec["body_b64"] = base64.b64encode(body).decode("ascii")
            path.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        return resp

    def get_json(self, url: str, params: dict[str, str] | None = None) -> Any | None:
        """Parsed JSON for 200, ``None`` for 404, :class:`HttpError` otherwise."""
        resp = self.get(url, params)
        if resp.status == 404:
            return None
        if resp.status != 200:
            raise HttpError(resp.url, resp.status)
        return resp.json()

    def record(self, url: str, params: dict[str, str] | None, payload: Any,
               status: int = 200) -> Path:
        """Store a response in the cache (used to build synthetic fixtures)."""
        key_url = public_url(url, params)
        path = self._path(key_url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"url": key_url, "status": status,
                                    "fetched_at": "synthetic",
                                    "body": json.dumps(payload, ensure_ascii=False)},
                                   ensure_ascii=False), encoding="utf-8")
        return path
