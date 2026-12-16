"""Kebijakan validasi URL dan alamat IP untuk NIWAN Downloader."""

import ipaddress
import socket
from urllib.parse import urlsplit


ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {
    "http": {80},
    "https": {443},
}


class NetworkPolicyError(ValueError):
    """Permintaan jaringan melanggar kebijakan keamanan NIWAN."""


def validate_http_url(url):
    """Validasi struktur URL HTTP/HTTPS tanpa melakukan koneksi."""
    if not isinstance(url, str) or not url:
        raise NetworkPolicyError("URL kosong atau tidak valid.")

    if len(url) > 4096 or url != url.strip():
        raise NetworkPolicyError("URL terlalu panjang atau mengandung spasi luar.")

    if any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise NetworkPolicyError("URL mengandung karakter kontrol.")

    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise NetworkPolicyError("Struktur URL tidak valid.") from exc

    if scheme not in ALLOWED_SCHEMES:
        raise NetworkPolicyError("Skema URL tidak diizinkan.")

    if not hostname:
        raise NetworkPolicyError("Nama host tidak ditemukan.")

    if parsed.username is not None or parsed.password is not None:
        raise NetworkPolicyError("Kredensial dalam URL tidak diizinkan.")

    hostname = hostname.rstrip(".").lower()

    if not hostname or "%" in hostname:
        raise NetworkPolicyError("Nama host tidak valid.")

    # Tolak IP literal yang bukan alamat publik.
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None and not is_public_ip(str(literal_ip)):
        raise NetworkPolicyError(
            f"Alamat IP tujuan tidak diizinkan: {literal_ip}"
        )

    if hostname == "localhost" or hostname.endswith((".localhost", ".local")):
        raise NetworkPolicyError("Nama host lokal tidak diizinkan.")

    try:
        hostname.encode("idna")
    except UnicodeError as exc:
        raise NetworkPolicyError("Nama host tidak valid.") from exc

    effective_port = port if port is not None else (443 if scheme == "https" else 80)

    if effective_port not in ALLOWED_PORTS[scheme]:
        raise NetworkPolicyError("Port tujuan tidak diizinkan.")

    return parsed


def is_public_ip(address):
    """Memastikan alamat IP merupakan alamat publik yang dapat dirutekan."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped

    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def validate_resolved_addresses(addresses):
    """Menolak hasil DNS kosong atau jika ada satu saja IP nonpublik."""
    addresses = list(addresses)

    if not addresses:
        raise NetworkPolicyError("DNS tidak menghasilkan alamat IP.")

    for address in addresses:
        if not is_public_ip(address):
            raise NetworkPolicyError(
                f"Alamat IP tujuan tidak diizinkan: {address}"
            )

    return tuple(dict.fromkeys(str(ipaddress.ip_address(a)) for a in addresses))


def resolve_public_addresses(hostname, port):
    """Resolusi DNS dengan validasi seluruh alamat IPv4 dan IPv6."""
    try:
        results = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise NetworkPolicyError("Resolusi DNS gagal.") from exc

    addresses = []

    for result in results:
        sockaddr = result[4]
        if not sockaddr:
            raise NetworkPolicyError("Hasil DNS tidak valid.")
        addresses.append(sockaddr[0])

    return validate_resolved_addresses(addresses)
