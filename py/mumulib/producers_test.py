# pyright: standard
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType

from mumulib import mumutypes
from mumulib.producers import (
    add_json_form,
    add_producer,
    custom_serializer,
    produce,
    produce_file,
    produce_json,
)

HERE = Path(__file__).parent
UNIT = HERE.parent / "fixtures" / "unit"


def markdown_file(case: unittest.TestCase) -> Path:
    directory = tempfile.TemporaryDirectory()
    case.addCleanup(directory.cleanup)
    path = Path(directory.name) / "README.md"
    path.write_text("# mumulib\n\nA text file, in Markdown.\n")
    return path


class TestCustomSerializer(unittest.TestCase):
    def test_mapping_proxy_type(self):
        original = {"key": "value", "number": 42}
        proxy = MappingProxyType(original)

        result = custom_serializer(proxy)

        self.assertEqual(result, original)
        self.assertIsInstance(result, dict)

    def test_anything_else_is_an_err_not_a_quiet_null(self):

        class Thing:
            pass

        for thing in (Thing(), object(), {1, 2}):
            with self.subTest(thing=type(thing).__name__):
                with self.assertRaisesRegex(TypeError, type(thing).__name__):
                    custom_serializer(thing)

    def test_a_type_given_a_json_form_is_that_form(self):
        class Point:
            def __init__(self, x, y):
                self.x, self.y = x, y

        add_json_form(Point, lambda p: [p.x, p.y])
        self.assertEqual(custom_serializer(Point(1, 2)), [1, 2])


class TestAddProducer(unittest.TestCase):
    async def async_test_add_producer_default_mime(self):
        from mumulib.producers import _producer_adapters

        async def test_producer(obj, state):
            yield "test"

        class CustomType:
            pass

        add_producer(CustomType, test_producer)

        self.assertIn("*/*", _producer_adapters)
        self.assertIn(CustomType, _producer_adapters["*/*"])
        self.assertEqual(_producer_adapters["*/*"][CustomType], test_producer)

        obj = CustomType()
        state = {"accept": ["*/*"]}
        chunks = []
        async for chunk in produce(obj, state):
            chunks.append(chunk)

        self.assertEqual(chunks, ["test"])

    def test_add_producer_default_mime(self):
        asyncio.run(self.async_test_add_producer_default_mime())

    async def async_test_add_producer_custom_mime(self):
        from mumulib.producers import _producer_adapters

        async def xml_producer(obj, state):
            yield "<xml/>"

        class CustomType:
            pass

        add_producer(CustomType, xml_producer, "application/xml")

        self.assertIn("application/xml", _producer_adapters)
        self.assertIn(CustomType, _producer_adapters["application/xml"])
        self.assertEqual(
            _producer_adapters["application/xml"][CustomType], xml_producer
        )

        obj = CustomType()
        state = {"accept": ["application/xml"]}
        chunks = []
        async for chunk in produce(obj, state):
            chunks.append(chunk)

        self.assertEqual(chunks, ["<xml/>"])

    def test_add_producer_custom_mime(self):
        asyncio.run(self.async_test_add_producer_custom_mime())


class TestProduceWithAdapters(unittest.TestCase):
    async def async_test_adapter_mechanism(self):

        class CustomType:
            def __init__(self, data):
                self.data = data

        async def custom_producer(obj, state):
            yield f"CUSTOM:{obj.data}"

        add_producer(CustomType, custom_producer, "text/custom")

        obj = CustomType("test-data")
        state = {"accept": ["text/custom", "application/json"]}

        chunks = []
        async for chunk in produce(obj, state):
            chunks.append(chunk)

        self.assertEqual(chunks, ["CUSTOM:test-data"])

    def test_adapter_mechanism(self):
        asyncio.run(self.async_test_adapter_mechanism())

    async def async_test_adapter_fallback(self):

        class UnregisteredType:
            def __str__(self):
                return "unregistered-string"

        obj = UnregisteredType()
        state = {"accept": ["text/custom", "application/xml"]}

        with self.assertRaises(mumutypes.NotFoundResponse):
            async for _ in produce(obj, state):
                pass

    def test_adapter_fallback(self):
        asyncio.run(self.async_test_adapter_fallback())

    async def async_test_json_adapter(self):
        obj = {"key": "value", "number": 42}
        state = {"accept": ["application/json"]}

        chunks = []
        async for chunk in produce(obj, state):
            chunks.append(chunk)

        import json

        self.assertEqual(chunks, [json.dumps(obj)])

    def test_json_adapter(self):
        asyncio.run(self.async_test_json_adapter())


class TestProduceWithFunctions(unittest.TestCase):
    def produced(self, thing, state=None):
        state = {"accept": ["text/plain", "*/*"]} if state is None else state

        async def collect():
            return [chunk async for chunk in produce(thing, state)]

        return asyncio.run(collect())

    def test_it_is_called_with_the_request_alone(self):
        received = []

        async def f(state):
            received.append(state)
            yield "output"

        state = {"accept": ["text/plain", "*/*"]}
        self.assertEqual(self.produced(f, state), ["output"])
        self.assertEqual(received, [state])

    def test_every_kind_of_function_answers(self):
        async def async_generator(state):
            yield "one,"
            yield "two"

        async def coroutine(state):
            return "from a coroutine"

        def generator(state):
            yield "a,"
            yield "b"

        def plain(state):
            return "from a function"

        for function, expected in [
            (async_generator, ["one,", "two"]),
            (coroutine, ["from a coroutine"]),
            (generator, ["a,", "b"]),
            (plain, ["from a function"]),
            (lambda state: "from a lambda", ["from a lambda"]),
        ]:
            with self.subTest(function=function.__name__):
                self.assertEqual(self.produced(function), expected)

    def test_what_it_returns_is_produced_as_if_published(self):
        def data(state):
            return {"a": 1}

        state = {"accept": ["application/json", "*/*"]}
        self.assertEqual(self.produced(data, state), ['{"a": 1}'])

    def test_a_method_is_not_found(self):
        class Thing:
            def method(self):
                return "never called"

        for method in (Thing().method, "abc".upper, "abc".__str__):
            with self.subTest(method=method):
                with self.assertRaises(mumutypes.NotFoundResponse):
                    self.produced(method)


class TestProduceJson(unittest.TestCase):
    async def async_test_produce_json_dict(self):
        obj = {"key": "value", "number": 42}
        state = {}

        chunks = []
        async for chunk in produce_json(obj, state):
            chunks.append(chunk)

        import json

        self.assertEqual(chunks, [json.dumps(obj)])

    def test_produce_json_dict(self):
        asyncio.run(self.async_test_produce_json_dict())

    async def async_test_produce_json_with_mapping_proxy(self):
        original = {"key": "value", "number": 42}
        proxy = MappingProxyType(original)
        state = {}

        chunks = []
        async for chunk in produce_json(proxy, state):
            chunks.append(chunk)

        import json

        self.assertEqual(chunks, [json.dumps(original)])

    def test_produce_json_with_mapping_proxy(self):
        asyncio.run(self.async_test_produce_json_with_mapping_proxy())


class TestProduceFile(unittest.TestCase):
    async def async_test_produce_text_file(self):
        test_file_path = markdown_file(self)

        with open(test_file_path) as file_obj:
            state = {}

            chunks = []
            async for chunk in produce_file(file_obj, state):
                chunks.append(chunk)

            self.assertEqual(len(chunks), 1)

            response = chunks[0]
            self.assertIsInstance(response, mumutypes.SpecialResponse)

            self.assertEqual(response.asgi_send_dict["type"], "http.response.start")
            self.assertEqual(response.asgi_send_dict["status"], 200)

            headers = response.asgi_send_dict["headers"]
            self.assertEqual(len(headers), 1)
            self.assertEqual(headers[0][0], b"content-type")
            self.assertIn(b"charset=UTF-8", headers[0][1])

            self.assertIsInstance(response.leaf_object, bytes)
            self.assertIn(b"mumulib", response.leaf_object)

    def test_produce_text_file(self):
        asyncio.run(self.async_test_produce_text_file())

    async def async_test_produce_file_content_type(self):
        test_file_path = HERE / "__init__.py"

        with open(test_file_path) as file_obj:
            state = {}

            chunks = []
            async for chunk in produce_file(file_obj, state):
                chunks.append(chunk)

            response = chunks[0]
            headers = response.asgi_send_dict["headers"]
            content_type = headers[0][1]

            self.assertIn(b"text/x-python", content_type)

    def test_produce_file_content_type(self):
        asyncio.run(self.async_test_produce_file_content_type())

    async def async_test_produce_file_with_unknown_type(self):
        test_file_path = HERE.parent / "LICENSE"

        with open(test_file_path) as file_obj:
            state = {}

            chunks = []
            async for chunk in produce_file(file_obj, state):
                chunks.append(chunk)

            response = chunks[0]
            headers = response.asgi_send_dict["headers"]
            content_type = headers[0][1]

            self.assertIsNotNone(content_type)
            self.assertEqual(content_type, b"application/octet-stream")

    def test_produce_file_with_unknown_type(self):
        asyncio.run(self.async_test_produce_file_with_unknown_type())

    async def async_test_produce_ttf_file(self):
        test_file_path = UNIT / "Lexington-Gothic.ttf"

        with open(test_file_path, "rb") as file_obj:
            state = {}

            chunks = []
            async for chunk in produce_file(file_obj, state):
                chunks.append(chunk)

            self.assertEqual(len(chunks), 1)

            response = chunks[0]
            self.assertIsInstance(response, mumutypes.SpecialResponse)

            self.assertEqual(response.asgi_send_dict["type"], "http.response.start")
            self.assertEqual(response.asgi_send_dict["status"], 200)

            headers = response.asgi_send_dict["headers"]
            self.assertEqual(len(headers), 1)
            self.assertEqual(headers[0][0], b"content-type")

            content_type = headers[0][1]
            self.assertIn(b"font/ttf", content_type)
            self.assertNotIn(b"charset", content_type)

            self.assertIsInstance(response.leaf_object, bytes)
            self.assertTrue(len(response.leaf_object) > 0)

    def test_produce_ttf_file(self):
        asyncio.run(self.async_test_produce_ttf_file())


class TestFilesOverHttp(unittest.TestCase):
    def serve(self, root, path):
        from mumulib.server import consumers_app

        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {"type": "http", "method": "GET", "path": path, "headers": []}

        async def request():
            await consumers_app(root)({**scope, "state": {}}, receive, send)

        asyncio.run(request())
        body = b"".join(m.get("body", b"") for m in sent[1:])
        return sent[0]["status"], dict(sent[0]["headers"]), body

    def test_a_binary_file_arrives_byte_for_byte(self):
        path = UNIT / "pixel.png"
        with open(path, "rb") as file:
            status, headers, body = self.serve({"pixel": file}, "/pixel.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers[b"content-type"], b"image/png")
        self.assertEqual(body, path.read_bytes())

    def test_each_face_of_a_font_is_a_file_of_its_own(self):
        for face in ("Gothic", "Oblique"):
            with self.subTest(face=face):
                path = UNIT / f"Lexington-{face}.ttf"
                with open(path, "rb") as file:
                    status, headers, body = self.serve(
                        {"fonts": {face.lower(): file}}, f"/fonts/{face.lower()}.ttf"
                    )
                self.assertEqual(status, 200)
                self.assertEqual(headers[b"content-type"], b"font/ttf")
                self.assertEqual(body, path.read_bytes())

    def test_a_file_opened_as_text_is_still_sent_as_its_bytes(self):
        path = UNIT / "pixel.png"
        with open(path) as file:
            _, _, body = self.serve({"pixel": file}, "/pixel.png")
        self.assertEqual(body, path.read_bytes())

    def test_the_url_names_a_files_type(self):
        path = markdown_file(self)
        with open(path) as file:
            _, headers, body = self.serve({"readme": file}, "/readme.md")
        self.assertEqual(headers[b"content-type"], b"text/markdown; charset=UTF-8")
        self.assertEqual(body, path.read_bytes())
