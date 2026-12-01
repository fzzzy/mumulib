"""Run Hypercorn with a shutdown that doesn't wait for browsers.

    python -m mumulib.serve fixtures.notes:app --workers 0 \\
        --insecure-bind 127.0.0.1:5758 \\
        --bind 127.0.0.1:5759 --certfile dev.pem --keyfile dev-key.pem

It takes Hypercorn's own command line. The example serves plain HTTP on
one port and HTTPS on another. Over HTTPS, browsers use HTTP/2, which
carries every request and event stream from every tab on one connection.
HTTP/1.1 allows only six connections.

Hypercorn shuts down by closing its listening sockets and then awaiting
each asyncio server's wait_closed(). Since Python 3.12, wait_closed() waits
for every open connection to close. That includes a browser's idle
keep-alive connections, a page's event streams, and websockets, none of
which a browser closes while the page is open. Hypercorn's graceful timeout
only starts after that, so with a page open, the server never stops. This
module closes the client connections first, so a shutdown takes no longer
than the graceful timeout.

To restart when the Python code changes, run it under watchfiles as a
single process, with --workers 0. Then the signal that watchfiles sends
reaches the app, and the app's streams end, as consumers_app's streams do:

    watchfiles --filter python "python -m mumulib.serve ... --workers 0" py

Hypercorn's own --reload doesn't signal the app, so it waits for the
streams.
"""

import asyncio
import sys

_wait_closed = asyncio.Server.wait_closed


async def _wait_closed_closing_clients(self: asyncio.Server) -> None:
    """Close the server's client connections, then wait for them, so the
    wait ends right away."""
    self.close_clients()
    await _wait_closed(self)


def main() -> int:
    """Run Hypercorn's command line with this shutdown behavior."""
    try:
        from hypercorn.__main__ import main as hypercorn
    except ImportError:
        print("mumulib.serve needs Hypercorn: pip install hypercorn", file=sys.stderr)
        return 1
    asyncio.Server.wait_closed = _wait_closed_closing_clients  # type: ignore[method-assign]
    return hypercorn()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
