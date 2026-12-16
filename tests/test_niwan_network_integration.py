import io
import unittest
import urllib.request
import urllib.error

from email.message import Message
from urllib.response import addinfourl

from networking.niwan_urllib import NiwanRedirectHandler
from networking.url_policy import NetworkPolicyError


class FakeHTTPSHandler(urllib.request.BaseHandler):
    """Transportasi HTTPS tiruan untuk pengujian integrasi."""

    handler_order = 100

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def https_open(self, request):
        url = request.full_url
        self.calls.append(url)

        code, headers, body = self.responses[url]

        message = Message()
        for key, value in headers.items():
            message[key] = value

        response = addinfourl(
            io.BytesIO(body),
            message,
            url,
            code=code,
        )
        response.msg = "Test Response"
        return response


class TestNiwanNetworkIntegration(unittest.TestCase):

    def make_opener(self, responses):
        transport = FakeHTTPSHandler(responses)

        opener = urllib.request.OpenerDirector()
        opener.add_handler(transport)
        opener.add_handler(NiwanRedirectHandler())
        opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
        opener.add_handler(urllib.request.HTTPErrorProcessor())

        return opener, transport

    def test_follows_public_https_redirect(self):
        start = "https://example.com/start"
        target = "https://example.com/final"

        opener, transport = self.make_opener({
            start: (302, {"Location": target}, b""),
            target: (200, {"Content-Type": "video/mp4"}, b"video"),
        })

        response = opener.open(start)

        self.assertEqual(response.getcode(), 200)
        self.assertEqual(response.read(), b"video")
        self.assertEqual(transport.calls, [start, target])

    def test_blocks_redirect_to_loopback(self):
        start = "https://example.com/start"
        target = "http://127.0.0.1/private"

        opener, transport = self.make_opener({
            start: (302, {"Location": target}, b""),
        })

        with self.assertRaises(NetworkPolicyError):
            opener.open(start)

        self.assertEqual(transport.calls, [start])

    def test_blocks_redirect_to_localhost(self):
        start = "https://example.com/start"
        target = "http://localhost/private"

        opener, transport = self.make_opener({
            start: (302, {"Location": target}, b""),
        })

        with self.assertRaises(NetworkPolicyError):
            opener.open(start)

        self.assertEqual(transport.calls, [start])

    def test_preserves_http_error_response(self):
        url = "https://example.com/missing"

        opener, transport = self.make_opener({
            url: (404, {}, b"not found"),
        })

        with self.assertRaises(urllib.error.HTTPError) as context:
            opener.open(url)

        self.assertEqual(context.exception.code, 404)
        self.assertEqual(transport.calls, [url])


if __name__ == "__main__":
    unittest.main()
