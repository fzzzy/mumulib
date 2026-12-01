"""Static: serve Vite pages, and other files from disk that aren't persists.

    app = consumers_app(
        {"index": Page("notes/index.html"), "notes": Persist([])},
        vite="ts/dist/pages",
    )

A Page names a Vite HTML entry, relative to the Vite project's root. It is
served as HTML exactly as Vite produced it. Python doesn't fill in or change
the page: everything beyond the HTML is up to Vite and TypeScript. When the
page is built with mumulib's serverLibraryPlugin, it imports the library
from this server, which serves its browser build at /mumulib/browser/, so
every page shares one copy.

In production, the default, the entry is read from Vite's build, in the
folder passed to consumers_app as vite. Everything else Vite built is
served from there too, under Vite's base, /mumulib-vite/. For example,
/mumulib-vite/assets/index-3f2a.js is <vite>/assets/index-3f2a.js. Each
file is cached the same way as a persist: an ETag from its modification
time and size, Cache-Control: no-cache, and a 304 response to a matching
If-None-Match.

With MUMULIB_DEVELOPMENT=1 set, the entry is requested from Vite's dev
server at VITE_DEV_SERVER and served as Vite returns it. Everything under
/mumulib-vite/ is proxied to Vite as it streams: every module, stylesheet,
and asset a page loads, and the hot reloading websocket. The page has a
single origin, this server's. Vite listens only on this machine, so a page
opened from another machine reaches Vite through this server, just as in
production. It uses whatever protocol this server speaks, such as HTTP/2
over TLS with Hypercorn, which loads all of a page's modules over one
connection.
"""

import asyncio
import contextlib
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiofiles
import httpx2
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake
from websockets.typing import Subprotocol

from mumulib.mumutypes import (
    Chunk,
    HTTPResponse,
    NotFoundResponse,
    Receive,
    Send,
    SpecialResponse,
    State,
    Writer,
    content_type_for,
)
from mumulib.producers import add_producer

__all__ = ["Page", "VITE_DEV_SERVER", "VITE_BASE"]

logger = logging.getLogger(__name__)

# Vite's dev server in development: a fixed port on this machine, used only
# by this server
VITE_DEV_SERVER = "http://127.0.0.1:5757"

# Vite's base path. Everything Vite serves is under it, built or not.
VITE_BASE = "/mumulib-vite/"

# How many bytes of a file each body message carries
CHUNK_SIZE = 64 * 1024


class Page:
    """A Vite HTML entry, served as Vite produced it, for example
    Page("notes/index.html")."""

    def __init__(self, entry: str) -> None:
        self.entry = entry


def file_etag(file: Path) -> bytes:
    """Return a file's ETag, made from its modification time and size, so
    every write changes it."""
    stat = file.stat()
    return f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'.encode()


def cache_headers(file: Path) -> list[tuple[bytes, bytes]]:
    """Return the ETag and Cache-Control headers for a file. no-cache makes
    the client check every time, with If-None-Match."""
    return [(b"etag", file_etag(file)), (b"cache-control", b"no-cache")]


def is_fresh(etag: bytes, headers: list[tuple[bytes, bytes]]) -> bool:
    """Return whether If-None-Match matches etag or is *, meaning the client
    already has the current version."""
    for key, value in headers:
        if key.lower() == b"if-none-match":
            tags = [tag.strip().removeprefix(b"W/") for tag in value.split(b",")]
            return etag in tags or b"*" in tags
    return False


def stream(file: Path) -> Writer:
    """Return a writer that sends file as body messages, one chunk at a
    time."""

    async def writer(send: Send, receive: Receive) -> None:
        async with aiofiles.open(file, "rb") as opened:
            while chunk := await opened.read(CHUNK_SIZE):
                await send(
                    {"type": "http.response.body", "body": chunk, "more_body": True}
                )

    return writer


def file_of(thing: object, state: State) -> Path | None:
    """Return the file that thing is served from, if it's a Page in
    production. The response is cached by that file."""
    vite: Path | None = state.get("vite")
    if isinstance(thing, Page) and not state.get("development") and vite:
        return vite / thing.entry
    return None


def _below(page: bytes, prefix: str) -> bytes:
    """Rewrite a built page so each URL under VITE_BASE is moved under
    prefix. A URL is rewritten wherever the base follows a quote, an
    attribute's =, or url(."""
    pattern = re.compile(rb"""(["'=(])""" + re.escape(VITE_BASE.encode()))
    return pattern.sub(
        lambda match: match[1] + prefix.encode() + VITE_BASE.encode(), page
    )


def _fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.read()


async def _produce_page(thing: Page, state: State) -> AsyncIterator[Chunk]:
    if state.get("extension") != "html":
        raise NotFoundResponse()
    if state.get("development"):
        url = f"{VITE_DEV_SERVER}{VITE_BASE}{thing.entry}"
        try:
            # TODO: use an async client. Until then, a thread keeps the event
            # loop free.
            page = await asyncio.to_thread(_fetch, url)
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("Vite's dev server did not answer for %s: %s", url, exc)
            raise HTTPResponse(
                502, f"Vite's dev server did not answer for {url}\n"
            ) from exc
        # Its URLs point to /mumulib-vite/ on this server, which proxies them
        # to Vite
        yield page
        return
    file = file_of(thing, state)
    if file is None:
        raise HTTPResponse(500, "consumers_app was given no vite directory\n")
    if not file.is_file():
        # Log where the file was expected, but don't tell the client
        logger.error("%s is not built, in %s", thing.entry, file.parent)
        raise HTTPResponse(500, f"{thing.entry} is not built\n")
    prefix = state.get("prefix") or ""
    if prefix:
        # When the app is mounted under a prefix, what the page loads from
        # Vite's base must be under that prefix too, like the page itself
        page = await asyncio.to_thread(file.read_bytes)
        yield _below(page, prefix)
        return
    start = {
        "type": "http.response.start",
        "status": 200,
        "headers": [(b"content-type", b"text/html; charset=UTF-8")],
    }
    yield SpecialResponse(start, b"", stream(file))


add_producer(Page, _produce_page)


async def _answer(
    send: Send, status: int, body: bytes, headers: list[tuple[bytes, bytes]]
) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def serve_vite(
    scope: dict[str, Any],
    send: Send,
    receive: Receive,
    vite: Path | None,
    development: bool,
) -> None:
    """Handle a request under /mumulib-vite/.

    In production, serve the file Vite built there. In development, proxy
    the request to Vite's dev server.
    """
    text = [(b"content-type", b"text/plain; charset=UTF-8")]
    if development:
        await forward_http(scope, receive, send)
        return
    # Only reached in development, or when there's a build folder
    assert vite is not None
    if scope["method"] != "GET":
        await _answer(send, 405, b"Only GET\n", [*text, (b"allow", b"GET, HEAD")])
        return
    file = (vite / scope["path"].removeprefix(VITE_BASE)).resolve()
    if not file.is_relative_to(vite) or not file.is_file():
        await _answer(send, 404, b"Not built\n", text)
        return
    cache = cache_headers(file)
    if is_fresh(cache[0][1], scope["headers"]):
        await _answer(send, 304, b"", cache)
        return
    content_type = (
        content_type_for(file.suffix.removeprefix(".")) or "application/octet-stream"
    )
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", content_type.encode()), *cache],
        }
    )
    await stream(file)(send, receive)
    await send({"type": "http.response.body", "body": b""})


# =============================================================================
# In development, proxy /mumulib-vite/ to Vite's dev server
# =============================================================================

# Headers that describe a single connection rather than what it carries.
# They aren't forwarded in either direction. Neither is Host, which the
# client sets, nor the headers that let a browser in here, which aren't
# Vite's business.
_HOP_BY_HOP = frozenset(
    {
        b"connection",
        b"keep-alive",
        b"proxy-connection",
        b"transfer-encoding",
        b"upgrade",
        b"te",
        b"trailer",
        b"host",
        b"cookie",
        b"authorization",
    }
)

_client: httpx2.AsyncClient | None = None


def _vite_client() -> httpx2.AsyncClient:
    """Return one shared client for every proxied request, because a page
    loads hundreds of modules, each as its own request. It has no read
    timeout, because some responses stream."""
    global _client
    if _client is None:
        _client = httpx2.AsyncClient(timeout=httpx2.Timeout(10.0, read=None))
    return _client


def _on_vite(scope: dict[str, Any], scheme: str) -> str:
    """Return the Vite URL for a request: the path under any prefix this
    app is mounted at, and the query string, unchanged."""
    raw = scope.get("raw_path") or scope["path"].encode()
    prefix = (scope.get("root_path") or "").encode()
    if prefix and raw.startswith(prefix):
        raw = raw[len(prefix) :]
    query = scope.get("query_string", b"")
    vite = urllib.parse.urlsplit(VITE_DEV_SERVER)
    where = f"{scheme}://{vite.netloc}{raw.decode('latin-1')}"
    return where + (f"?{query.decode('latin-1')}" if query else "")


def _passed_on(headers: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    return [(k, v) for k, v in headers if k.lower() not in _HOP_BY_HOP]


async def forward_http(scope: dict[str, Any], receive: Receive, send: Send) -> None:
    """Proxy a request to Vite and stream its response back, with the bytes
    exactly as Vite sent them, compressed or not."""
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body"):
            break
    request = _vite_client().build_request(
        scope["method"],
        _on_vite(scope, "http"),
        headers=_passed_on(scope["headers"]),
        content=body,
    )
    try:
        response = await _vite_client().send(request, stream=True)
    except httpx2.HTTPError as exc:
        message = f"Vite's dev server, at {VITE_DEV_SERVER}, did not answer: {exc}\n"
        await _answer(
            send,
            502,
            message.encode(),
            [(b"content-type", b"text/plain; charset=UTF-8")],
        )
        return
    # Relay until the response ends or the browser goes away. The ASGI
    # server doesn't report a lost browser by failing a send, because it
    # silently drops what can't be delivered. It reports it as an
    # http.disconnect on receive. Then Vite's response is closed, so nothing
    # keeps reading data that no one will see.
    relaying = asyncio.ensure_future(_relay(response, send))
    gone = asyncio.ensure_future(_disconnected(receive))
    try:
        await asyncio.wait({relaying, gone}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (relaying, gone):
            task.cancel()
        await asyncio.gather(relaying, gone, return_exceptions=True)
        await response.aclose()


async def _relay(response: httpx2.Response, send: Send) -> None:
    """Stream Vite's response to the browser as it arrives."""
    await send(
        {
            "type": "http.response.start",
            "status": response.status_code,
            "headers": _passed_on(list(response.headers.raw)),
        }
    )
    async for chunk in response.aiter_raw():
        await send({"type": "http.response.body", "body": chunk, "more_body": True})
    await send({"type": "http.response.body", "body": b""})


async def _disconnected(receive: Receive) -> None:
    """Return once the browser has gone. The request body has already been
    read, so the next message from receive can only be http.disconnect."""
    await receive()


async def forward_websocket(
    scope: dict[str, Any], receive: Receive, send: Send
) -> None:
    """Proxy a websocket, Vite's hot reloading, to Vite, passing messages
    both ways until either side closes."""
    await receive()  # websocket.connect
    asked = [Subprotocol(p) for p in scope.get("subprotocols", [])]
    try:
        upstream = await connect(
            _on_vite(scope, "ws"), subprotocols=asked or None, max_size=None
        )
    except OSError, InvalidHandshake:
        await send({"type": "websocket.close", "code": 1011})
        return
    await send({"type": "websocket.accept", "subprotocol": upstream.subprotocol})
    down = asyncio.create_task(_to_browser(upstream, send))
    try:
        while True:
            message = await receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("text") is not None:
                await upstream.send(message["text"])
            elif message.get("bytes") is not None:
                await upstream.send(message["bytes"])
    except ConnectionClosed:
        pass
    finally:
        down.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await down
        await upstream.close()


async def _to_browser(upstream: ClientConnection, send: Send) -> None:
    """Forward Vite's messages to the browser, and close the browser's
    side when Vite closes."""
    with contextlib.suppress(ConnectionClosed):
        async for message in upstream:
            if isinstance(message, str):
                await send({"type": "websocket.send", "text": message})
            else:
                await send({"type": "websocket.send", "bytes": message})
    with contextlib.suppress(RuntimeError):
        await send({"type": "websocket.close", "code": 1000})
