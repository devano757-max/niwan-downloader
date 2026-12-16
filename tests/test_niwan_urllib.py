import unittest
import urllib.request
from unittest.mock import patch

from yt_dlp import YoutubeDL
from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import RequestError

from networking.niwan_urllib import (
    NiwanUrllibRH,
    NiwanHTTPHandler,
    NiwanRedirectHandler,
)
from networking.url_policy import NetworkPolicyError


class TestNiwanUrllib(unittest.TestCase):

    def setUp(self):
        self.ydl = YoutubeDL({"quiet": True, "no_warnings": True})
        self.handler = NiwanUrllibRH(logger=self.ydl)

    def test_accepts_valid_http_url(self):
        request = Request("https://example.com/video.mp4")
        self.handler.validate(request)

    def test_rejects_data_scheme(self):
        request = Request("data:text/plain,hello")

        with self.assertRaises(RequestError):
            self.handler.validate(request)

    def test_rejects_ftp_scheme(self):
        request = Request("ftp://example.com/video.mp4")

        with self.assertRaises(RequestError):
            self.handler.validate(request)

    def test_rejects_request_proxy(self):
        request = Request(
            "https://example.com/video.mp4",
            proxies={"http": "http://127.0.0.1:8080"},
        )

        with self.assertRaises(RequestError):
            self.handler.validate(request)

    def test_rejects_global_proxy(self):
        handler = NiwanUrllibRH(
            logger=self.ydl,
            proxies={"https": "http://127.0.0.1:8080"},
        )

        request = Request("https://example.com/video.mp4")

        with self.assertRaises(RequestError):
            handler.validate(request)

    def test_rejects_socks_header(self):
        request = Request(
            "https://example.com/video.mp4",
            headers={"Ytdl-socks-proxy": "socks5://127.0.0.1:1080"},
        )

        with self.assertRaises(RequestError):
            self.handler.validate(request)

    def test_rejects_unsafe_redirect(self):
        redirect = NiwanRedirectHandler()
        request = urllib.request.Request("https://example.com/start")

        with self.assertRaises(NetworkPolicyError):
            redirect.redirect_request(
                request,
                None,
                302,
                "Found",
                {},
                "http://127.0.0.1/private",
            )

    def test_accepts_valid_redirect(self):
        redirect = NiwanRedirectHandler()
        request = urllib.request.Request("https://example.com/start")

        result = redirect.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://example.com/next",
        )

        self.assertEqual(result.full_url, "https://example.com/next")

    def test_http_handler_rejects_socks(self):
        request = urllib.request.Request(
            "https://example.com/video.mp4",
            headers={"Ytdl-socks-proxy": "socks5://127.0.0.1:1080"},
        )

        with self.assertRaises(NetworkPolicyError):
            NiwanHTTPHandler._make_conn_class(
                object,
                request,
            )

    def test_connection_errors_become_request_errors(self):
        request = Request("https://example.com/video.mp4")

        with patch(
            "yt_dlp.networking._urllib.UrllibRH._send",
            side_effect=NetworkPolicyError("DNS ditolak"),
        ):
            with self.assertRaises(RequestError):
                self.handler._send(request)

    def test_registers_with_request_director(self):
        director = self.ydl.build_request_director(
            handlers=[NiwanUrllibRH]
        )

        self.assertTrue(director.handlers)
        self.assertIn(NiwanUrllibRH.RH_KEY, director.handlers)


if __name__ == "__main__":
    unittest.main()
