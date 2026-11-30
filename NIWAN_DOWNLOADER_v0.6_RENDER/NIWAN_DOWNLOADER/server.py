"""NIWAN DOWNLOADER - backend lokal.

Catatan:
- Server hanya mendengarkan pada 127.0.0.1.
- Hanya URL file audio/video langsung yang diunduh.
- URL platform sosial hanya dikenali, tidak diekstrak.
- Tidak ada bypass DRM, login, paywall, atau pembatasan akses.
"""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from http.client import HTTPConnection, HTTPSConnection
from collections import defaultdict, deque
from threading import BoundedSemaphore, Lock
from time import monotonic, time
import ssl
from urllib.parse import urlparse, unquote
from pathlib import Path
import ipaddress
import json
import mimetypes
import re
import secrets
import socket
import os
import tempfile
import urllib.error
import urllib.request

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DOWNLOADS = BASE / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
MAX_BYTES = 200 * 1024 * 1024
MAX_REQUEST_BYTES = 16 * 1024
NETWORK_TIMEOUT = 15
MAX_CONCURRENT_DOWNLOADS = 2
MAX_REQUESTS_PER_MINUTE = 30
DOWNLOAD_TTL_SECONDS = 30 * 60
MAX_STORAGE_BYTES = 450 * 1024 * 1024
DOWNLOAD_SLOTS = BoundedSemaphore(MAX_CONCURRENT_DOWNLOADS)
RATE_LOCK = Lock()
RATE_BUCKETS = defaultdict(deque)

# Pengelolaan kapasitas penyimpanan dan berkas yang sedang diproses.
STORAGE_LOCK = Lock()
RESERVED_STORAGE_BYTES = 0
ACTIVE_TEMP_FILES = set()
ACTIVE_DOWNLOAD_FILES = defaultdict(int)
RATE_BUCKET_LIMIT = 10000
MEDIA_PREFIXES = ("video/", "audio/")
PLATFORMS = {
    "tiktok.com": "TikTok",
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
}


def platform_for(host):
    """Mengembalikan nama platform dari hostname, atau None."""
    host = (host or "").lower().rstrip(".")
    for domain, name in PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return None


def validate_http_url(url):
    """Validasi struktur URL tanpa mengakses jaringan."""
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise ValueError("Tautan kosong atau terlalu panjang.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("Masukkan URL HTTP atau HTTPS yang valid.")
    if parsed.username or parsed.password:
        raise ValueError("URL yang berisi informasi login tidak diizinkan.")

    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Port URL tidak valid.")
    expected_port = 443 if parsed.scheme.lower() == "https" else 80
    if port not in (None, expected_port):
        raise ValueError("Hanya port HTTP standar yang diizinkan.")

    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Alamat lokal tidak diizinkan.")
    return parsed


def resolve_public_addresses(url):
    """Resolve sekali, tolak semua jawaban nonpublik, lalu kembalikan IP untuk dipin."""
    parsed = validate_http_url(url)
    host = parsed.hostname.rstrip(".").lower()
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ValueError("Alamat host tidak dapat ditemukan.")
    addresses = []
    for record in records:
        try:
            address = ipaddress.ip_address(record[4][0])
        except (ValueError, IndexError):
            raise ValueError("Alamat jaringan tidak valid.")
        if not address.is_global:
            raise ValueError("Alamat jaringan privat atau lokal tidak diizinkan.")
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise ValueError("Alamat host tidak memiliki alamat jaringan yang valid.")
    return parsed, addresses


def validate_public_url(url):
    """Kompatibilitas validasi: URL diterima hanya jika seluruh DNS answer publik."""
    parsed, _ = resolve_public_addresses(url)
    return parsed


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Menolak redirect agar host tujuan tidak dapat berubah diam-diam."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PinnedHTTPConnection(HTTPConnection):
    def __init__(self, host, timeout=NETWORK_TIMEOUT, connect_ip=None, **kwargs):
        super().__init__(host, timeout=timeout, **kwargs)
        self.connect_ip = connect_ip

    def connect(self):
        self.sock = socket.create_connection((self.connect_ip, self.port), self.timeout)


class PinnedHTTPSConnection(HTTPSConnection):
    def __init__(self, host, timeout=NETWORK_TIMEOUT, connect_ip=None, **kwargs):
        super().__init__(host, timeout=timeout, **kwargs)
        self.connect_ip = connect_ip

    def connect(self):
        raw_sock = socket.create_connection((self.connect_ip, self.port), self.timeout)
        context = ssl.create_default_context()
        try:
            self.sock = context.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            raw_sock.close()
            raise


class PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, connect_ip):
        super().__init__()
        self.connect_ip = connect_ip

    def http_open(self, req):
        return self.do_open(lambda host, **kw: PinnedHTTPConnection(
            host, connect_ip=self.connect_ip, **kw), req)


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, connect_ip):
        super().__init__()
        self.connect_ip = connect_ip

    def https_open(self, req):
        return self.do_open(lambda host, **kw: PinnedHTTPSConnection(
            host, connect_ip=self.connect_ip, **kw), req)


def open_pinned_url(url, timeout=NETWORK_TIMEOUT):
    """Koneksi memakai IP yang sudah divalidasi; DNS tidak di-resolve ulang saat connect."""
    parsed, addresses = resolve_public_addresses(url)
    ip = addresses[0]
    handlers = [urllib.request.ProxyHandler({}), NoRedirect()]
    if parsed.scheme.lower() == "https":
        handlers.append(PinnedHTTPSHandler(ip))
    else:
        handlers.append(PinnedHTTPHandler(ip))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "NIWAN-Downloader/0.7", "Accept": "audio/*,video/*"},
        method="GET",
    )
    return opener.open(request, timeout=timeout)


def client_is_rate_limited(client_ip):
    now = monotonic()
    with RATE_LOCK:
        bucket = RATE_BUCKETS.get(client_ip)

        if bucket is None:
            if len(RATE_BUCKETS) >= RATE_BUCKET_LIMIT:
                stale = [
                    key for key, values in RATE_BUCKETS.items()
                    if not values or now - values[-1] >= 60
                ]
                for key in stale:
                    RATE_BUCKETS.pop(key, None)

                if len(RATE_BUCKETS) >= RATE_BUCKET_LIMIT:
                    return True

            bucket = deque()
            RATE_BUCKETS[client_ip] = bucket

        while bucket and now - bucket[0] >= 60:
            bucket.popleft()

        if len(bucket) >= MAX_REQUESTS_PER_MINUTE:
            return True

        bucket.append(now)
        return False


def _cleanup_downloads_locked():
    """Pembersihan internal; pemanggil wajib memegang STORAGE_LOCK."""
    now = time()
    files = []

    for item in DOWNLOADS.iterdir():
        if not item.is_file():
            continue

        try:
            stat = item.stat()
            age = now - stat.st_mtime

            if item.suffix == ".part":
                if item not in ACTIVE_TEMP_FILES and age > DOWNLOAD_TTL_SECONDS:
                    item.unlink(missing_ok=True)
                continue

            if age > DOWNLOAD_TTL_SECONDS:
                if ACTIVE_DOWNLOAD_FILES.get(item, 0) == 0:
                    item.unlink(missing_ok=True)
                    continue

            files.append((stat.st_mtime, item, stat.st_size))
        except OSError:
            continue

    total = sum(size for _, _, size in files)

    for _, item, size in sorted(files):
        if total <= MAX_STORAGE_BYTES:
            break
        if ACTIVE_DOWNLOAD_FILES.get(item, 0) > 0:
            continue
        try:
            item.unlink(missing_ok=True)
            total -= size
        except OSError:
            pass


def cleanup_downloads():
    """Hapus unduhan kedaluwarsa tanpa mengganggu berkas yang aktif."""
    with STORAGE_LOCK:
        _cleanup_downloads_locked()


def reserve_download_space(amount):
    """Pesan kapasitas sebelum unduhan dimulai."""
    global RESERVED_STORAGE_BYTES

    if amount <= 0 or amount > MAX_STORAGE_BYTES:
        return False

    with STORAGE_LOCK:
        _cleanup_downloads_locked()

        files = []
        for item in DOWNLOADS.iterdir():
            if not item.is_file() or item.suffix == ".part":
                continue
            try:
                stat = item.stat()
                files.append((stat.st_mtime, item, stat.st_size))
            except OSError:
                continue

        total = sum(size for _, _, size in files)
        required = amount + RESERVED_STORAGE_BYTES

        for _, item, size in sorted(files):
            if total + required <= MAX_STORAGE_BYTES:
                break
            if ACTIVE_DOWNLOAD_FILES.get(item, 0) > 0:
                continue
            try:
                item.unlink(missing_ok=True)
                total -= size
            except OSError:
                pass

        if total + required > MAX_STORAGE_BYTES:
            return False

        RESERVED_STORAGE_BYTES += amount
        return True


def release_download_space(amount):
    """Lepaskan kapasitas yang sebelumnya dipesan."""
    global RESERVED_STORAGE_BYTES

    with STORAGE_LOCK:
        RESERVED_STORAGE_BYTES = max(0, RESERVED_STORAGE_BYTES - amount)


def safe_filename(url, content_type):
    parsed = urlparse(url)
    stem = Path(unquote(parsed.path)).stem
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:60]
    extension = mimetypes.guess_extension(content_type) or ".media"
    if extension == ".jpe":
        extension = ".jpg"
    return (stem or "niwan_media"), extension


class Handler(SimpleHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_payload(self):
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ValueError("Ukuran permintaan tidak valid.")
        if length <= 0:
            raise ValueError("Data permintaan kosong.")
        if length > MAX_REQUEST_BYTES:
            raise OverflowError("Permintaan terlalu besar.")
        if "application/json" not in self.headers.get("Content-Type", "").lower():
            raise ValueError("Format permintaan harus JSON.")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Data permintaan tidak lengkap.")

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Data JSON tidak valid.")
        if not isinstance(payload, dict):
            raise ValueError("Format data tidak valid.")
        return payload

    def do_GET(self):
        request_path = urlparse(self.path).path
        if request_path.startswith("/downloads/"):
            name = unquote(request_path.removeprefix("/downloads/"))
            # Hanya nama berkas sederhana; tidak menerima subfolder atau traversal.
            if not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]{1,8}", name):
                return self.send_json(404, {"error": "Berkas tidak ditemukan."})
            target = DOWNLOADS / name

            with STORAGE_LOCK:
                if not target.is_file():
                    return self.send_json(404, {"error": "Berkas tidak ditemukan atau penyimpanan hosting telah dibersihkan."})
                ACTIVE_DOWNLOAD_FILES[target] += 1

            try:
                file = target.open("rb")
            except OSError:
                with STORAGE_LOCK:
                    active_count = ACTIVE_DOWNLOAD_FILES.get(target, 0) - 1
                    if active_count > 0:
                        ACTIVE_DOWNLOAD_FILES[target] = active_count
                    else:
                        ACTIVE_DOWNLOAD_FILES.pop(target, None)
                return self.send_json(500, {"error": "Berkas tidak dapat dibuka oleh server."})

            try:
                with file:
                    try:
                        file.seek(0, 2)
                        file_size = file.tell()
                        file.seek(0)
                    except OSError:
                        return self.send_json(500, {"error": "Berkas gagal dibaca oleh server."})

                    content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(file_size))
                    self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
                    self.end_headers()

                    while chunk := file.read(64 * 1024):
                        self.wfile.write(chunk)
            finally:
                with STORAGE_LOCK:
                    active_count = ACTIVE_DOWNLOAD_FILES.get(target, 0) - 1
                    if active_count > 0:
                        ACTIVE_DOWNLOAD_FILES[target] = active_count
                    else:
                        ACTIVE_DOWNLOAD_FILES.pop(target, None)
            return
        if request_path == "/api/health":
            return self.send_json(200, {
                "status": "online",
                "service": "NIWAN DOWNLOADER",
                "version": "0.7",
                "download_limit_mb": MAX_BYTES // (1024 * 1024),
            })
        return super().do_GET()

    def do_POST(self):
        if self.path not in ("/api/analyze", "/api/download"):
            return self.send_json(404, {"error": "Endpoint tidak ditemukan."})

        client_ip = self.client_address[0]
        if client_is_rate_limited(client_ip):
            return self.send_json(429, {"error": "Terlalu banyak permintaan. Coba lagi sekitar satu menit."})

        if self.path == "/api/download":
            if not DOWNLOAD_SLOTS.acquire(blocking=False):
                return self.send_json(503, {"error": "Server sedang memproses unduhan lain. Coba lagi sebentar."})

        reserved_amount = 0
        temporary_path = None

        try:
            if self.path == "/api/download":
                cleanup_downloads()
            payload = self.read_payload()
            url = str(payload.get("url", "")).strip()
            parsed = validate_http_url(url)
            platform = platform_for(parsed.hostname)

            if self.path == "/api/analyze":
                if platform:
                    return self.send_json(200, {
                        "platform": platform,
                        "kind": "platform",
                        "download_supported": False,
                        "message": (
                            f"Tautan {platform} berhasil dikenali. "
                            "Pengunduhan dari halaman platform belum tersedia; "
                            "gunakan fitur resmi atau media yang memang boleh kamu unduh."
                        ),
                    })
                return self.send_json(200, {
                    "platform": "Tautan langsung",
                    "kind": "direct",
                    "download_supported": True,
                    "message": (
                        "URL valid. Pengunduhan hanya dapat dilakukan jika tautan "
                        "mengarah langsung ke file audio/video publik yang boleh diunduh."
                    ),
                })

            if platform:
                return self.send_json(400, {
                    "error": (
                        f"Tautan {platform} dikenali, tetapi pengambilan media dari "
                        "halaman platform tidak didukung. Gunakan metode resmi."
                    )
                })

            # DNS diperiksa dan IP yang sama dipakai saat koneksi untuk mencegah DNS rebinding.
            try:
                response = open_pinned_url(url, timeout=NETWORK_TIMEOUT)
            except urllib.error.HTTPError as exc:
                if 300 <= exc.code < 400:
                    return self.send_json(400, {
                        "error": "Tautan mengalihkan ke alamat lain. Gunakan URL file langsung yang tepercaya."
                    })
                return self.send_json(502, {"error": f"Server sumber menolak permintaan (HTTP {exc.code})."})
            except (urllib.error.URLError, TimeoutError, OSError):
                return self.send_json(502, {"error": "Tidak dapat mengakses sumber media. Periksa tautan dan koneksi internet."})

            with response:
                final_url = response.geturl()
                final_parsed = validate_http_url(final_url)
                if platform_for(final_parsed.hostname):
                    return self.send_json(400, {"error": "Pengalihan ke platform sosial tidak didukung."})

                content_type = response.headers.get_content_type().lower()
                if not content_type.startswith(MEDIA_PREFIXES):
                    return self.send_json(415, {
                        "error": "Tautan tidak mengarah langsung ke file audio/video yang dikenali."
                    })

                declared_length = response.headers.get("Content-Length")
                if declared_length is not None:
                    try:
                        declared_size = int(declared_length)
                        if declared_size < 0:
                            return self.send_json(502, {"error": "Ukuran file dari server sumber tidak valid."})
                        if declared_size > MAX_BYTES:
                            return self.send_json(413, {"error": "File melebihi batas 200 MB."})
                    except ValueError:
                        return self.send_json(502, {"error": "Ukuran file dari server sumber tidak valid."})

                # Pesan kapasitas maksimum agar sumber tidak dapat melewati
                # batas penyimpanan dengan memberikan Content-Length palsu.
                if not reserve_download_space(MAX_BYTES):
                    return self.send_json(507, {
                        "error": "Penyimpanan sementara tidak mencukupi. Coba lagi setelah beberapa unduhan dibersihkan."
                    })
                reserved_amount = MAX_BYTES

                stem, extension = safe_filename(final_url, content_type)
                total = 0
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="wb", prefix=".niwan_", suffix=".part",
                        dir=DOWNLOADS, delete=False
                    ) as temporary_file:
                        temporary_path = Path(temporary_file.name)
                        with STORAGE_LOCK:
                            ACTIVE_TEMP_FILES.add(temporary_path)

                        while True:
                            chunk = response.read(64 * 1024)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > MAX_BYTES:
                                temporary_file.close()
                                temporary_path.unlink(missing_ok=True)
                                return self.send_json(413, {"error": "File melebihi batas 200 MB."})
                            temporary_file.write(chunk)

                    while True:
                        output = DOWNLOADS / f"{stem}_{secrets.token_hex(4)}{extension}"
                        with STORAGE_LOCK:
                            if output.exists():
                                continue
                            temporary_path.replace(output)
                            ACTIVE_TEMP_FILES.discard(temporary_path)
                            break
                except Exception:
                    if temporary_path is not None:
                        temporary_path.unlink(missing_ok=True)
                    raise

            return self.send_json(200, {
                "message": "Unduhan selesai.",
                "filename": output.name,
                "download_url": f"/downloads/{output.name}",
                "size_bytes": total,
                "content_type": content_type,
            })

        except OverflowError as exc:
            return self.send_json(413, {"error": str(exc)})
        except ValueError as exc:
            return self.send_json(400, {"error": str(exc)})
        except Exception:
            return self.send_json(500, {
                "error": "Terjadi kesalahan saat memproses permintaan. Periksa terminal server untuk diagnosis."
            })
        finally:
            try:
                if temporary_path is not None:
                    with STORAGE_LOCK:
                        ACTIVE_TEMP_FILES.discard(temporary_path)

                    try:
                        temporary_path.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        print(f"[NIWAN] Gagal membersihkan berkas sementara: {cleanup_error}")
            finally:
                try:
                    if reserved_amount:
                        release_download_space(reserved_amount)
                finally:
                    if self.path == "/api/download":
                        DOWNLOAD_SLOTS.release()

    def log_message(self, fmt, *args):
        print("[NIWAN]", fmt % args)


class LimitedThreadingHTTPServer(ThreadingHTTPServer):
    """Membatasi jumlah koneksi/handler aktif agar thread tidak tumbuh tanpa batas."""
    def __init__(self, *args, max_workers=32, **kwargs):
        self._worker_slots = BoundedSemaphore(max_workers)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._worker_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._worker_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._worker_slots.release()


def main():
    server = LimitedThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"NIWAN DOWNLOADER v0.7 berjalan pada {HOST}:{PORT}")
    print("Folder hasil unduhan: downloads/")
    print("Tekan Ctrl+C untuk menghentikan server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
