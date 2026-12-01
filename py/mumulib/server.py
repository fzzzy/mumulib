import asyncio
import json
import logging
import os
import signal
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import FrameType
from typing import Any
from urllib import parse

from python_multipart.multipart import (
    MultipartParser,
    MultipartState,
    parse_options_header,
)

# Imported to register the XML producer for dicts, at .xml
from mumulib import (
    streams,
    xml_producer,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from mumulib.consumers import GetOnly, consume, is_container
from mumulib.multiplex import multiplexed
from mumulib.mumutypes import (
    ASGIApp,
    Message,
    Receive,
    Scope,
    Send,
    SpecialResponse,
    State,
    Upload,
    content_type_for,
)
from mumulib.producers import add_producer, custom_serializer, produce
from mumulib.static import (
    VITE_BASE,
    cache_headers,
    file_of,
    forward_websocket,
    is_fresh,
    serve_vite,
)

# The public API: publishing an object, and streaming events from it. The
# body parsers and path helpers are private to the app.
__all__ = [
    "consumers_app",
    "EventSource",
]

# Logs details of errors for whoever runs the server. The client only gets
# the status, and nothing about the code that failed.
logger = logging.getLogger(__name__)

# The default maximum request body size: 10 MB
DEFAULT_MAX_BODY_SIZE = 10 * 1024 * 1024


class BodyTooLarge(Exception):
    """A request body over the size limit, answered with 413.

    It isn't a ValueError, because that's what a body that can't be parsed
    raises, such as json.JSONDecodeError or UnicodeDecodeError, and those
    are answered with 400.
    """


async def send_error_response(
    send: Send, status: int, error_type: str, message: str
) -> None:
    """
    Send a consistent JSON error response.

    Args:
        send: ASGI send callable
        status: HTTP status code
        error_type: Error type/title (e.g., "Bad Request", "Internal Server Error")
        message: Detailed error message
    """
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json; charset=UTF-8")],
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": json.dumps({"error": error_type, "message": message}).encode(
                "utf-8"
            ),
            "more_body": False,
        }
    )


async def read_body(receive: Receive, max_size: int = DEFAULT_MAX_BODY_SIZE) -> bytes:
    """Read the request's whole body, chunk by chunk, and refuse it once it's
    larger than max_size."""
    body = b""
    while True:
        message = await receive()

        # ASGI servers should only send http.request during body reading
        if message["type"] == "http.request":  # pragma: no branch
            body += message.get("body", b"")
            if len(body) > max_size:
                raise BodyTooLarge(
                    f"Request body too large: {len(body)} bytes exceeds limit "
                    f"of {max_size} bytes"
                )
            if not message.get("more_body", False):
                return body


async def parse_json(
    receive: Receive, max_size: int = DEFAULT_MAX_BODY_SIZE
) -> Any | None:
    body_text = (await read_body(receive, max_size)).decode("utf-8")
    if len(body_text):
        return json.loads(body_text)
    return None


async def parse_urlencoded(
    receive: Receive, max_size: int = DEFAULT_MAX_BODY_SIZE
) -> dict[str, Any]:
    body = await read_body(receive, max_size)
    result: dict[str, Any] = {}
    # parse_qsl decodes each name and value once, which is all the encoding
    # they have. Decoding again would turn a literal %41 into an A.
    for k, v in parse.parse_qsl(body.decode("utf-8")):
        if k.endswith("]") and "[" in k:
            values_list = result.get(k, [])
            values_list.append(v)
            result[k] = values_list
        else:
            result[k] = v
    return result


async def parse_multipart(
    receive: Receive, boundary: bytes, max_size: int = DEFAULT_MAX_BODY_SIZE
) -> dict[str, Any]:
    """Parse a multipart/form-data body into fields by name.

    boundary is the Content-Type's boundary parameter, without the leading
    dashes. A part with a filename becomes an Upload, and any other part is
    text. name[] collects every value sent under that name into a list, as
    in a urlencoded form.
    """
    parts: list[tuple[list[tuple[bytes, bytes]], bytearray]] = []
    header: list[bytearray] = []

    def on_part_begin() -> None:
        parts.append(([], bytearray()))

    def on_header_field(data: bytes, start: int, end: int) -> None:
        if not header:
            header.extend([bytearray(), bytearray()])
        header[0] += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header[1] += data[start:end]

    def on_header_end() -> None:
        parts[-1][0].append((bytes(header[0]).lower(), bytes(header[1])))
        header.clear()

    def on_part_data(data: bytes, start: int, end: int) -> None:
        parts[-1][1].extend(data[start:end])

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": on_part_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_part_data": on_part_data,
        },
    )
    size = 0
    while True:
        message = await receive()

        # ASGI servers should only send http.request during body reading
        if message["type"] == "http.request":  # pragma: no branch
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > max_size:
                raise BodyTooLarge(
                    f"Request body too large: {size} bytes exceeds limit "
                    f"of {max_size} bytes"
                )
            parser.write(chunk)
            if not message.get("more_body", False):
                break
    parser.finalize()
    if parser.state != MultipartState.END:
        raise ValueError("Multipart body ended before its closing boundary")

    result: dict[str, Any] = {}
    for headers, content in parts:
        disposition = dict(headers).get(b"content-disposition", b"")
        _, options = parse_options_header(disposition)
        if b"name" not in options:
            continue
        name = options[b"name"].decode("utf-8")
        value: str | Upload
        if b"filename" in options:
            content_type = dict(headers).get(b"content-type")
            value = Upload(
                filename=options[b"filename"].decode("utf-8"),
                content_type=None if content_type is None else content_type.decode(),
                data=bytes(content),
            )
        else:
            value = content.decode("utf-8")
        if name.endswith("]") and "[" in name:
            result.setdefault(name, []).append(value)
        else:
            result[name] = value
    return result


def split_path(path: str) -> tuple[list[str], str] | None:
    """Return the segments to traverse, and the extension that sets the type.

    The extension is taken off the last segment, so /hello.json and
    /hello.txt both refer to root["hello"], and /todos.json is the todos as
    data. A path ending in a slash, such as / or /todos/, is its container's
    index as HTML, for people using browsers: the container's "index" entry,
    or the container itself. Any other path without an extension returns
    None.
    """
    if path.endswith("/"):
        return [*path.split("/")[1:-1], "index"], "html"
    segments = path.split("/")[1:]
    key, dot, extension = segments[-1].rpartition(".")
    if not dot or not key or not extension:
        return None
    return [*segments[:-1], key], extension


def with_content_type(message: dict[str, Any], content_type: str) -> dict[str, Any]:
    """Return a response start with its Content-Type replaced by
    `content_type`."""
    headers = [
        (k, v) for k, v in message.get("headers", []) if k.lower() != b"content-type"
    ]
    headers.insert(0, (b"content-type", content_type.encode("utf8")))
    return {**message, "headers": headers}


# The script that keeps a page's data-live elements up to date. The app
# serves it at /mumulib/live.js when it's given changes.
LIVE_SCRIPT = Path(__file__).parent / "live.js"

# The TypeScript library's browser build: ES modules, with mumulib.mjs for
# everything and a module for each part. Every app serves it at
# /mumulib/browser/. make dist copies it here from ts/dist/browser, so the
# wheel ships the client at the same version as the server. A checkout that
# hasn't been built yet doesn't have it.
BROWSER = Path(__file__).parent / "browser"

# The methods that change published data
MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Methods a browser may send from any page. Every other method is checked to
# make sure it comes from this origin.
SAFE = frozenset({"GET", "HEAD", "OPTIONS"})


def cross_origin(scope: Scope) -> bool:
    """Return whether a browser sent this request from another origin, for
    example a page on another site posting a form here with the visitor's
    cookies.

    Browsers that send Sec-Fetch-Site are trusted: only same-origin, or none
    for something the visitor did directly, like a bookmark, counts as from
    here. Otherwise the Origin header decides: it's from here if its host
    matches the request's Host header. The scheme is ignored, because a
    proxy in front may have changed it. A request with neither header isn't
    from a browser, for example curl or a script, so it isn't a
    cross-origin request in this sense.
    """
    headers: dict[bytes, bytes] = {
        key.lower(): value for key, value in scope["headers"]
    }
    site = headers.get(b"sec-fetch-site")
    if site is not None:
        return site not in (b"same-origin", b"none")
    origin = headers.get(b"origin")
    if origin is None:
        return False
    host = headers.get(b"host")
    origin_host = parse.urlsplit(origin.decode("latin-1")).netloc
    return host is None or origin_host.lower() != host.decode("latin-1").lower()


def request_headers(raw: list[tuple[bytes, bytes]]) -> dict[str, str]:
    """Return a request's headers as text, by lowercase name. A header sent
    more than once has its values joined with ", ", as HTTP reads a repeated
    header."""
    headers: dict[str, str] = {}
    for key, value in raw:
        name, text = key.decode("latin-1").lower(), value.decode("latin-1")
        headers[name] = f"{headers[name]}, {text}" if name in headers else text
    return headers


def _announce_changes(send: Send, changes: EventSource, state: State) -> Send:
    """Wrap send for a request that may change something. Once its response
    succeeds, put the URL of the container it changed on changes.

    Success is any 2xx status, or 303 See Other, which is how a form post
    succeeds. The container is the nearest Located object, such as a
    Resource, that the request reached or passed through, wherever inside
    it the write was made. For example, a POST to /todos.json and a PUT to
    /todos/items/0.json, where items is a list in the Todos resource, both
    announce /todos. A write with no Located object above it announces /.
    The URL is announced when the final body is produced, before it's sent,
    because the change has been made whether or not this client stays to
    hear about it.
    """
    status = 0

    async def announcing_send(message: Message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body" and not message.get(
            "more_body", False
        ):
            # A 303 See Other is how a form post succeeds and sends the
            # browser on. The change was made, as for any 2xx.
            if 200 <= status < 300 or status == 303:
                changes.put(state.get("container", "/"))
        await send(message)

    return announcing_send


def _headers_only(send: Send) -> Send:
    """Wrap send for a HEAD request: send the response start unchanged, end
    the response with an empty body at the first body message, and send
    nothing after that."""
    ended = False

    async def heading(message: Message) -> None:
        nonlocal ended
        if message["type"] == "http.response.start":
            await send(message)
        elif not ended:
            ended = True
            await send({"type": "http.response.body", "body": b"", "more_body": False})

    return heading


def _cache_headers(state: State, result: Any) -> list[tuple[bytes, bytes]] | None:
    """Return ETag and Cache-Control headers for a GET of something stored
    in a file.

    That covers a Persist or anything below it, a Resource's state, a built
    Vite page, or a file in a published directory, including the library's
    browser build. Returns None for anything else, such as computed results
    or data held only in memory.
    """
    file: Path | None = state.get("etag_file") or file_of(result, state)
    if file is None and isinstance(result, Path) and result.is_file():
        file = result
    if state.get("method") != "GET" or file is None or not file.exists():
        return None
    return cache_headers(file)


def _with_headers(send: Send, headers: list[tuple[bytes, bytes]]) -> Send:
    """Wrap send to add headers to a 200 response's start."""

    async def adding_send(message: Message) -> None:
        if message["type"] == "http.response.start" and message["status"] == 200:
            message = {**message, "headers": [*message.get("headers", []), *headers]}
        await send(message)

    return adding_send


def consumers_app(
    root: Any,
    changes: EventSource | None = None,
    data: str | Path = "var/data",
    vite: str | Path | None = None,
    development: bool | None = None,
    multiplex: bool = True,
) -> ASGIApp:
    """Return an ASGI app that publishes root.

    vite is the folder Vite builds its pages into. It's used for each Page
    in root, and for /mumulib-vite/, which the app then handles itself
    before looking in root. In production, Vite's build is served from
    there. If MUMULIB_DEVELOPMENT=1 is set when the app is created, it runs
    in development mode instead, and each Page is requested from Vite's dev
    server. Passing development=True or False overrides the environment,
    for example for an app whose pages are always built.

    data is the folder where each Located object, such as a Resource, keeps
    its file, named after its URL, for example var/data/people/ada.json. A
    relative path is relative to the folder the app is created in.

    The app includes the event stream hub at /mumulib/events.sse, which
    carries all of a page's streams over one connection (see
    mumulib.multiplex), unless multiplex is False.

    If changes is an EventSource, every successful POST, PUT, PATCH, or
    DELETE puts the URL of the container it changed on it, without an
    extension. The container is the nearest Located object, such as a
    Resource, at or above what was written, or / if there is none. The app
    serves this stream read-only at /mumulib/changes.sse, along with
    /mumulib/live.js, the script that uses it to keep a page's data-live
    elements up to date. A page made with tags.page(..., live=True) links
    to that script.

    Everyone who can open the stream hears every change. So an app with
    changes has no secret URLs: a resource at one is announced to everyone
    the first time it's written to.

    The app can be mounted under a prefix, as with Starlette's Mount. It
    routes by the path below the scope's root_path, and a built Page loads
    /mumulib-vite/ under the prefix too. The app's pages should use
    relative URLs. The URLs it announces as changed, and /mumulib/live.js,
    don't include the prefix yet.

    /mumulib/ always belongs to the app, and nothing in root can be reached
    there. /mumulib/browser/ serves the TypeScript library's browser build
    as ES modules, shipped in the wheel. A page can import App and the rest
    from /mumulib/browser/mumulib.mjs without a bundler or npm, always at
    the server's own version.
    """
    data_directory = Path(data).resolve()
    vite_directory = Path(vite).resolve() if vite is not None else None
    if development is None:
        development = os.environ.get("MUMULIB_DEVELOPMENT") == "1"
    # /mumulib/ belongs to the app and is read-only. It holds the browser
    # build and, when changes is given, the change stream and the script
    # that follows it.
    own: dict[str, Any] = {"browser": BROWSER}
    if changes is not None:
        own |= {"changes": changes, "live": LIVE_SCRIPT}
    mumulib = GetOnly(own)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            restore: Callable[[], None] | None = None
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    restore = _close_streams_on_signal(asyncio.get_running_loop())
                    await send({"type": "lifespan.startup.complete"})
                if message["type"] == "lifespan.shutdown":
                    if restore is not None:
                        restore()
                    await send({"type": "lifespan.shutdown.complete"})
                    return

        if scope["type"] == "websocket":
            # Only Vite's hot reloading websocket, proxied in development
            path = scope["path"]
            prefix = scope.get("root_path", "")
            if prefix and path.startswith(prefix):
                path = path[len(prefix) :] or "/"
            if development and path.startswith(VITE_BASE):
                await forward_websocket(scope, receive, send)
            else:
                await send({"type": "websocket.close", "code": 1008})
            return

        assert scope["type"] == "http"
        state = scope["state"]
        # HEAD is GET without the body. Everything that handles GET handles
        # HEAD the same way, with the same status and headers, and only the
        # body is held back.
        head = scope["method"] == "HEAD"
        if head:
            scope = {**scope, "method": "GET"}
            send = _headers_only(send)
        if scope["method"] not in SAFE and cross_origin(scope):
            await send_error_response(
                send,
                403,
                "Forbidden",
                f"A {scope['method']} from another origin is refused",
            )
            return
        if changes is not None and scope["method"] in MUTATING:
            send = _announce_changes(send, changes, state)

        # When the app is mounted under a prefix, Starlette's Mount sets
        # root_path to the prefix and path to the full path. The tree is
        # walked using the path below the prefix. state["url"] is the full
        # path the client requested, including the prefix.
        prefix = scope.get("root_path", "")
        state["url"] = scope["path"]
        state["prefix"] = prefix
        if prefix and scope["path"].startswith(prefix):
            scope = {**scope, "path": scope["path"][len(prefix) :] or "/"}
        state["method"] = scope["method"]
        # The request's headers by lowercase name, with repeated headers
        # joined with ", " as HTTP reads them, and its query string, with
        # each name's values in the order sent
        state["headers"] = request_headers(scope.get("headers", []))
        state["query"] = parse.parse_qs(
            scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True
        )
        # The host the request was sent to, from its Host header
        state["host"] = state["headers"].get("host")
        state["vite"] = vite_directory
        state["development"] = development
        # Vite's URLs aren't in the tree, and their extensions don't set the
        # type
        if (development or vite_directory is not None) and scope["path"].startswith(
            VITE_BASE
        ):
            await serve_vite(scope, send, receive, vite_directory, development)
            return
        parsed = split_path(scope["path"])
        content_type = content_type_for(parsed[1]) if parsed else None
        if parsed is None or content_type is None:
            await send_error_response(
                send,
                404,
                "Not Found",
                f"A URL names its type with an extension: {scope['path']}",
            )
            return
        segments, extension = parsed
        # One URL per type: an index is reached only by its slash, never as
        # index.html or index.json, even at the root
        if segments[-1] == "index" and not scope["path"].endswith("/"):
            await send_error_response(
                send,
                404,
                "Not Found",
                f"An index is its slash, not {scope['path']}",
            )
            return
        state["extension"] = extension
        # Every segment of the path. The segments walked to reach an object
        # are these minus the ones remaining, and they form its URL.
        state["segments"] = segments
        state["data"] = data_directory
        state["content_type"] = content_type
        state["accept"] = [content_type.split(";")[0], "*/*"]

        try:
            typed = False
            for key, value in scope["headers"]:
                if key.lower() == b"content-type":
                    typed = True
                    lowervalue = value.lower().split(b";")[0]
                    # This sets how the body is parsed. The response type
                    # still comes from the URL.
                    if lowervalue == b"application/json":
                        state["parsed_body"] = await parse_json(receive)
                    elif lowervalue == b"application/x-www-form-urlencoded":
                        state["parsed_body"] = await parse_urlencoded(receive)
                    elif lowervalue == b"multipart/form-data":
                        _, options = parse_options_header(value)
                        if b"boundary" not in options:
                            raise ValueError("multipart/form-data with no boundary")
                        state["parsed_body"] = await parse_multipart(
                            receive, options[b"boundary"]
                        )
                    elif scope["method"] in MUTATING:
                        # Refuse a write whose body couldn't be parsed,
                        # instead of passing it on as if it had no body
                        await send_error_response(
                            send,
                            415,
                            "Unsupported Media Type",
                            f"Cannot read a body of {value.decode('latin-1')}",
                        )
                        return
            # Also refuse a write that has a body but no Content-Type.
            # Otherwise it would be handled as having no body, and a PUT
            # would store None. A request with no body at all, such as a
            # POST that just asks for an action, goes ahead.
            if not typed and scope["method"] in MUTATING:
                if await read_body(receive):
                    await send_error_response(
                        send,
                        415,
                        "Unsupported Media Type",
                        "A body with no Content-Type cannot be read",
                    )
                    return
        except BodyTooLarge as exc:
            logger.info("413 for %s %s: %s", scope["method"], scope["path"], exc)
            await send_error_response(
                send, 413, "Payload Too Large", "The request body is too large"
            )
            return
        except ValueError as exc:
            # Malformed JSON or multipart, or a body that isn't UTF-8
            logger.info("400 for %s %s: %s", scope["method"], scope["path"], exc)
            await send_error_response(
                send, 400, "Bad Request", "The request body could not be read"
            )
            return

        try:
            # /mumulib/ belongs to the app, and takes priority over root
            if segments[0] == "mumulib":
                result = await consume(mumulib, segments[1:], state, send)
            else:
                result = await consume(root, segments, state, send)
        except Exception:
            # Handle errors while routing the request
            logger.exception("500 for %s %s", scope["method"], scope["path"])
            await send_error_response(
                send, 500, "Internal Server Error", "The server could not answer"
            )
            return
        # A container's HTML is only at its slash: /todos/, not /todos.html
        if (
            result is not None
            and segments[-1] != "index"
            and content_type.startswith("text/html")
            and is_container(result)
        ):
            result = None
        if result is None:
            await send_error_response(
                send, 404, "Not Found", f"Resource not found: {scope['path']}"
            )
            return

        cache = _cache_headers(state, result)
        if cache is not None:
            if is_fresh(cache[0][1], scope["headers"]):
                await send(
                    {"type": "http.response.start", "status": 304, "headers": cache}
                )
                await send({"type": "http.response.body", "body": b""})
                return
            send = _with_headers(send, cache)

        if isinstance(result, SpecialResponse):
            await send(result.asgi_send_dict)
            result = result.leaf_object
        else:
            first_chunk = True
            try:
                async for chunk in produce(result, state):
                    if first_chunk:
                        if isinstance(chunk, SpecialResponse):
                            # A producer that starts the response itself
                            # still responds with the type the URL asked for
                            await send(
                                with_content_type(chunk.asgi_send_dict, content_type)
                            )
                            leaf = chunk.leaf_object
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": leaf
                                    if isinstance(leaf, bytes)
                                    else str(leaf).encode("utf8"),
                                    "more_body": True,
                                }
                            )
                            # An event stream's writer never ends on its own
                            if chunk.writer is not None and not head:
                                await chunk.writer(send, receive)
                        else:
                            await send(
                                {
                                    "type": "http.response.start",
                                    "status": 200,
                                    "headers": [
                                        (b"content-type", content_type.encode("utf8"))
                                    ],
                                }
                            )
                            # Handle both str and bytes chunks
                            chunk_bytes = (
                                chunk
                                if isinstance(chunk, bytes)
                                else str(chunk).encode("utf8")
                            )
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": chunk_bytes,
                                    "more_body": True,
                                }
                            )
                        first_chunk = False
                        if head:
                            # Send only the headers, and don't wait for a
                            # producer that never ends
                            break
                    else:
                        # Handle both str and bytes chunks
                        chunk_bytes = (
                            chunk
                            if isinstance(chunk, bytes)
                            else str(chunk).encode("utf8")
                        )
                        await send(
                            {
                                "type": "http.response.body",
                                "body": chunk_bytes,
                                "more_body": True,
                            }
                        )
                # Every chunk has been sent. The last message only ends the
                # body, and adds nothing to it.
                result = b""
            except SpecialResponse as special:
                if first_chunk:
                    await send(special.asgi_send_dict)
                    first_chunk = False
                result = special.leaf_object
            except Exception:
                logger.exception("500 for %s %s", scope["method"], scope["path"])
                if first_chunk:
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 500,
                            "headers": [
                                (b"content-type", b"application/json; charset=UTF-8")
                            ],
                        }
                    )
                    first_chunk = False
                result = json.dumps(
                    {
                        "error": "Internal Server Error",
                        "message": "The server could not answer",
                    }
                )

        # Ensure result is bytes
        if isinstance(result, str):
            result_bytes = result.encode("utf8")
        elif isinstance(result, bytes):
            result_bytes = result
        else:
            result_bytes = str(result).encode("utf8")

        await send(
            {
                "type": "http.response.body",
                "body": result_bytes,
                "more_body": False,
            }
        )

    if not multiplex:
        return app
    return multiplexed(app)


# State shared by every event stream, including the hub's. See
# mumulib.streams.
_CLOSE = streams.CLOSE
_open_streams = streams.open_streams
_close = streams.close


def _close_streams() -> None:
    """End every open event stream when the server stops. An event stream
    never ends on its own, and the server waits for open responses to
    finish."""
    for stream in list(_open_streams):
        _open_streams.discard(stream)
        _close(stream)


def _close_streams_on_signal(loop: asyncio.AbstractEventLoop) -> Callable[[], None]:
    """Install SIGINT and SIGTERM handlers that run before the server's own.

    The handler ends every event stream, then passes the signal on. Returns
    a function that undoes the change.

    The server's handler, such as uvicorn's, which is set just before the
    app starts, begins a shutdown that waits for open responses to finish.
    Because the streams are told to end first, they finish, and the wait
    ends right away. Signals only reach the main thread, so called from any
    other thread, this does nothing.
    """
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    previous: dict[int, Any] = {}

    def handler(signum: int, frame: FrameType | None) -> None:
        # A signal handler can run between any two bytecodes, including the
        # event loop's own, so end the streams from the loop, not from here
        loop.call_soon_threadsafe(_close_streams)
        prior = previous[signum]
        if callable(prior):
            prior(signum, frame)
        elif prior != signal.SIG_IGN:
            # Restore the default, or a handler that wasn't set from Python,
            # which the default stands for, as if this handler weren't here
            signal.signal(signum, signal.SIG_DFL)
            signal.raise_signal(signum)

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, handler)

    def restore() -> None:
        for signum, prior in previous.items():
            # Only undo our own handler, not one that something else has
            # set since
            if signal.getsignal(signum) is handler:
                signal.signal(signum, prior)

    return restore


class EventSource:
    """Server-sent events, sent to every listening client.

    Publish it at a .sse URL. Each item put on it is sent as JSON to every
    stream open at that moment.

    Each stream has its own buffer, created when its client connects and
    dropped when it disconnects, so a client hears only what's put after it
    connects. A stream that falls max_backlog items behind, because the
    client stalled or disconnected without saying so, is closed instead of
    buffering forever. A browser's EventSource reconnects on its own.

    For events meant for one user, publish an EventSource for them at a URL
    no one else can guess: {"events": {secrets.token_urlsafe(): ...}}.
    Don't do this in an app with changes= if anything of theirs is written
    to, because the change stream announces every changed resource's URL to
    everyone.

    Call put from the event loop's thread, as with asyncio's queues.
    """

    def __init__(self, max_backlog: int = 1000) -> None:
        self.max_backlog = max_backlog
        self._streams: set[asyncio.Queue[Any]] = set()

    @property
    def listeners(self) -> int:
        """Return how many streams are open right now."""
        return len(self._streams)

    def put(self, item: Any) -> None:
        """Send item as JSON to every stream that's open now.

        A client reads each event's data with JSON.parse, whatever was put:
        a string arrives as a string, and a dict as an object. JSON has no
        raw newlines, so an event is always a single data: line. The item is
        encoded once, here, however many clients are listening. Anything
        without a JSON form raises TypeError here, as it would at a .json
        URL.
        """
        data = json.dumps(item, default=custom_serializer)
        for stream in list(self._streams):
            try:
                stream.put_nowait(data)
            except asyncio.QueueFull:
                # Too far behind to catch up, so tell it to close
                self._streams.discard(stream)
                _open_streams.discard(stream)
                _close(stream)

    async def stream(self, send: Send, receive: Receive) -> None:
        """Send one client's stream from its buffer until the client
        disconnects."""
        buffer: asyncio.Queue[Any] = asyncio.Queue(maxsize=self.max_backlog)
        self._streams.add(buffer)
        _open_streams.add(buffer)
        # A single receive for the whole stream, waiting for the client to
        # disconnect. ASGI only promises an awaitable, so use ensure_future.
        gone = asyncio.ensure_future(_disconnected(receive))
        item: asyncio.Future[Any] | None = None
        try:
            while True:
                item = asyncio.ensure_future(buffer.get())
                done, _ = await asyncio.wait(
                    {item, gone}, return_when=asyncio.FIRST_COMPLETED
                )
                if gone in done:
                    return
                event = item.result()
                if event is _CLOSE:
                    return
                await send(
                    {
                        "type": "http.response.body",
                        "body": f"data: {event}\n\n".encode(),
                        "more_body": True,
                    }
                )
        finally:
            # Whether the client disconnected, the stream was closed, or the
            # server is shutting down, leave nothing of this stream behind
            self._streams.discard(buffer)
            _open_streams.discard(buffer)
            gone.cancel()
            if item is not None:
                item.cancel()


_disconnected = streams.disconnected


async def _produce_eventsource(
    thing: EventSource, state: State
) -> AsyncIterator[SpecialResponse]:
    yield SpecialResponse(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream; charset=UTF-8"),
                (b"cache-control", b"no-cache"),
            ],
        },
        b"event: ping\ndata: {}\n\n",
        thing.stream,
    )


# An event stream has only one form: at .sse. Any other type returns Not
# Found.
add_producer(EventSource, _produce_eventsource, "text/event-stream")
