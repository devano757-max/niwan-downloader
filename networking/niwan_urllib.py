"""Pengelola jaringan yt-dlp dengan kebijakan keamanan NIWAN."""

import functools
import http.client
import urllib.request

from yt_dlp.networking._urllib import (
    HTTPHandler as YtHTTPHandler,
    RedirectHandler as YtRedirectHandler,
    UrllibRH,
)
from yt_dlp.networking.exceptions import RequestError

from networking.safe_socket import create_public_connection
from networking.url_policy import (
    NetworkPolicyError,
    validate_http_url,
)


class NiwanHTTPHandler(YtHTTPHandler):
    """HTTP handler yang memakai socket aman NIWAN."""

    @staticmethod
    def _make_conn_class(base, req):
        if any(
            str(key).lower() == "ytdl-socks-proxy"
            for key in req.headers
        ):
            raise NetworkPolicyError(
                "Koneksi melalui SOCKS tidak diizinkan oleh NIWAN."
            )

        return base

    def http_open(self, req):
        conn_class = self._make_conn_class(http.client.HTTPConnection, req)

        return self.do_open(
            functools.partial(
                _create_niwan_http_connection,
                conn_class,
                self._source_address,
            ),
            req,
        )

    def https_open(self, req):
        conn_class = self._make_conn_class(http.client.HTTPSConnection, req)

        return self.do_open(
            functools.partial(
                _create_niwan_http_connection,
                conn_class,
                self._source_address,
            ),
            req,
            context=self._context,
        )


def _create_niwan_http_connection(
    http_class,
    source_address,
    *args,
    **kwargs,
):
    """Membuat koneksi HTTP dengan socket tervalidasi NIWAN."""
    connection = http_class(*args, **kwargs)

    if hasattr(connection, "_create_connection"):
        connection._create_connection = create_public_connection

    if source_address is not None:
        connection.source_address = (source_address, 0)

    return connection


class NiwanRedirectHandler(YtRedirectHandler):
    """Memvalidasi URL pengalihan sebelum diteruskan."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_http_url(newurl)

        return super().redirect_request(
            req,
            fp,
            code,
            msg,
            headers,
            newurl,
        )


class NiwanUrllibRH(UrllibRH):
    """Pengelola HTTP/HTTPS yt-dlp dengan perlindungan NIWAN."""

    def _validate(self, request):
        # Kebijakan keamanan diperiksa sebelum validasi bawaan.
        # Penolakan harus berupa RequestError agar tidak ada fallback.
        if self.proxies or request.proxies:
            raise RequestError(
                "Proxy tidak diizinkan pada koneksi NIWAN."
            )

        try:
            validate_http_url(request.url)
        except NetworkPolicyError as exc:
            raise RequestError(str(exc)) from exc

        if any(
            str(key).lower() == "ytdl-socks-proxy"
            for key in request.headers
        ):
            raise RequestError(
                "Koneksi melalui SOCKS tidak diizinkan oleh NIWAN."
            )

        super()._validate(request)

    def _send(self, request):
        # Semua kegagalan koneksi harus menghentikan jalur fallback.
        try:
            return super()._send(request)
        except RequestError:
            raise
        except Exception as exc:
            raise RequestError(
                f"Permintaan jaringan NIWAN gagal: {exc}"
            ) from exc

    def _create_instance(
        self,
        proxies,
        cookiejar,
        legacy_ssl_support=None,
    ):
        if proxies:
            raise RequestError(
                "Konfigurasi proxy tidak diizinkan oleh NIWAN."
            )

        opener = urllib.request.OpenerDirector()

        handlers = [
            urllib.request.ProxyHandler({}),
            NiwanHTTPHandler(
                debuglevel=int(bool(self.verbose)),
                context=self._make_sslcontext(
                    legacy_ssl_support=legacy_ssl_support
                ),
                source_address=self.source_address,
            ),
            urllib.request.HTTPCookieProcessor(cookiejar),
            urllib.request.DataHandler(),
            urllib.request.UnknownHandler(),
            urllib.request.HTTPDefaultErrorHandler(),
            urllib.request.HTTPErrorProcessor(),
            NiwanRedirectHandler(),
        ]

        for handler in handlers:
            opener.add_handler(handler)

        opener.addheaders = []

        return opener
