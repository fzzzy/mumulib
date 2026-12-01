# pyright: standard
import unittest

from mumulib.mumutypes import (
    BadRequestResponse,
    CreatedResponse,
    HTTPResponse,
    MethodNotAllowedResponse,
    NotFoundResponse,
    SeeOtherResponse,
    SpecialResponse,
    content_type_for,
)


class TestSpecialResponse(unittest.TestCase):
    def test_init_without_writer(self):
        asgi_dict = {"type": "http.response.start", "status": 200}
        leaf = "test body"

        response = SpecialResponse(asgi_dict, leaf)

        self.assertEqual(response.asgi_send_dict, asgi_dict)
        self.assertEqual(response.leaf_object, leaf)
        self.assertIsNone(response.writer)

    def test_init_with_writer(self):
        asgi_dict = {"type": "http.response.start", "status": 200}
        leaf = "test body"

        async def writer(send, receive):
            pass

        response = SpecialResponse(asgi_dict, leaf, writer)

        self.assertEqual(response.asgi_send_dict, asgi_dict)
        self.assertEqual(response.leaf_object, leaf)
        self.assertEqual(response.writer, writer)

    def test_is_exception(self):
        response = SpecialResponse({}, "body")
        self.assertIsInstance(response, Exception)


class TestHTTPResponse(unittest.TestCase):
    def test_init(self):
        response = HTTPResponse(200, "OK")

        self.assertEqual(response.asgi_send_dict["type"], "http.response.start")
        self.assertEqual(response.asgi_send_dict["status"], 200)
        self.assertEqual(
            response.asgi_send_dict["headers"], [(b"content-type", b"text/plain")]
        )
        self.assertEqual(response.leaf_object, "OK")

    def test_custom_status_code(self):
        response = HTTPResponse(418, "I'm a teapot")

        self.assertEqual(response.asgi_send_dict["status"], 418)
        self.assertEqual(response.leaf_object, "I'm a teapot")


class TestBadRequestResponse(unittest.TestCase):
    def test_init(self):
        response = BadRequestResponse()

        self.assertEqual(response.asgi_send_dict["status"], 400)
        self.assertEqual(response.leaf_object, "Bad Request")

    def test_inherits_from_http_response(self):
        response = BadRequestResponse()
        self.assertIsInstance(response, HTTPResponse)


class TestNotFoundResponse(unittest.TestCase):
    def test_init(self):
        response = NotFoundResponse()

        self.assertEqual(response.asgi_send_dict["status"], 404)
        self.assertEqual(response.leaf_object, "Not Found")

    def test_inherits_from_http_response(self):
        response = NotFoundResponse()
        self.assertIsInstance(response, HTTPResponse)


class TestMethodNotAllowedResponse(unittest.TestCase):
    def test_init(self):
        response = MethodNotAllowedResponse()

        self.assertEqual(response.asgi_send_dict["status"], 405)
        self.assertEqual(response.leaf_object, "Method Not Allowed")

    def test_inherits_from_http_response(self):
        response = MethodNotAllowedResponse()
        self.assertIsInstance(response, HTTPResponse)


class TestCreatedResponse(unittest.TestCase):
    def test_init(self):
        response = CreatedResponse()

        self.assertEqual(response.asgi_send_dict["status"], 201)
        self.assertEqual(response.leaf_object, "Created")

    def test_inherits_from_http_response(self):
        response = CreatedResponse()
        self.assertIsInstance(response, HTTPResponse)


class TestSeeOtherResponse(unittest.TestCase):
    def test_init(self):
        redirect_url = "https://example.com/redirect"
        response = SeeOtherResponse(redirect_url)

        self.assertEqual(response.asgi_send_dict["type"], "http.response.start")
        self.assertEqual(response.asgi_send_dict["status"], 303)
        self.assertEqual(response.leaf_object, "")

        headers = response.asgi_send_dict["headers"]
        self.assertEqual(len(headers), 2)
        self.assertEqual(headers[0], (b"content-type", b"application/json"))
        self.assertEqual(headers[1], (b"location", redirect_url.encode("utf8")))

    def test_inherits_from_special_response(self):
        response = SeeOtherResponse("https://example.com")
        self.assertIsInstance(response, SpecialResponse)

    def test_unicode_redirect_url(self):
        redirect_url = "https://example.com/путь"
        response = SeeOtherResponse(redirect_url)

        headers = response.asgi_send_dict["headers"]
        self.assertEqual(headers[1][0], b"location")
        self.assertEqual(headers[1][1], redirect_url.encode("utf8"))


class TestTypesAreTheSameEverywhere(unittest.TestCase):
    def test_the_systems_table_changes_nothing(self):
        import mimetypes
        from unittest import mock

        mimetypes.init()
        local = {".js": "application/x-local", ".css": "text/x-local"}
        with mock.patch.dict(mimetypes.types_map, local):
            self.assertEqual(content_type_for("js"), "text/javascript; charset=UTF-8")
            self.assertEqual(content_type_for("css"), "text/css; charset=UTF-8")
        self.assertEqual(content_type_for("xml"), "application/xml; charset=UTF-8")
        self.assertIsNone(content_type_for("nosuchextension"))
