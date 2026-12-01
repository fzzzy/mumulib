# pyright: standard
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fixtures import greeting
from mumulib.persist import Persist
from mumulib.server import consumers_app


class TestGreeting(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name).resolve()
        # A fake build of the page, like the one make pages creates, and a
        # separate greeting with its own data folder for this test
        vite = base / "build"
        (vite / "greeting").mkdir(parents=True)
        (vite / "greeting" / "index.html").write_text("<h1>Greeting</h1>")
        root = {
            "index": greeting.root["index"],
            "greeting": Persist({"text": "Hello, world"}),
        }
        with mock.patch.dict(os.environ):
            os.environ.pop("MUMULIB_DEVELOPMENT", None)
            self.app = consumers_app(root, data=base / "data", vite=vite)

    def request(self, method, path, body=None):
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            data = json.dumps(body).encode() if body is not None else b""
            return {"type": "http.request", "body": data, "more_body": False}

        headers = [(b"content-type", b"application/json")] if body is not None else []
        scope = {"type": "http", "method": method, "path": path, "headers": headers}

        async def go():
            await self.app({**scope, "state": {}}, receive, send)

        asyncio.run(go())
        return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])

    def test_the_page_is_the_built_entry(self):
        self.assertEqual(self.request("GET", "/"), (200, b"<h1>Greeting</h1>"))

    def test_the_greeting_is_read_and_changed_as_the_page_does(self):
        status, body = self.request("GET", "/greeting.json")
        self.assertEqual((status, json.loads(body)), (200, {"text": "Hello, world"}))
        self.assertEqual(self.request("PUT", "/greeting/text.json", "Hi")[0], 204)
        _, body = self.request("GET", "/greeting.json")
        self.assertEqual(json.loads(body), {"text": "Hi"})


if __name__ == "__main__":
    unittest.main()
