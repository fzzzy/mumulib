"""\
@file consumers.py
@author Donovan Preston

Copyright (c) 2007, Linden Research, Inc.
Copyright (c) 2024-2026, Donovan Preston

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
"""

import asyncio
import json
import os
import sys
import tempfile
import weakref
from collections.abc import AsyncIterator, Callable, Iterable
from io import BufferedReader, TextIOWrapper
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast
from urllib.parse import quote

from mumulib.mumutypes import (
    Chunk,
    Consumer,
    NotFoundResponse,
    Send,
    SpecialResponse,
    State,
)
from mumulib.producers import (
    add_producer,
    can_produce,
    container_url,
    custom_serializer,
    directory_listing,
    listing,
    produce,
    produce_path,
)

# The public API: walking into an object, registering how to walk into a
# new type, and guarding an object as read-only or without an index. The
# built-in consumers and their limits are private to this module.
__all__ = [
    "consume",
    "add_consumer",
    "GetOnly",
    "RefuseIndex",
    "Located",
    "Aliased",
]

_consumer_adapters: dict[type[Any], Consumer] = {}

# Security constants
MAX_LIST_INDEX = sys.maxsize // 2  # Reasonable upper bound for list indices
MAX_KEY_LENGTH = 1000  # Maximum length for dictionary keys to prevent DoS


def sanitize_dict_key(key: str) -> str:
    """Sanitize a dictionary key for security.

    Args:
        key (str): The dictionary key to sanitize (expected to be a string from
            URL path segments).

    Returns:
        str: The sanitized key.

    Raises:
        ValueError: If the key is invalid or too long.
    """
    if len(key) > MAX_KEY_LENGTH:
        raise ValueError(
            f"Dictionary key too long: {len(key)} characters exceeds limit of "
            f"{MAX_KEY_LENGTH}"
        )

    # Remove any null bytes which could cause issues
    if "\x00" in key:
        raise ValueError("Dictionary key contains null bytes")

    return key


def validate_list_index(index_str: str) -> int:
    """Validate and convert a string to a safe list index.

    Each element has exactly one URL, so an index has only one spelling: 0,
    or ASCII digits without a leading zero. int() accepts -1, 01, +1, " 1",
    1_0, and non-ASCII digits, but none of them is a valid index here.

    Args:
        index_str (str): The string representation of an index.

    Returns:
        int: The validated integer index.

    Raises:
        ValueError: If the index is invalid or out of safe bounds.
    """
    canonical = index_str.isascii() and index_str.isdigit()
    if not canonical or (index_str.startswith("0") and index_str != "0"):
        raise ValueError(f"Invalid integer index: {index_str}")
    index = int(index_str)

    if index > MAX_LIST_INDEX:
        raise ValueError(f"Index {index} out of safe bounds [0, {MAX_LIST_INDEX}]")

    return index


# Which types are containers: True, False, or a function to call on the
# thing, for types where only some instances are containers
_containers: dict[type[Any], bool | Callable[[Any], bool]] = {}

# Types that handle every method at their own URL, as a Resource does
_own_methods: set[type[Any]] = set()


def add_consumer(
    adapter_for_type: type[Any],
    conv: Consumer,
    container: bool | Callable[[Any], bool] = False,
    own_methods: bool = False,
) -> None:
    """Register a consumer function for a specific data type.

    Args:
        adapter_for_type (type): The type of data structure this consumer can handle.
        conv (coroutine): An async function with signature
            (parent, segments, state, send) that returns the resolved object or None.
        container: Whether things of this type are containers: they have
            entries that URLs lead into, they're served whole at their slash
            as HTML and at their name as data, and RefuseIndex hides them
            whole. True, False, or a function called on each thing; for
            example, a Path is a container if it's a directory.
        own_methods: Whether things of this type handle every method at
            their own URL themselves, as a Resource does. The container
            they're in passes them the request instead of writing or
            refusing it, so a PUT to one is theirs to handle, not a
            replacement.
    """
    _consumer_adapters[adapter_for_type] = conv
    _containers[adapter_for_type] = container
    if own_methods:
        _own_methods.add(adapter_for_type)
    else:
        _own_methods.discard(adapter_for_type)


def answers_own_methods(thing: object) -> bool:
    """Return whether a thing handles every method at its own URL, as set
    when its type was registered with add_consumer."""
    return type(thing) in _own_methods


def _own_handler(parent: Any, segment: str) -> Any | None:
    """Return the entry at segment if it handles its own methods, or else
    None.

    What a container does at the last segment, whether writing, deleting,
    or refusing, applies to its plain entries. An entry that handles its own
    methods is passed the request instead, whatever the method.
    """
    try:
        if isinstance(parent, (list, tuple)):
            items = cast(list[Any] | tuple[Any, ...], parent)
            index = validate_list_index(segment)
            entry = items[index] if index < len(items) else None
        else:
            entry = cast(dict[str, Any], parent).get(sanitize_dict_key(segment))
    except ValueError:
        return None
    return entry if answers_own_methods(entry) else None


class Located:
    """A published object that knows its own URL, such as a Resource, or
    anything else whose state is kept in a file named after its URL.

    It learns its URL from the path of the first request that reaches it,
    and keeps it. For example, /people/ada.html, /people/ada.json, and
    anything below them all give /people/ada, and an object reached as an
    index, at its slash, gets /people/. Until then, url is None. An object
    has exactly one URL: reaching it by a second URL raises Aliased, a 500.

    Its file is named after its URL in the app's data folder, for example
    var/data/people/ada.json. An index uses index.json in its container's
    folder, for example var/data/people/index.json. Then load is awaited
    once, before the request continues, so the object can read its file.
    Here, load does nothing.
    """

    url: str | None = None
    file: Path | None = None
    # Whether reads at and below this object come from its file, and so are
    # cached with an ETag from the file. True for a Persist, but not for a
    # Resource, which computes its responses.
    cached = False

    def cached_for(self, segments: list[str], state: State) -> bool:
        """Return whether this request, with segments remaining, reads from
        the file and so is cached by it. Defaults to cached."""
        return self.cached

    async def load(self) -> None:
        """Called once, when a request first reaches the object, after url
        and file are set."""


class Aliased(Exception):
    """A Located object reached by a second URL. Its file and its change
    announcements are named after its URL, so it can have only one."""

    def __init__(self, thing: Located, url: str) -> None:
        super().__init__(
            f"{type(thing).__name__} at {thing.url} was reached as {url}: "
            "an object is published at one URL"
        )


def url_of(walked: list[str]) -> str:
    """Return the URL that the walked segments reach, without an extension.
    An index, where the last segment is index, is its container's slash."""
    if walked and walked[-1] == "index":
        return "/" + "".join(f"{segment}/" for segment in walked[:-1])
    return "/" + "/".join(walked)


def file_for(data: Path, url: str) -> Path:
    """Return the path of the file for the Located object at url, inside
    data: its URL plus .json, or index.json for a URL ending in a slash. The
    path is never outside data."""
    name = f"{url}index" if url.endswith("/") else url
    file = data / f"{name.lstrip('/')}.json"
    if not file.resolve().is_relative_to(data.resolve()):
        raise ValueError(f"{url} names a file outside {data}")
    return file


def write_atomically(file: Path, text: str) -> None:
    """Write text to file completely or not at all.

    The text goes to a temporary file next to it, which is flushed to disk
    and then renamed over the original. A reader, or the next start after a
    crash, sees either the old file or the new one, never part of one.
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, file)
    except BaseException:
        os.unlink(temporary)
        raise


# A lock for each file being written, kept while anything holds or awaits it
_writing: weakref.WeakValueDictionary[Path, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


async def write_file(file: Path, text: str) -> None:
    """Run write_atomically in a thread, so the event loop keeps responding
    while the disk is written and flushed.

    Writes to one file happen one at a time, in the order they were
    requested, because an asyncio.Lock is first come, first served. So a
    slow write can't finish after a later one and leave older text in the
    file. Make text on the event loop before awaiting this, so it captures
    the state at that moment.
    """
    lock = _writing.get(file)
    if lock is None:
        lock = _writing[file] = asyncio.Lock()
    async with lock:
        await asyncio.to_thread(write_atomically, file, text)


def _read(file: Path) -> str | None:
    try:
        return file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


async def read_file(file: Path) -> str | None:
    """Read a file's text in a thread, or return None if there's no such
    file."""
    return await asyncio.to_thread(_read, file)


async def _locate(thing: Located, segments: list[str], state: State) -> None:
    # The walked segments are the request's segments minus those remaining
    walked = state.get("segments")
    if walked is None:
        return
    url = url_of(walked[: len(walked) - len(segments)])
    if thing.url is None:
        thing.url = url
        data = state.get("data")
        if data is not None:
            thing.file = file_for(data, url)
        await thing.load()
    elif thing.url != url:
        raise Aliased(thing, url)
    # The deepest Located object reached so far. A write here changes it,
    # and if it's cached, its file decides whether a read is fresh.
    state["container"] = url
    state["etag_file"] = thing.file if thing.cached_for(segments, state) else None


def answer(
    status: int, headers: list[tuple[bytes, bytes]] | None = None, body: bytes = b""
) -> SpecialResponse:
    """Return a response without a body, such as the result of a write."""
    return SpecialResponse(
        {"type": "http.response.start", "status": status, "headers": headers or []},
        body,
    )


def refuse(allow: str) -> SpecialResponse:
    """Return 405, listing the methods that are allowed here."""
    return answer(
        405,
        [(b"content-type", b"text/plain"), (b"allow", allow.encode())],
        b"Method not allowed",
    )


async def consume(
    parent: object, segments: list[str], state: State, send: Send
) -> Any | None:
    """Traverse a nested data structure by following a list of path segments.

    If no segments remain, returns the current parent. Otherwise, attempts to find
    an appropriate consumer for the current parent's type and delegates traversal
    to it. If no matching consumer is found, returns None.

    Args:
        parent (any): The current data structure node to be traversed.
        segments (list[str]): The remaining path segments to follow.
        state (dict): A dictionary for request-specific state.
        send (coroutine): ASGI send function to send responses if needed.

    Returns:
        any or None: The object found at the end of the traversal, or None if not found.
    """
    if isinstance(parent, Located):
        await _locate(parent, segments, state)
    _walked(parent, segments, state)
    if not segments:
        return parent
    state["remaining"] = segments

    parent_type = type(parent)
    if parent_type in _consumer_adapters:
        return await _consumer_adapters[parent_type](parent, segments, state, send)

    return None


async def consume_tuple(
    parent: tuple[Any, ...], segments: list[str], state: State, send: Send
) -> Any | None:
    """Traverse a tuple using the first segment as an integer index.

    If the only segment is index, returns the tuple itself. Otherwise, attempts
    to interpret the segment as an integer and return the corresponding element.
    Returns None if the index is invalid.

    Args:
        parent (tuple): The current tuple.
        segments (list[str]): Path segments, where segments[0] should be an
            integer index, or index for the tuple itself.
        state (dict): Request-specific state.
        send (coroutine): ASGI send function.

    Returns:
        any or None: The resolved object or None if invalid.
    """
    if len(segments) == 1 and state["method"] != "GET":
        own = _own_handler(parent, segments[0])
        if own is not None:
            return await consume(own, [], state, send)
        return refuse("GET, HEAD")
    child: Any
    try:
        # index, as the last segment, is the collection itself
        if len(segments) == 1 and segments[0] == "index":
            child = parent
        else:
            index = validate_list_index(segments[0])
            child = parent[index]
    except IndexError, ValueError:
        return None
    return await consume(child, segments[1:], state, send)


add_consumer(tuple, consume_tuple, container=True)


async def consume_list(
    parent: list[Any], segments: list[str], state: State, send: Send
) -> Any:
    """Traverse a list using the first segment as an integer index, or 'last'
    for appending.
    Supports GET, PUT, and DELETE methods:
      - GET: Return the requested element (if index is valid).
      - PUT: Replace an existing element at the given index, 204 No Content
        (201 Created if it had been deleted), or
        append a new element if 'last' is used, 201 Created with its URL in
        Location. If the index doesn't exist and isn't 'last', return 403.
      - DELETE: Leave None in the element's place and return 204 No
        Content, so it isn't found and no other element's URL changes, or
        return 404 if there was nothing there. A PUT to its index brings it
        back, with 201.

    Args:
        parent (list): The current list.
        segments (list[str]): Path segments, where segments[0] is an index or
            'last', or index for the list itself.
        state (dict): Request-specific state, expected to have at least:
            - "method" (str): The HTTP method (e.g., GET, PUT, DELETE)
            - "parsed_body" (optional): The body to be used for PUT
            - "url" (optional): The base URL of the request, for forming the
              Location header
        send (coroutine): ASGI send function for sending responses if needed.

    Returns:
        any or None: The resolved object on GET or traversal, or None if not found.
    """
    if len(segments) == 1:
        method = state.get("method", "GET").upper()
        index_str = segments[0]
        own = _own_handler(parent, index_str) if method != "GET" else None
        if own is not None:
            return await consume(own, [], state, send)

        if method == "PUT" and index_str == "last":
            # Append new element
            parent.append(state.get("parsed_body", None))
            # The new element's own URL: /todos/last.json appends, and the
            # new element is at /todos/3.json
            base = state.get("url", "").rpartition("/")[0]
            extension = state.get("extension")
            suffix = f".{extension}" if extension else ""
            location = f"{base}/{len(parent) - 1}{suffix}"
            return answer(201, [(b"location", location.encode("utf-8"))])
        if method in ("PUT", "DELETE"):
            try:
                segnum = validate_list_index(index_str)
            except ValueError:
                return None
            if segnum >= len(parent):
                if method == "DELETE":
                    return None
                return answer(
                    403,
                    [(b"content-type", b"text/plain")],
                    b"Not allowed to put to nonexistant list element.  Use last.",
                )
            # Nothing moves: a deleted element leaves None in its place, which
            # returns Not Found, and every other element keeps its URL. A PUT
            # there brings it back.
            found = parent[segnum] is not None
            if method == "DELETE":
                if not found:
                    return None
                parent[segnum] = None
                return answer(204)
            parent[segnum] = state.get("parsed_body", None)
            return answer(204 if found else 201)
    # If we get here, we either haven't done PUT/DELETE, or the path continues.
    return await consume_tuple(tuple(parent), segments, state, send)


add_consumer(list, consume_list, container=True)


async def _consume_immutabledict(
    parent: MappingProxyType[str, Any], segments: list[str], state: State, send: Send
) -> Any | None:
    """Traverse a dictionary by treating the first segment as a key.

    If the only segment is index, returns the "index" entry or else the
    dictionary itself. Otherwise, returns
    the value corresponding to the key. If the key does not exist, returns None.

    Args:
        parent (dict): The current dictionary.
        segments (list[str]): Path segments, where segments[0] should be a
            dictionary key, or index for its "index" entry or itself.
        state (dict): Request-specific state.
        send (coroutine): ASGI send function.

    Returns:
        any or None: The resolved object or None if the key does not exist.
    """
    if len(segments) == 1 and state["method"] != "GET" and state["method"] != "POST":
        own = _own_handler(parent, segments[0])
        if own is not None:
            return await consume(own, [], state, send)
        return refuse("GET, HEAD, POST")
    child: Any
    try:
        # index, as the last segment, is the dict's "index" entry if it has
        # one, or else the dict itself. Anywhere else, it's an ordinary key.
        if len(segments) == 1 and segments[0] == "index" and "index" not in parent:
            child = parent
        else:
            key = sanitize_dict_key(segments[0])
            child = parent[key]
    except KeyError, ValueError:
        return None
    return await consume(child, segments[1:], state, send)


add_consumer(MappingProxyType, _consume_immutabledict, container=True)


async def consume_dict(
    parent: dict[str, Any], segments: list[str], state: State, send: Send
) -> Any:
    """Traverse a dictionary by treating the first segment as a key.
    Supports GET, PUT, and DELETE methods:
    - GET: Return the requested value.
    - PUT: Insert the value at the given key, 201 Created, or replace the
      one there, 204 No Content.
    - DELETE: Remove the key, 204 No Content, or 404 if it is not there.

    Args:
        parent (dict): The current dictionary.
        segments (list[str]): Path segments, where segments[0] is a dictionary
            key, or index.
        state (dict): Request-specific state, expected to have at least:
            - "method" (str): The HTTP method (e.g., GET, PUT, DELETE)
            - "parsed_body" (optional): The body to be used for PUT
        send (coroutine): ASGI send function.

    Returns:
        any or None: The resolved object on GET or traversal, or None if the key
            does not exist.
    """
    if len(segments) == 1:
        method = state.get("method", "GET").upper()

        try:
            key = sanitize_dict_key(segments[0])
        except ValueError:
            return None
        own = _own_handler(parent, key) if method != "GET" else None
        if own is not None:
            return await consume(own, [], state, send)

        if method == "PUT":
            # Created if it wasn't there before: missing, or None
            created = parent.get(key) is None
            parent[key] = state.get("parsed_body", None)
            return answer(201 if created else 204)

        elif method == "DELETE":
            if key not in parent:
                return None
            del parent[key]
            return answer(204)

    # If we get here, we either are doing a GET or traversing deeper.
    return await _consume_immutabledict(MappingProxyType(parent), segments, state, send)


add_consumer(dict, consume_dict, container=True)


class GetOnly:
    """An object published read-only.

    consumers_app publishes for both reading and writing, on purpose: PUT
    writes an entry of a dict or list, and DELETE removes one. An object
    wrapped in GetOnly passes GET on to what it wraps, and answers any other
    method with 405 Method Not Allowed, at any depth below it:

        consumers_app(GetOnly(root))              # the whole site, read-only
        consumers_app({"notes": notes, "about": GetOnly(about)})

    It guards what's reached through it, not its own place in its parent.
    In the example above, the unguarded dict handles PUT /about.json, which
    would replace the entry. To prevent that too, guard the parent or the
    root.
    """

    def __init__(self, wrapped: Any) -> None:
        self.wrapped = wrapped


# GetOnly's response to any method other than GET
_ONLY_GET = SpecialResponse(
    {
        "type": "http.response.start",
        "status": 405,
        "headers": [
            (b"allow", b"GET, HEAD"),
            (b"content-type", b"text/plain; charset=UTF-8"),
        ],
    },
    b"Only GET\n",
)


async def _consume_get_only(
    parent: GetOnly, segments: list[str], state: State, send: Send
) -> Any:
    if state.get("method", "GET").upper() != "GET":
        return _ONLY_GET
    return await consume(parent.wrapped, segments, state, send)


async def _produce_get_only(thing: GetOnly, state: State) -> AsyncIterator[Chunk]:
    # A request for GetOnly itself, such as /about.json above, gets what it
    # wraps
    async for chunk in produce(thing.wrapped, state):
        yield chunk


add_consumer(GetOnly, _consume_get_only, container=lambda g: is_container(g.wrapped))
add_producer(GetOnly, _produce_get_only)


async def _consume_directory(
    parent: Path, segments: list[str], state: State, send: Send
) -> Any:
    """Walk into a directory, where each segment names an entry.

    The server removes the extension from the last segment to get the type,
    and it's added back here as part of the file name, so /static/app.min.js
    is static/app.min.js. The directory's slash serves its index.html if it
    has one, or else the directory itself, which as HTML is a listing of its
    contents. As JSON, at /static.json, the listing is data, and a
    subdirectory is at /static/sub.json. Use RefuseIndex to turn off
    listings.

    Only files inside the directory are served: .., hidden names such as
    .git or .env, and symlinks that lead outside all return Not Found. A
    directory is only read, never written, so any method other than GET is
    refused.
    """
    if not parent.is_dir():
        return None
    if state.get("method", "GET").upper() != "GET":
        return _ONLY_GET
    name = segments[0]
    if len(segments) == 1 and state.get("extension"):
        name = f"{name}.{state['extension']}"
    if not name or name.startswith(".") or "/" in name or "\\" in name:
        return None
    child = parent / name
    if not child.exists() and len(segments) == 1:
        # The directory's slash: its index.html, or else the directory
        if segments[0] == "index":
            return parent
        # A subdirectory as data: /static/sub.json
        if state.get("extension") != "html" and (parent / segments[0]).is_dir():
            child = parent / segments[0]
    if not child.exists() or not child.resolve().is_relative_to(parent.resolve()):
        return None
    return await consume(child, segments[1:], state, send)


# As with the producer, register the platform's own Path class, by exact
# type
add_consumer(type(Path()), _consume_directory, container=Path.is_dir)


class RefuseIndex:
    """An object whose index returns Not Found.

    By default, a container is served whole: at its slash, as its "index"
    entry or itself, and at its name as data, such as a dict as JSON or a
    directory's listing. Wrapped in RefuseIndex, neither is found at any
    depth below it, nor is the object itself, and no whole container can be
    written there either: replaced, removed, or created. Only things that
    aren't containers are served, which for a directory means its files.
    Its entries can still be written.

        consumers_app({"static": RefuseIndex(Path("static"))})
    """

    def __init__(self, wrapped: Any) -> None:
        self.wrapped = wrapped


async def _consume_refuse_index(
    parent: RefuseIndex, segments: list[str], state: State, send: Send
) -> Any:
    if segments[-1] == "index":
        return None
    method = state.get("method", "GET").upper()
    if method != "GET":
        # A write happens during the walk, in the parent's consumer, so first
        # find its target by walking to it as a read. Nothing below can
        # handle a whole container: not replacing or removing one, and not
        # creating one where there was none.
        target = await consume(
            parent.wrapped, segments, {**state, "method": "GET"}, send
        )
        putting_one = method == "PUT" and is_container(state.get("parsed_body"))
        if is_container(target) or putting_one:
            return None
    found = await consume(parent.wrapped, segments, state, send)
    # A whole container below it, such as a directory's listing or a dict's
    # JSON, counts as an index too, at its name as data
    return None if is_container(found) else found


async def _produce_refuse_index(
    thing: RefuseIndex, state: State
) -> AsyncIterator[Chunk]:
    # A request for the wrapper itself: refused if it wraps a container,
    # or else served as what it wraps
    if is_container(thing.wrapped):
        raise NotFoundResponse()
    async for chunk in produce(thing.wrapped, state):
        yield chunk


def is_container(thing: object) -> bool:
    """Return whether a thing has entries that URLs lead into, and so has an
    index.

    This follows how its type was registered with add_consumer. A container
    has one URL per type: its slash, /todos/, as HTML, and its name, such as
    /todos.json, for anything else. Never /todos.html, and never index.<ext>
    spelled out.
    """
    answer = _containers.get(type(thing), False)
    return answer(thing) if callable(answer) else answer


add_consumer(
    RefuseIndex,
    _consume_refuse_index,
    container=lambda r: is_container(r.wrapped),
)
add_producer(RefuseIndex, _produce_refuse_index)


def _entry_url(base: str, name: str, value: Any) -> str | None:
    """Return the URL of a container's entry, for its listing, or None if it
    can't be reached.

    A container is at its slash. A file is at its own extension, the only
    type it's served as, so a file without an extension can't be reached.
    Text, a string or a number, is linked as .txt. Things with only a JSON
    form, such as True, False, or a Persist, are linked as .json. Anything
    else is linked as HTML. Entries that would return Not Found aren't
    listed, and neither is None.
    """
    if not name or "/" in name or name == "index":
        return None
    if is_container(value):
        return f"{base}{quote(name)}/"
    if value is None:
        return None
    if not can_produce(value, "text/html"):
        if can_produce(value, "text/plain"):
            return f"{base}{quote(name)}.txt"
        if can_produce(value, "application/json"):
            return f"{base}{quote(name)}.json"
        return None
    filename = getattr(value, "name", None)
    if isinstance(value, (TextIOWrapper, BufferedReader, Path)) and isinstance(
        filename, str
    ):
        suffix = Path(filename).suffix
        return f"{base}{quote(name)}{suffix}" if suffix else None
    return f"{base}{quote(name)}.html"


def _walked(thing: Any, segments: list[str], state: State) -> None:
    # Each object the request reached or passed through, with its URL. A
    # listing's parent comes from these.
    walked = state.get("segments")
    if walked is not None:
        url = url_of(walked[: len(walked) - len(segments)]).rstrip("/") or "/"
        state.setdefault("walked", []).append((thing, url))


def parent_link(state: State) -> str | None:
    """Return the URL for a listing's Parent Directory link.

    The parent is the last object passed through above the listed one. A
    container is at its slash, which includes a resource with a
    child_index, whose page is there. Anything else with HTML is at its
    .html, like a resource's page. Returns None at the root, or when the
    parent has no page to show.
    """
    listed = container_url(state.get("url", "/")).rstrip("/") or "/"
    if listed == "/":
        return None
    for thing, url in reversed(state.get("walked", [])):
        if url == listed:
            continue
        if is_container(thing) or getattr(thing, "child_index", None) is not None:
            return url if url == "/" else f"{url}/"
        if can_produce(thing, "text/html"):
            return f"{url}.html"
        return None
    return None


async def _produce_path_html(thing: Path, state: State) -> AsyncIterator[Chunk]:
    """Produce a file, or a directory as a list of links to its contents."""
    if not thing.is_dir():
        async for chunk in produce_path(thing, state):
            yield chunk
        return
    base = container_url(state.get("url", "/"))
    links = [
        (name, base + quote(name) + ("/" if is_dir else ""))
        for name, is_dir in directory_listing(thing)
    ]
    yield listing(links, state, parent_link(state))


add_producer(type(Path()), _produce_path_html, "text/html")


async def _produce_container_html(thing: Any, state: State) -> AsyncIterator[Chunk]:
    """Produce a container without an "index" entry, at its slash, as a list
    of links to its contents, like a directory's."""
    entries = cast(
        Iterable[tuple[Any, Any]],
        thing.items()
        if isinstance(thing, (dict, MappingProxyType))
        else enumerate(thing),
    )
    base = container_url(state.get("url", "/"))
    links: list[tuple[str, str]] = []
    for key, value in entries:
        url = _entry_url(base, str(key), value)
        if url is not None:
            links.append((str(key), url))
    yield listing(links, state, parent_link(state))


for _container_type in (dict, MappingProxyType, list, tuple):
    add_producer(_container_type, _produce_container_html, "text/html")


def _entries(value: Any) -> Iterable[tuple[str, Any]] | None:
    """Return a plain container's entries, keyed as their URLs name them,
    or None for anything else."""
    if isinstance(value, (dict, MappingProxyType)):
        return ((str(k), v) for k, v in cast(dict[Any, Any], value).items())
    if isinstance(value, (list, tuple)):
        items = cast(list[Any] | tuple[Any, ...], value)
        return ((str(i), v) for i, v in enumerate(items))
    return None


def plain(value: Any, where: str) -> None:
    """Refuse a resource's state, or a persist's document, that contains a
    resource or persist.

    State must be plain JSON, and a container inside a container isn't
    supported yet (see design/state-sync.md, decision 14). The TypeError
    names the location, as where/key/key.
    """
    if isinstance(value, Located):
        raise TypeError(
            f"{where} is a {type(value).__name__}: a resource's state, or a "
            "persist's document, holds no resource or persist"
        )
    entries = _entries(value)
    for key, entry in entries or ():
        plain(entry, f"{where}/{key}")


def linked(value: Any, base: str, extension: str = "json") -> Any:
    """Return value with each resource or persist in it replaced by its own
    URL, with the given extension, as a plain string based on its place
    below base."""
    entries = _entries(value)
    if entries is None:
        return value
    result = {
        key: f"{base}{quote(key)}.{extension}"
        if isinstance(entry, Located)
        else linked(entry, f"{base}{quote(key)}/", extension)
        for key, entry in entries
    }
    if isinstance(value, (list, tuple)):
        return list(result.values())
    return result


async def _produce_container_json(thing: Any, state: State) -> AsyncIterator[Chunk]:
    """Produce a plain container as JSON, with each resource or persist in
    it replaced by its URL, for a client to bind. For example, /people.json
    is {"ada": "/people/ada.json", ...}."""
    base = container_url(state.get("url", "/"))
    yield json.dumps(linked(thing, base), default=custom_serializer)


for _container_type in (dict, MappingProxyType, list, tuple):
    add_producer(_container_type, _produce_container_json, "application/json")
