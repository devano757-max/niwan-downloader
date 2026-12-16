import io
import unittest
from email.message import Message
from http.cookiejar import CookieJar
from urllib.response import addinfourl
from unittest.mock import patch

from yt_dlp import YoutubeDL

from networking.niwan_urllib import NiwanUrllibRH
from networking.url_policy import NetworkPolicyError


class TestActualNiwanNetworkPath(unittest.TestCase):

    def setUp(self):
        self.ydl = YoutubeDL({"quiet": True, "no_warnings": True})
        self.handler = NiwanUrllibRH(logger=self.ydl)
        self.calls = []

    def tearDown(self):
        self.ydl.close()

    def fake_response(self, request, code, headers=None, body=b""):
        message = Message()
        for key, value in (headers or {}).items():
            message[key] = value

        response = addinfourl(
            io.BytesIO(body),
            message,
            request.full_url,
            code=code,
        )
        response.msg = "Test Response"
        return response

    def fake_do_open(self, responses):
        def fake(handler, http_class, request, **kwargs):
            self.calls.append(request.full_url)
            code, headers, body = responses[request.full_url]
            return self.fake_response(request, code, headers, body)

        return fake

    def test_actual_niwan_path_blocks_private_redirect(self):
        start = "https://example.com/start"
        target = "http://127.0.0.1/private"

        with patch(
            "networking.niwan_urllib.NiwanHTTPHandler.do_open",
            new=self.fake_do_open({
                start: (302, {"Location": target}, b""),
            }),
        ):
            opener = self.handler._create_instance(
                proxies={},
                cookiejar=CookieJar(),
            )

            with self.assertRaises(NetworkPolicyError):
                opener.open(start)

        self.assertEqual(self.calls, [start])

    def test_actual_niwan_path_allows_public_redirect(self):
        start = "https://example.com/start"
        target = "https://example.com/final"

        with patch(
            "networking.niwan_urllib.NiwanHTTPHandler.do_open",
            new=self.fake_do_open({
                start: (302, {"Location": target}, b""),
                target: (200, {}, b"ok"),
            }),
        ):
            opener = self.handler._create_instance(
                proxies={},
                cookiejar=CookieJar(),
            )
            response = opener.open(start)

        self.assertEqual(response.getcode(), 200)
        self.assertEqual(response.read(), b"ok")
        self.assertEqual(self.calls, [start, target])

    def test_environment_proxy_is_not_used(self):
        url = "https://example.com/video.mp4"

        with patch(
            "urllib.request.getproxies",
            return_value={
                "https": "http://127.0.0.1:8888",
                "http": "http://127.0.0.1:8888",
            },
        ):
            with patch(
                "networking.niwan_urllib.NiwanHTTPHandler.do_open",
                new=self.fake_do_open({
                    url: (200, {}, b"ok"),
                }),
            ):
                opener = self.handler._create_instance(
                    proxies={},
                    cookiejar=CookieJar(),
                )
                response = opener.open(url)

        self.assertEqual(response.getcode(), 200)
        self.assertEqual(self.calls, [url])


    def test_send_wraps_private_redirect_as_request_error(self):
        from yt_dlp.networking import Request
        from yt_dlp.networking.exceptions import RequestError

        start = "https://example.com/start"
        target = "http://127.0.0.1/private"

        opener = self.handler._create_instance(
            proxies={},
            cookiejar=CookieJar(),
        )

        with patch(
            "networking.niwan_urllib.NiwanHTTPHandler.do_open",
            new=self.fake_do_open({
                start: (302, {"Location": target}, b""),
            }),
        ):
            with patch.object(
                self.handler,
                "_get_instance",
                return_value=opener,
            ):
                with self.assertRaises(RequestError):
                    self.handler.send(Request(start))

        self.assertEqual(self.calls, [start])


if __name__ == "__main__":
    unittest.main()
