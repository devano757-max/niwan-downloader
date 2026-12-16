import os
import socket

from requests.adapters import HTTPAdapter
from requests.exceptions import InvalidURL, ProxyError, SSLError

from urllib3 import PoolManager
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import (
    ConnectTimeoutError,
    NameResolutionError,
    NewConnectionError,
)

from .safe_socket import create_public_connection
from .url_policy import validate_http_url


def _create_safe_socket(connection):
    """Membuat soket melalui pemeriksaan DNS dan IP publik NIWAN."""
    timeout = getattr(connection.timeout, "connect_timeout",
                      connection.timeout)

    try:
        sock = create_public_connection(
            (connection._dns_host, connection.port),
            timeout=timeout,
            source_address=connection.source_address,
        )

        try:
            for option in connection.socket_options or ():
                sock.setsockopt(*option)
        except Exception:
            sock.close()
            raise

        return sock

    except socket.gaierror as exc:
        raise NameResolutionError(
            connection.host, connection, exc
        ) from exc

    except (socket.timeout, TimeoutError) as exc:
        raise ConnectTimeoutError(
            connection,
            f"Koneksi ke {connection.host} melewati batas waktu",
        ) from exc

    except Exception as exc:
        raise NewConnectionError(
            connection,
            f"Koneksi ditolak oleh pengaman jaringan NIWAN: {exc}",
        ) from exc


class NiwanHTTPConnection(HTTPConnection):
    def _new_conn(self):
        return _create_safe_socket(self)


class NiwanHTTPSConnection(HTTPSConnection):
    def _new_conn(self):
        # Proses TLS bawaan urllib3 tetap digunakan setelah soket aman dibuat.
        return _create_safe_socket(self)


class NiwanHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = NiwanHTTPConnection


class NiwanHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = NiwanHTTPSConnection


class NiwanPoolManager(PoolManager):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Salinan lokal: tidak mengubah pemetaan global urllib3.
        self.pool_classes_by_scheme = dict(self.pool_classes_by_scheme)
        self.pool_classes_by_scheme["http"] = NiwanHTTPConnectionPool
        self.pool_classes_by_scheme["https"] = NiwanHTTPSConnectionPool


class NiwanRequestsAdapter(HTTPAdapter):
    """Adapter Requests dengan validasi URL, DNS, IP, dan TLS NIWAN."""

    def __init__(self, ssl_context=None, source_address=None, **kwargs):
        # Pertahankan pengaturan TLS dan alamat sumber dari gallery-dl.
        self.ssl_context = ssl_context
        self.source_address = source_address
        super().__init__(**kwargs)

    def init_poolmanager(
        self, connections, maxsize, block=False, **pool_kwargs
    ):
        pool_kwargs["ssl_context"] = self.ssl_context
        pool_kwargs["source_address"] = self.source_address

        self.poolmanager = NiwanPoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs,
        )

    def send(
        self,
        request,
        stream=False,
        timeout=None,
        verify=True,
        cert=None,
        proxies=None,
    ):
        try:
            validate_http_url(request.url)
        except Exception as exc:
            raise InvalidURL(
                f"URL ditolak oleh kebijakan NIWAN: {exc}"
            ) from exc

        if proxies and any(proxies.values()):
            raise ProxyError(
                "Penggunaan proksi tidak diizinkan oleh NIWAN."
            )

        if verify is False or verify is None:
            raise SSLError(
                "Verifikasi sertifikat HTTPS wajib aktif."
            )

        if isinstance(verify, str) and not verify.strip():
            raise SSLError("Lokasi sertifikat CA tidak valid.")

        if not isinstance(verify, (bool, str, os.PathLike)):
            raise SSLError("Pengaturan verifikasi TLS tidak valid.")

        return super().send(
            request,
            stream=stream,
            timeout=timeout,
            verify=verify,
            cert=cert,
            proxies={},
        )

    def proxy_manager_for(self, *args, **kwargs):
        raise ProxyError(
            "Penggunaan proksi tidak diizinkan oleh NIWAN."
        )
