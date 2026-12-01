"""Persist: a JSON document that is published at a URL and saved to a file.

    people = Persist({"ada": {"name": "Ada"}, "grace": {"name": "Grace"}})
    app = consumers_app({"people": people})

    GET    /people.json             Returns the file as it is on disk.
    GET    /people/ada/name.txt     Returns "Ada" from the document in memory.
    PUT    /people/ada/name.json    Sets the name to "Augusta", then saves.
    DELETE /people/grace.json       Removes Grace, then saves.
    PUT    /people.json             Replaces the whole document.

A persist is Located. The first request that reaches it sets its URL, and
its file is named after that URL in the app's data folder, for example
var/data/people.json. If the file already exists, the persist loads it, and
the file's contents replace the document the persist was created with. If
there is no file, the persist writes its document there right away, so GET
always serves the file.

Requests below the persist's URL work on the document like on any dict or
list: PUT sets an entry and DELETE removes one. After each successful
change, the persist rewrites the whole file atomically before it responds.
It then announces its own URL as changed, wherever in the document the
change was made.

For now, the persist itself is served only as JSON. Its URL with any other
extension returns Not Found. TODO: serve it as .html.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

from mumulib.consumers import (
    Located,
    add_consumer,
    answer,
    consume,
    plain,
    read_file,
    refuse,
    write_file,
)
from mumulib.mumutypes import (
    Chunk,
    NotFoundResponse,
    Send,
    SpecialResponse,
    State,
)
from mumulib.producers import add_producer
from mumulib.static import stream
from mumulib.xml_producer import to_xml

__all__ = ["Persist"]


class Persist(Located):
    """A JSON document, saved to a file and served from it."""

    # Responses for this URL and every URL below it use the file's ETag
    cached = True

    def __init__(self, document: Any = None) -> None:
        # The starting document. A saved file replaces it when it loads.
        self.document: Any = {} if document is None else document

    async def load(self) -> None:
        """Load the document from its file, or create the file if there is
        none."""
        if self.file is None:
            return
        text = await read_file(self.file)
        if text is not None:
            self.document = json.loads(text)
        else:
            await self.write()

    async def write(self) -> None:
        """Save the whole document to its file, atomically.

        The write runs in a thread so the event loop doesn't wait on the
        disk. Without a data folder there is no file, and the document is
        kept only in memory.
        """
        plain(self.document, self.url or type(self).__name__)
        if self.file is not None:
            # Serialize on the event loop, so the file matches the document
            # as it is now, then write it in a thread
            await write_file(self.file, json.dumps(self.document))


def _succeeded(result: Any) -> bool:
    return isinstance(result, SpecialResponse) and (
        200 <= result.asgi_send_dict["status"] < 300
    )


async def _consume_persist(
    parent: Persist, segments: list[str], state: State, send: Send
) -> Any:
    result = await consume(parent.document, segments, state, send)
    if state.get("method", "GET").upper() != "GET" and _succeeded(result):
        await parent.write()
    return result


async def _produce_persist_json(thing: Persist, state: State) -> AsyncIterator[Chunk]:
    """Serve the persist's own URL as JSON. GET returns the file, and PUT
    replaces the document."""
    method = state.get("method", "GET").upper()
    if method == "PUT":
        thing.document = state.get("parsed_body")
        await thing.write()
        raise answer(204)
    if method != "GET":
        raise refuse("GET, HEAD, PUT")
    if thing.file is None:
        yield json.dumps(thing.document)
        return
    start = {
        "type": "http.response.start",
        "status": 200,
        "headers": [(b"content-type", b"application/json")],
    }
    # Stream the file from disk, one chunk at a time
    yield SpecialResponse(start, b"", stream(thing.file))


async def _produce_persist_xml(thing: Persist, state: State) -> AsyncIterator[Chunk]:
    """Serve the persist's own URL as read-only XML.

    The XML comes from the document in memory, which matches the file. Only
    a dict can be turned into XML, so any other document returns Not Found.
    """
    if state.get("method", "GET").upper() != "GET":
        raise refuse("GET, HEAD")
    document: Any = thing.document
    if not isinstance(document, dict):
        raise NotFoundResponse()
    yield to_xml(document, type(thing).__name__)


# A persist handles every method at its own URL itself. So a PUT to it
# replaces its document, instead of its parent replacing the persist with
# what was sent. It is served only as JSON and XML. Any other type returns
# Not Found, and directory listings link to its .json. TODO: serve .html.
add_consumer(Persist, _consume_persist, own_methods=True)
add_producer(Persist, _produce_persist_json, "application/json")
add_producer(Persist, _produce_persist_xml, "application/xml")
