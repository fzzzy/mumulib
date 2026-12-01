"""The event stream hub: carries all of a page's event streams over one
connection.

    app = multiplexed(app)                      # consumers_app does it itself
    GET /mumulib/events.sse?topic=news.sse&topic=threads/t1/terminal.sse

A browser opens at most six connections to a host, and each open event
stream uses one of them. A page with several streams, or two such pages,
can run out of connections and hang. Through the hub, a page uses only one.

Each topic is the URL of an event stream. A relative URL belongs to this
app, and is resolved against the hub's own URL, under whatever prefix the
app is mounted at. An absolute URL belongs to another server. The hub
subscribes to each topic over HTTP, as a browser would, and forwards every
event on the page's single stream. Each forwarded event is named with the
topic and the event's own name, separated by a space:

    event: threads/t1/terminal.sse turn_ended
    data: {}

An event without a name is named "message". The hub adds two events of
its own. "open" is sent each time the hub subscribes to a topic, including
resubscriptions. "error", with the HTTP status as its data, is sent when a
topic responds with anything other than an event stream; that topic isn't
tried again. If a topic's stream ends, or its server can't be reached, the
hub subscribes again after the topic's retry delay, if it set one. The
other topics, and the page's stream, carry on unaffected.

Requests to the hub's own origin carry the page's cookies and
Authorization header, so each topic responds just as it would to the page
directly. The hub connects to another origin only if the app lists it in
origins=[...], and sends those requests without the page's credentials.
See design/multiplex.md.
"""

import asyncio
import urllib.parse
from collections.abc import Iterable
from typing import Any

import httpx2

from mumulib.mumutypes import ASGIApp, Receive, Scope, Send
from mumulib.streams import CLOSE, close, disconnected, open_streams

__all__ = ["HUB", "MOST_TOPICS", "multiplexed"]

# The hub's path, under the app's prefix
HUB = "/mumulib/events.sse"

# The most topics one stream can name. A page usually needs only a few.
MOST_TOPICS = 32

# Seconds to wait before resubscribing to a topic, unless the topic sets
# its own retry delay, the same as a browser's EventSource
RETRY = 2.0

# Seconds between keep-alive pings on a quiet stream. A failed ping is how
# the hub finds out that a page has gone.
PING = 15.0

# The page's headers that are forwarded to topics on the same origin, as
# the page itself would have sent them
FORWARDED = (b"cookie", b"authorization")


def origin(url: str) -> str:
    """Return a URL's scheme, host, and port, the parts a browser compares
    to decide whether two URLs share an origin."""
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def labelled(topic: str, name: str, lines: Iterable[str]) -> bytes:
    """Format an event for the page, named with its topic and its own name."""
    data = "".join(f"data: {line}\n" for line in lines)
    return f"event: {topic} {name}\n{data}\n".encode()


def where(scope: Scope) -> str:
    """Return the hub's URL as the page requested it. Relative topics are
    resolved against it."""
    headers = dict(scope.get("headers", []))
    host = headers.get(b"host", b"").decode()
    if not host:
        server = scope.get("server") or ("localhost", None)
        host = server[0] if server[1] is None else f"{server[0]}:{server[1]}"
    return f"{scope.get('scheme', 'http')}://{host}{scope.get('root_path', '')}/"


class Hub:
    """One page's stream: follows its topics and forwards their events."""

    def __init__(
        self,
        scope: Scope,
        topics: list[str],
        origins: frozenset[str],
        max_backlog: int,
    ) -> None:
        self.base = where(scope)
        self.own = origin(self.base)
        self.topics = topics
        self.origins = origins
        headers = dict(scope.get("headers", []))
        self.forwarded = {
            name.decode(): headers[name].decode()
            for name in FORWARDED
            if name in headers
        }
        self.buffer: asyncio.Queue[Any] = asyncio.Queue(maxsize=max_backlog)

    def put(self, event: bytes) -> None:
        """Queue an event for the page.

        If the page has fallen too far behind to catch up, its stream is
        closed instead, and the page's EventSource reconnects.
        """
        try:
            self.buffer.put_nowait(event)
        except asyncio.QueueFull:
            open_streams.discard(self.buffer)
            close(self.buffer)

    async def follow(self, client: httpx2.AsyncClient, topic: str) -> None:
        """Subscribe to one topic, and resubscribe each time its stream
        ends, until it responds with something other than a stream or the
        page goes away."""
        url = urllib.parse.urljoin(self.base, topic)
        target = origin(url)
        if target != self.own and target not in self.origins:
            self.put(labelled(topic, "error", ["403"]))
            return
        if target == self.own and urllib.parse.urlsplit(url).path.endswith(HUB):
            # The hub itself can't be a topic: it would nest without end
            self.put(labelled(topic, "error", ["400"]))
            return
        headers = {"accept": "text/event-stream"}
        if target == self.own:
            headers |= self.forwarded
        retry = RETRY
        while True:
            try:
                async with client.stream("GET", url, headers=headers) as response:
                    kind = response.headers.get("content-type", "")
                    if response.status_code != 200 or not kind.startswith(
                        "text/event-stream"
                    ):
                        self.put(labelled(topic, "error", [str(response.status_code)]))
                        return
                    self.put(labelled(topic, "open", [""]))
                    retry = await self.relay(topic, response, retry)
            except httpx2.TransportError:
                # Couldn't connect, or the connection dropped: resubscribe,
                # as for a stream that ended
                pass
            await asyncio.sleep(retry)

    async def relay(self, topic: str, response: httpx2.Response, retry: float) -> float:
        """Forward a topic's events, labelled, until its stream ends.

        Returns the delay to wait before resubscribing: the topic's own
        retry, if it sent one, or the one it was given.
        """
        name, data = "", list[str]()
        async for line in response.aiter_lines():
            if not line:
                # A blank line ends an event. An event without data is
                # dropped, as a browser's EventSource does.
                if data:
                    self.put(labelled(topic, name or "message", data))
                name, data = "", []
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)
            elif field == "retry" and value.isdigit():
                retry = int(value) / 1000
        return retry

    async def serve(self, receive: Receive, send: Send) -> None:
        """Send the page's stream: follow each topic and forward its
        events, until the page goes away or the stream is closed."""
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/event-stream; charset=UTF-8"),
                    (b"cache-control", b"no-cache"),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b"retry: 2000\n\n",
                "more_body": True,
            }
        )
        open_streams.add(self.buffer)
        gone = asyncio.ensure_future(disconnected(receive))
        timeout = httpx2.Timeout(None, connect=10)
        async with httpx2.AsyncClient(timeout=timeout) as client:
            following = [
                asyncio.create_task(self.follow(client, topic)) for topic in self.topics
            ]
            # Wait for the next event, across pings, and take it once it
            # arrives
            item = asyncio.ensure_future(self.buffer.get())
            try:
                while True:
                    done, _ = await asyncio.wait(
                        {item, gone}, timeout=PING, return_when=asyncio.FIRST_COMPLETED
                    )
                    if gone in done:
                        return
                    if item not in done:
                        await send(
                            {
                                "type": "http.response.body",
                                "body": b": ping\n\n",
                                "more_body": True,
                            }
                        )
                        continue
                    event = item.result()
                    if event is CLOSE:
                        return
                    item = asyncio.ensure_future(self.buffer.get())
                    await send(
                        {"type": "http.response.body", "body": event, "more_body": True}
                    )
            finally:
                open_streams.discard(self.buffer)
                gone.cancel()
                item.cancel()
                for task in following:
                    task.cancel()
                await asyncio.gather(*following, return_exceptions=True)


async def refuse(send: Send, why: str) -> None:
    """Respond 400 with the reason the stream can't be opened."""
    await send(
        {
            "type": "http.response.start",
            "status": 400,
            "headers": [(b"content-type", b"text/plain; charset=UTF-8")],
        }
    )
    await send({"type": "http.response.body", "body": f"{why}\n".encode()})


def multiplexed(
    app: ASGIApp, origins: Iterable[str] = (), max_backlog: int = 1000
) -> ASGIApp:
    """Wrap app with the hub at /mumulib/events.sse, under the app's prefix.

    See the module docstring. origins lists the other servers whose streams
    may be topics, each as a scheme, host, and port, for example
    "https://other.example".
    """
    allowed = frozenset(origin(o) for o in origins)

    async def hubbed(scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "GET"
            or scope["path"].removeprefix(scope.get("root_path", "")) != HUB
        ):
            await app(scope, receive, send)
            return
        query = urllib.parse.parse_qs(scope.get("query_string", b"").decode())
        # Each topic once, even if it's named more than once
        topics = list(dict.fromkeys(query.get("topic", [])))
        if not topics:
            await refuse(send, "a stream of no topics: name each as topic=")
            return
        if len(topics) > MOST_TOPICS:
            await refuse(send, f"at most {MOST_TOPICS} topics on one stream")
            return
        if any(not topic or any(c.isspace() for c in topic) for topic in topics):
            await refuse(send, "a topic is a URL: not empty, and no spaces")
            return
        await Hub(scope, topics, allowed, max_backlog).serve(receive, send)

    return hubbed
