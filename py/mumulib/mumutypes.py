import mimetypes
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

# The public API: the ASGI types that mumulib's signatures use, the
# responses a consumer or producer can return or raise, and the mapping from
# file extension to content type.
__all__ = [
    "Message",
    "Scope",
    "Receive",
    "Send",
    "ASGIApp",
    "State",
    "Upload",
    "Writer",
    "Chunk",
    "Consumer",
    "Producer",
    "SpecialResponse",
    "HTTPResponse",
    "BadRequestResponse",
    "NotFoundResponse",
    "MethodNotAllowedResponse",
    "CreatedResponse",
    "SeeOtherResponse",
    "CONTENT_TYPES",
    "content_type_for",
]

# The parts of ASGI that mumulib uses. Messages and scopes are plain dicts
# whose keys depend on their "type", so their values are typed Any.
type Message = dict[str, Any]
type Scope = dict[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]
type ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

# Per-request state shared by the consumers and producers: "method", "url",
# "accept", "parsed_body", "remaining".
type State = dict[str, Any]


@dataclass(frozen=True)
class Upload:
    """A file uploaded in a multipart form.

    It appears in parsed_body under the form field's name. It holds the
    filename and content type the client sent, and the file's exact bytes.
    """

    filename: str
    content_type: str | None
    data: bytes


# Streams the rest of a response after a SpecialResponse has started it.
type Writer = Callable[[Send, Receive], Awaitable[None]]


# What a producer yields: text, raw bytes, or a SpecialResponse that sets the
# status and headers itself.
type Chunk = str | bytes | SpecialResponse

# A consumer resolves one step of a path: (parent, segments, state, send).
type Consumer = Callable[[Any, list[str], State, Send], Awaitable[Any]]

# A producer renders an object as a stream of chunks: (thing, state).
type Producer = Callable[[Any, State], AsyncIterator[Chunk]]


class SpecialResponse(Exception):
    def __init__(
        self,
        asgi_send_dict: dict[str, Any],
        leaf_object: Any,
        writer: Writer | None = None,
    ) -> None:
        self.asgi_send_dict: dict[str, Any] = asgi_send_dict
        self.leaf_object: Any = leaf_object
        self.writer: Writer | None = writer


class HTTPResponse(SpecialResponse):
    def __init__(self, code: int, body: str) -> None:
        SpecialResponse.__init__(
            self,
            {
                "type": "http.response.start",
                "status": code,
                "headers": [
                    (b"content-type", b"text/plain"),
                ],
            },
            body,
        )


class BadRequestResponse(HTTPResponse):
    def __init__(self) -> None:
        HTTPResponse.__init__(self, 400, "Bad Request")


class NotFoundResponse(HTTPResponse):
    def __init__(self) -> None:
        HTTPResponse.__init__(self, 404, "Not Found")


class MethodNotAllowedResponse(HTTPResponse):
    def __init__(self) -> None:
        HTTPResponse.__init__(self, 405, "Method Not Allowed")


class CreatedResponse(HTTPResponse):
    def __init__(self) -> None:
        HTTPResponse.__init__(self, 201, "Created")


class SeeOtherResponse(SpecialResponse):
    def __init__(self, redirect_to: str) -> None:
        SpecialResponse.__init__(
            self,
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"location", redirect_to.encode("utf8")),
                ],
            },
            "",
        )


# A response's content type comes only from its URL's extension, never from
# the request's headers, so no response varies by header. These are the
# extensions that mumulib's producers handle. Any other extension is looked
# up in Python's own table, and one that isn't there returns Not Found.
CONTENT_TYPES = {
    "json": "application/json",
    "html": "text/html",
    "txt": "text/plain",
    "sse": "text/event-stream",
    # application/xml, as RFC 7303 recommends, rather than Python's text/xml
    "xml": "application/xml",
}

# Python's built-in table of types only. By default, the mimetypes module
# also reads system files such as /etc/mime.types the first time it guesses
# a type, so the result depended on the machine and on what had run before.
# This table gives the same answer everywhere.
_TYPES = mimetypes.MimeTypes(filenames=())


def content_type_for(extension: str) -> str | None:
    """Return the Content-Type for an extension, including the charset, or
    None if it has no type."""
    extension = extension.lower()
    mime = CONTENT_TYPES.get(extension) or _TYPES.types_map[True].get(f".{extension}")
    if mime is None:
        return None
    if mime.startswith("text/") or mime in (
        "application/json",
        "application/xml",
        "text/javascript",
    ):
        return f"{mime}; charset=UTF-8"
    return mime
