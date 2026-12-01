"""Shared state for every event stream in the process.

EventSource streams and the hub's streams both use this module. It keeps
the set of open streams, tells a stream to end, and waits for a client to
disconnect. When the server stops, it ends every open stream.
"""

import asyncio
from typing import Any

from mumulib.mumutypes import Receive

__all__ = ["CLOSE", "close", "disconnected", "open_streams"]

# Put in a stream's buffer to mean "this stream is over". Used when the
# client has fallen too far behind to catch up, or the server is stopping.
CLOSE = object()

# Every open event stream in the process, from every EventSource and the hub
open_streams: set[asyncio.Queue[Any]] = set()


def close(stream: asyncio.Queue[Any]) -> None:
    """Tell a stream to end, dropping anything it hasn't sent yet."""
    while not stream.empty():
        stream.get_nowait()
    stream.put_nowait(CLOSE)


async def disconnected(receive: Receive) -> None:
    """Return when the client disconnects.

    Anything the client sends before then is ignored, because event streams
    don't read from the client.
    """
    while (await receive())["type"] != "http.disconnect":
        pass
