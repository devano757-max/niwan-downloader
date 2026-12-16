"""Koneksi socket dengan validasi DNS dan perlindungan DNS rebinding."""

import socket

from networking.url_policy import (
    NetworkPolicyError,
    validate_resolved_addresses,
)


def _create_validated_socket(
    address_info,
    timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
    source_address=None,
):
    """Membuat socket langsung ke sockaddr yang sudah divalidasi."""
    family, socktype, proto, _canonname, sockaddr = address_info

    sock = socket.socket(family, socktype, proto)

    try:
        if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
            sock.settimeout(timeout)

        if source_address is not None:
            sock.bind(source_address)

        sock.connect(sockaddr)
        return sock

    except OSError:
        sock.close()
        raise


def create_public_connection(
    address,
    timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
    source_address=None,
):
    """Resolusi dan validasi DNS, lalu koneksi langsung ke IP tervalidasi."""
    hostname, port = address

    try:
        results = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise NetworkPolicyError("Resolusi DNS gagal.") from exc

    if not results:
        raise NetworkPolicyError("DNS tidak menghasilkan alamat tujuan.")

    addresses = [result[4][0] for result in results]

    # Tolak seluruh hasil jika ada satu alamat yang tidak publik.
    validate_resolved_addresses(addresses)

    if source_address is not None:
        source_family = (
            socket.AF_INET6
            if ":" in source_address[0]
            else socket.AF_INET
        )
        results = [
            result for result in results
            if result[0] == source_family
        ]

        if not results:
            raise NetworkPolicyError(
                "Tidak ada alamat tujuan yang cocok dengan alamat sumber."
            )

    last_error = None

    for result in results:
        try:
            return _create_validated_socket(
                result,
                timeout=timeout,
                source_address=source_address,
            )
        except OSError as exc:
            last_error = exc

    if last_error is not None:
        raise last_error

    raise NetworkPolicyError("Tidak ada koneksi publik yang dapat digunakan.")
