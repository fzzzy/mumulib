"""\
@file producers.py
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

import html
import inspect
import json
from collections.abc import AsyncGenerator, Callable, Iterable
from io import BufferedReader, TextIOWrapper
from pathlib import Path, PurePath
from types import (
    BuiltinFunctionType,
    FunctionType,
    GeneratorType,
    MappingProxyType,
    MethodType,
    MethodWrapperType,
)
from typing import Any, cast
from urllib.parse import quote

import aiofiles

from mumulib import mumutypes
from mumulib.mumutypes import Chunk, Producer, State

# The public API: turning an object into a response, and registering how to
# turn a new type. The built-in producers are private to this module.
__all__ = [
    "produce",
    "add_producer",
    "add_json_form",
]


# JSON forms for types that JSON can't hold directly, looked up by exact
# type, like producers and consumers
_json_forms: dict[type[Any], Callable[[Any], Any]] = {}


def add_json_form(adapter_for_type: type[Any], to_json: Callable[[Any], Any]) -> None:
    """Register how to turn a type into JSON.

    to_json(thing) must return something JSON can hold, for example
    add_json_form(datetime, datetime.isoformat). It's used wherever such a
    value appears, at the top level or deep inside a dict or list.
    """
    _json_forms[adapter_for_type] = to_json


def custom_serializer(obj: object) -> Any:
    to_json = _json_forms.get(type(obj))
    if to_json is not None:
        return to_json(obj)
    if isinstance(obj, MappingProxyType):
        # isinstance can't recover the proxy's type parameters.
        return dict(cast(MappingProxyType[str, Any], obj))
    # Any other type without a JSON form is an error, not a silent null
    raise TypeError(f"a {type(obj).__name__} has no JSON form")


_producer_adapters: dict[str, dict[type[Any], Producer]] = {}


def add_producer(
    adapter_for_type: type[Any], conv: Producer, mime_type: str = "*/*"
) -> None:
    if mime_type not in _producer_adapters:
        _producer_adapters[mime_type] = {}
    _producer_adapters[mime_type][adapter_for_type] = conv


async def produce(thing: object, state: State) -> AsyncGenerator[Chunk]:
    thing_type = type(thing)
    for content_type in state["accept"]:
        adapter = _producer_adapters.get(content_type, {}).get(thing_type)
        if adapter:
            async for chunk in adapter(thing, state):
                yield chunk
            return
    if isinstance(thing, FunctionType):
        async for chunk in _produce_call(thing, state):
            yield chunk
        return
    # No producer for this type: return Not Found rather than its repr
    raise mumutypes.NotFoundResponse()


def can_produce(thing: object, content_type: str) -> bool:
    """Return whether produce can render thing as content_type."""
    for kind in (content_type, "*/*"):
        adapter = _producer_adapters.get(kind, {}).get(type(thing))
        if adapter is not None:
            return adapter is not _produce_not_found
    return isinstance(thing, FunctionType)


async def produce_text(thing: object, state: State) -> AsyncGenerator[str]:
    """Produce a string as is, or a number as its digits, as text."""
    yield str(thing)


async def _produce_call(function: FunctionType, state: State) -> AsyncGenerator[Chunk]:
    """Call the function a URL resolved to, with the request state, and
    produce its result.

    Any kind of function works. The chunks of an async or plain generator
    are the response. A coroutine's result, or a plain function's return
    value, is produced as if it had been published at that URL: a dict is
    JSON at .json, and a string is text.
    """
    result: Any = function(state)
    if hasattr(result, "__aiter__"):
        async for chunk in result:
            yield chunk
        return
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, GeneratorType):
        for chunk in cast(GeneratorType[Chunk, None, None], result):
            yield chunk
        return
    async for chunk in produce(result, state):
        yield chunk


async def _produce_not_found(thing: object, state: State) -> AsyncGenerator[Chunk]:
    # Not publishable: its repr would reveal where it lives in memory
    raise mumutypes.NotFoundResponse()
    yield ""  # pragma: no cover -- makes this an async generator; it raises first


async def produce_file(
    thing: TextIOWrapper | BufferedReader, state: State
) -> AsyncGenerator[mumutypes.SpecialResponse]:
    async for chunk in _produce_filename(str(thing.name), state):
        yield chunk


async def produce_path(
    thing: Path, state: State
) -> AsyncGenerator[mumutypes.SpecialResponse]:
    # A directory can be listed but not read, so as a file it's Not Found
    if thing.is_dir():
        raise mumutypes.NotFoundResponse()
    async for chunk in _produce_filename(str(thing), state):
        yield chunk


async def _produce_filename(
    filename: str, state: State
) -> AsyncGenerator[mumutypes.SpecialResponse]:
    # A file's type comes only from its extension on disk. A .css file
    # requested as .html or .js returns Not Found. A file without an
    # extension can't be reached by any URL.
    extension = state.get("extension")
    if extension is not None and PurePath(filename).suffix != f".{extension}":
        raise mumutypes.NotFoundResponse()
    # Read bytes, whatever the file holds. Nothing is decoded, so an image
    # or font is sent exactly as it is on disk, and so is text.
    async with aiofiles.open(filename, "rb") as file:
        content = await file.read()
    # Use the URL's type if the server set one, or else the file's own
    content_type = (
        state.get("content_type")
        or mumutypes.content_type_for(PurePath(filename).suffix[1:])
        or "application/octet-stream"
    )
    yield mumutypes.SpecialResponse(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", content_type.encode("utf8"))],
        },
        content,
    )


add_producer(TextIOWrapper, produce_file)
add_producer(BufferedReader, produce_file)


def container_url(url: str) -> str:
    """Return the URL of the requested directory, ending in a slash.

    /static/ and /static.json both refer to static, whose entries are at
    /static/<name>.
    """
    if url.endswith("/"):
        return url
    head, _, last = url.rpartition("/")
    return f"{head}/{last.rpartition('.')[0]}/"


def directory_listing(directory: Path) -> list[tuple[str, bool]]:
    """Return what a directory can serve, by name, and whether each entry is
    a directory.

    Entries that its consumer wouldn't find aren't listed: hidden names,
    symlinks that lead outside it, and files without an extension, which no
    URL can reach.
    """
    root = directory.resolve()
    entries: list[tuple[str, bool]] = []
    for child in sorted(directory.iterdir()):
        if child.name.startswith(".") or not child.resolve().is_relative_to(root):
            continue
        if child.is_dir():
            entries.append((child.name, True))
        elif child.suffix:
            entries.append((child.name, False))
    return entries


def listing_html(entries: Iterable[tuple[str, str]]) -> str:
    """Return a container's listing: a list of links, one per entry."""
    items = "".join(
        f'  <li><a href="{html.escape(url)}">{html.escape(name)}</a></li>\n'
        for name, url in entries
    )
    return f"<ul>\n{items}</ul>"


def listing(
    entries: Iterable[tuple[str, str]], state: State, parent: str | None
) -> str:
    """Produce a container's listing as a page, like Apache's directory
    indexes.

    The title and heading are "Index of /static", and the first link goes
    to the parent, if it has one that can be shown. When it fills a slot,
    with state["fragment"] set by the tree it's in, only the list of links
    is produced.
    """
    if state.get("fragment"):
        return listing_html(entries)
    base = container_url(state.get("url", "/"))
    name = html.escape(base if base == "/" else base.rstrip("/"))
    links = [("Parent Directory", parent)] if parent is not None else []
    return (
        "<!doctype html>\n<html>\n<head>\n"
        '<meta charset="utf-8" />\n'
        f"<title>Index of {name}</title>\n"
        "</head>\n<body>\n"
        f"<h1>Index of {name}</h1>\n"
        f"{listing_html([*links, *entries])}\n"
        "</body>\n</html>"
    )


async def produce_path_json(thing: Path, state: State) -> AsyncGenerator[Chunk]:
    """Produce a file, or a directory as {name: URL}. A subdirectory's URL
    is its listing, for example /static/sub.json."""
    if not thing.is_dir():
        async for chunk in produce_path(thing, state):
            yield chunk
        return
    base = container_url(state.get("url", "/"))
    yield json.dumps(
        {
            name: base + quote(name) + (".json" if is_dir else "")
            for name, is_dir in directory_listing(thing)
        }
    )


# Register the platform's own Path class, PosixPath or WindowsPath, because
# every Path is one of those and producers are looked up by exact type. A
# directory is listed as HTML or JSON. Any other type returns Not Found.
add_producer(type(Path()), produce_path)
add_producer(type(Path()), produce_path_json, "application/json")


async def produce_json(thing: Any, state: State) -> AsyncGenerator[str]:
    yield json.dumps(thing, default=custom_serializer)


async def produce_bytes(thing: bytes, state: State) -> AsyncGenerator[bytes]:
    """Produce bytes directly, as binary data."""
    yield thing


JSON_TYPES = [dict, list, tuple, str, int, float, bool, MappingProxyType, type(None)]


for typ in JSON_TYPES:
    add_producer(typ, produce_json, "application/json")

# Produce bytes as binary data, using */* to match every content type
add_producer(bytes, produce_bytes)

# Text is served as text/plain, and a number as its digits. A string
# served as .html would be treated as markup, so a visitor's note would
# become part of everyone's page, and as .js or .css it would be code. So
# a scalar at any extension except .txt and .json returns Not Found. To
# serve your own HTML, use tags.Markup. True, False, and None have no text
# form except Python's, so they're served only as JSON.
for _text_type in (str, int, float):
    add_producer(_text_type, produce_text, "text/plain")

# A method, whether bound, built in, or a wrapper like "abc".__str__, isn't
# a function to call for a request, and its repr isn't a useful response,
# so it returns Not Found
for _method_type in (MethodType, BuiltinFunctionType, MethodWrapperType):
    add_producer(_method_type, _produce_not_found)
