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

from services.downloader_service import (DownloaderService, MediaAnalysisError, MediaDownloadError)
from services.photo_download_service import PhotoDownloadService
from services.photo_session_service import PhotoSessionService

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DOWNLOADS = BASE / "downloads"
DOWNLOADS.mkdir(exist_ok=True)
PHOTO_SESSION_ROOT = BASE / "photo_sessions"
PHOTO_SESSION_ROOT.mkdir(exist_ok=True)
PHOTO_SESSION_LOCK = Lock()
PHOTO_SESSION_RESERVATIONS = {}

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
    "instagr.am": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "fb.gg": "Facebook",
    "fb.me": "Facebook",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
}


def extract_first_http_url(text):
    """Ekstrak URL http(s) pertama jika pengguna menempel teks tambahan bersama tautan."""
    if not isinstance(text, str):
        return ""
    cleaned = text.strip()
    if not cleaned:
        return ""
    if cleaned.lower().startswith(("http://", "https://")) and not any(ch.isspace() for ch in cleaned):
        return cleaned
    match = re.search(r"https?://[^\s<>\"']+", cleaned, flags=re.IGNORECASE)
    if not match:
        return cleaned
    return match.group(0).rstrip(".,);!?'\"")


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


def release_photo_session_reservation(token):
    """Lepaskan kapasitas yang dipesan oleh satu sesi foto."""
    with PHOTO_SESSION_LOCK:
        amount = PHOTO_SESSION_RESERVATIONS.pop(token, 0)

    if amount:
        release_download_space(amount)


def cleanup_photo_sessions():
    """Bersihkan sesi kedaluwarsa dan lepaskan reservasi penyimpanannya."""
    expired = PhotoSessionService.cleanup_expired()

    for token in expired:
        release_photo_session_reservation(token)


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
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://www.googletagmanager.com https://static.cloudflareinsights.com; "
            "style-src 'self'; "
            "img-src 'self' https://www.google-analytics.com; "
            "font-src 'self'; "
            "connect-src 'self' https://www.google-analytics.com https://region1.google-analytics.com https://cloudflareinsights.com; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
        )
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
        cleanup_photo_sessions()
        request_path = urlparse(self.path).path

        preview_match = re.fullmatch(
            r"/photo-preview/([a-f0-9]{32})/([0-9]{1,2})",
            request_path,
        )
        if preview_match:
            token, index_text = preview_match.groups()

            try:
                image_path = PhotoSessionService.get_preview_path(
                    token, int(index_text)
                )
                image_file = image_path.open("rb")
            except (MediaDownloadError, OSError, ValueError):
                return self.send_json(
                    404, {"error": "Pratinjau foto tidak ditemukan atau sesi berakhir."}
                )

            try:
                with image_file:
                    file_size = image_path.stat().st_size
                    content_type = mimetypes.guess_type(image_path.name)[0]
                    if not content_type or not content_type.startswith("image/"):
                        return self.send_json(
                            415, {"error": "Format pratinjau foto tidak didukung."}
                        )

                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(file_size))
                    self.send_header("Content-Disposition", "inline")
                    self.end_headers()

                    while chunk := image_file.read(64 * 1024):
                        self.wfile.write(chunk)
            except OSError:
                return
            return

        if request_path.startswith("/photo-preview/"):
            return self.send_json(404, {"error": "Pratinjau foto tidak ditemukan."})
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

    def handle_photo_post(self):
        """Menangani persiapan, pilihan unduhan, dan pelepasan sesi foto."""
        needs_slot = self.path != "/api/photo/release"

        if needs_slot and not DOWNLOAD_SLOTS.acquire(blocking=False):
            return self.send_json(
                503,
                {"error": "Server sedang memproses unduhan lain. Coba lagi sebentar."},
            )

        reserved_amount = 0
        created_paths = []
        download_complete = False

        try:
            cleanup_photo_sessions()
            payload = self.read_payload()

            if self.path == "/api/photo/release":
                token = payload.get("session_token")
                if not isinstance(token, str):
                    raise ValueError("Token sesi foto tidak valid.")

                existed = PhotoSessionService.release(token)
                release_photo_session_reservation(token)

                if not existed:
                    return self.send_json(
                        404, {"error": "Sesi foto tidak ditemukan atau sudah berakhir."}
                    )

                return self.send_json(200, {
                    "success": True,
                    "message": "Sesi foto telah diakhiri.",
                })

            if self.path == "/api/photo/prepare":
                url = payload.get("url")
                parsed = validate_http_url(url)
                platform = platform_for(parsed.hostname)

                if platform not in ("TikTok", "Instagram", "Facebook"):
                    return self.send_json(
                        400,
                        {"error": "Pratinjau foto hanya tersedia untuk TikTok, Instagram, dan Facebook."},
                    )

                if not reserve_download_space(MAX_BYTES):
                    return self.send_json(
                        507,
                        {"error": "Penyimpanan sementara tidak mencukupi untuk menyiapkan foto."},
                    )

                reserved_amount = MAX_BYTES
                result = PhotoSessionService(PHOTO_SESSION_ROOT).prepare(
                    url, max_bytes=MAX_BYTES
                )

                token = result.get("session_token")
                total_size = result.get("total_size")
                images = result.get("images")

                if (
                    not isinstance(token, str)
                    or re.fullmatch(r"[a-f0-9]{32}", token) is None
                    or isinstance(total_size, bool)
                    or not isinstance(total_size, int)
                    or not 1 <= total_size <= MAX_BYTES
                    or not isinstance(images, list)
                    or not 1 <= len(images) <= 50
                ):
                    if isinstance(token, str):
                        PhotoSessionService.release(token)
                    raise MediaDownloadError(
                        "Informasi sesi foto tidak memenuhi pemeriksaan keamanan."
                    )

                # Sisakan reservasi sesuai ukuran foto yang benar-benar disimpan.
                release_download_space(MAX_BYTES - total_size)
                reserved_amount = total_size

                with PHOTO_SESSION_LOCK:
                    PHOTO_SESSION_RESERVATIONS[token] = total_size

                reserved_amount = 0

                safe_images = []
                for item in images:
                    index = item.get("index")
                    width = item.get("width")
                    height = item.get("height")
                    image_format = item.get("format")
                    size = item.get("size")

                    if (
                        isinstance(index, bool)
                        or not isinstance(index, int)
                        or not 0 <= index < len(images)
                        or isinstance(width, bool)
                        or not isinstance(width, int)
                        or width < 1
                        or isinstance(height, bool)
                        or not isinstance(height, int)
                        or height < 1
                        or image_format not in (
                            "jpg", "jpeg", "png", "gif", "bmp",
                            "tif", "tiff", "webp", "avif",
                        )
                        or isinstance(size, bool)
                        or not isinstance(size, int)
                        or size < 1
                    ):
                        PhotoSessionService.release(token)
                        release_photo_session_reservation(token)
                        raise MediaDownloadError(
                            "Data pratinjau foto tidak valid."
                        )

                    safe_images.append({
                        "index": index,
                        "width": width,
                        "height": height,
                        "format": image_format,
                        "size": size,
                        "preview_url": f"/photo-preview/{token}/{index}",
                    })

                return self.send_json(200, {
                    "success": True,
                    "session_token": token,
                    "platform": platform,
                    "photo_count": len(safe_images),
                    "total_size": total_size,
                    "expires_in": result.get("expires_in"),
                    "images": safe_images,
                })

            if self.path == "/api/photo/download-selected":
                token = payload.get("session_token")
                indices = payload.get("indices")

                if not isinstance(token, str):
                    raise ValueError("Token sesi foto tidak valid.")

                service = PhotoSessionService(PHOTO_SESSION_ROOT)
                selected_size = service.selected_size(token, indices)

                if not reserve_download_space(selected_size):
                    return self.send_json(
                        507,
                        {"error": "Penyimpanan tidak mencukupi untuk menyimpan foto pilihan."},
                    )

                reserved_amount = selected_size
                result = service.download_selected(
                    token, indices, DOWNLOADS
                )

                files = result.get("files") if isinstance(result, dict) else None
                if (
                    not isinstance(files, list)
                    or len(files) != len(indices)
                    or not files
                ):
                    raise MediaDownloadError(
                        "Hasil unduhan foto tidak memenuhi pemeriksaan."
                    )

                safe_files = []
                downloads_root = DOWNLOADS.resolve(strict=True)

                for item in files:
                    filename = item.get("filename")
                    path_value = item.get("path")

                    if (
                        not isinstance(filename, str)
                        or re.fullmatch(
                            r"foto_[0-9]{2}_[a-f0-9]{8}\."
                            r"(jpg|jpeg|png|gif|bmp|tif|tiff|webp|avif)",
                            filename,
                        ) is None
                        or not isinstance(path_value, str)
                    ):
                        raise MediaDownloadError(
                            "Nama berkas hasil foto tidak valid."
                        )

                    candidate = Path(path_value)
                    if candidate.is_symlink():
                        raise MediaDownloadError(
                            "Berkas hasil foto tidak valid."
                        )

                    verified = candidate.resolve(strict=True)
                    if verified.parent != downloads_root or verified.name != filename:
                        raise MediaDownloadError(
                            "Lokasi berkas hasil foto tidak valid."
                        )

                    file_size = verified.stat().st_size
                    if (
                        not verified.is_file()
                        or file_size < 1
                        or file_size > MAX_BYTES
                        or item.get("size") != file_size
                    ):
                        raise MediaDownloadError(
                            "Ukuran berkas hasil foto tidak valid."
                        )

                    created_paths.append(verified)
                    safe_files.append({
                        "filename": filename,
                        "download_url": f"/downloads/{filename}",
                        "size_bytes": file_size,
                        "content_type": (
                            mimetypes.guess_type(filename)[0]
                            or "application/octet-stream"
                        ),
                    })

                response = self.send_json(200, {
                    "success": True,
                    "photo_count": len(safe_files),
                    "files": safe_files,
                })
                download_complete = True
                return response

            return self.send_json(404, {"error": "Endpoint foto tidak ditemukan."})

        except MediaDownloadError as exc:
            return self.send_json(422, {"error": str(exc)})
        except OverflowError as exc:
            return self.send_json(413, {"error": str(exc)})
        except ValueError as exc:
            return self.send_json(400, {"error": str(exc)})
        except Exception:
            return self.send_json(
                500,
                {"error": "Terjadi kesalahan saat memproses sesi foto. Periksa terminal server."},
            )
        finally:
            if not download_complete:
                for item in created_paths:
                    try:
                        item.unlink(missing_ok=True)
                    except OSError:
                        pass

            if reserved_amount:
                release_download_space(reserved_amount)

            if needs_slot:
                DOWNLOAD_SLOTS.release()

    def do_POST(self):
        if self.path not in (
            "/api/analyze", "/api/download",
            "/api/photo/prepare", "/api/photo/download-selected",
            "/api/photo/release",
        ):
            return self.send_json(404, {"error": "Endpoint tidak ditemukan."})

        client_ip = self.client_address[0]
        if client_is_rate_limited(client_ip):
            return self.send_json(429, {"error": "Terlalu banyak permintaan. Coba lagi sekitar satu menit."})

        if self.path in (
            "/api/photo/prepare",
            "/api/photo/download-selected",
            "/api/photo/release",
        ):
            return self.handle_photo_post()

        if self.path == "/api/download":
            if not DOWNLOAD_SLOTS.acquire(blocking=False):
                return self.send_json(503, {"error": "Server sedang memproses unduhan lain. Coba lagi sebentar."})

        reserved_amount = 0
        temporary_path = None
        social_output_path = None
        social_download_complete = False

        try:
            if self.path == "/api/download":
                cleanup_downloads()
            payload = self.read_payload()
            url = extract_first_http_url(str(payload.get("url", "")))
            parsed = validate_http_url(url)
            platform = platform_for(parsed.hostname)

            output_format = "video"
            if self.path == "/api/download":
                output_format = payload.get("format", "video")
                if not isinstance(output_format, str) or output_format not in ("video", "mp3", "photo"):
                    return self.send_json(400, {
                        "error": "Format unduhan tidak valid."
                    })
                quality = payload.get("quality", "auto")
                allowed_qualities = {"auto", "360", "480", "720", "1080", "1440", "2160"}
                if not isinstance(quality, str) or quality not in allowed_qualities:
                    return self.send_json(400, {"error": "Pilihan resolusi tidak valid."})
                if output_format in ("mp3", "photo") and not platform:
                    return self.send_json(400, {
                        "error": (
                            "Fitur ini hanya tersedia untuk platform sosial yang didukung."
                        )
                    })
                if quality != "auto" and (output_format != "video" or not platform):
                    return self.send_json(400, {"error": "Pemilihan resolusi hanya tersedia untuk video platform yang didukung."})

            if self.path == "/api/analyze":
                if platform:
                    try:
                        analysis = DownloaderService().analyze(url)
                    except MediaAnalysisError as exc:
                        return self.send_json(422, {
                            "platform": platform,
                            "kind": "platform",
                            "download_supported": False,
                            "message": str(exc),
                        })

                    result = dict(analysis)
                    result.update({
                        "platform": platform,
                        "kind": "platform",
                        "download_supported": True,
                        "message": (
                            f"Media {platform} berhasil dianalisis. "
                            "Pengunduhan tersedia untuk media publik yang didukung."
                        ),
                    })
                    return self.send_json(200, result)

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
                if not reserve_download_space(MAX_BYTES):
                    return self.send_json(507, {
                        "error": (
                            "Penyimpanan sementara tidak mencukupi. "
                            "Coba lagi setelah beberapa unduhan dibersihkan."
                        )
                    })

                reserved_amount = MAX_BYTES

                if output_format == "photo":
                    result = PhotoDownloadService().download(
                        url,
                        DOWNLOADS,
                        max_bytes=MAX_BYTES,
                    )
                else:
                    download_options = {"max_bytes": MAX_BYTES}
                    if output_format == "mp3":
                        download_options["output_format"] = "mp3"
                    if quality != "auto":
                        download_options["quality"] = quality

                    result = DownloaderService().download(
                        url,
                        DOWNLOADS,
                        **download_options,
                    )

                if not isinstance(result, dict) or not result.get("success"):
                    raise MediaDownloadError(
                        "Layanan tidak memberikan hasil unduhan yang valid."
                    )

                filename = result.get("filename")
                path_value = result.get("path")

                if output_format == "photo":
                    photo_count = result.get("photo_count")
                    photo_format = result.get("format")
                    allowed_photo_extensions = {
                        ".jpg", ".jpeg", ".png", ".gif",
                        ".bmp", ".tif", ".tiff", ".webp", ".avif",
                    }

                    if (
                        isinstance(photo_count, bool)
                        or not isinstance(photo_count, int)
                        or not 1 <= photo_count <= 50
                        or photo_format not in ("image", "zip")
                        or (
                            photo_format == "zip"
                            and Path(str(filename)).suffix.lower() != ".zip"
                        )
                        or (
                            photo_format == "image"
                            and Path(str(filename)).suffix.lower()
                            not in allowed_photo_extensions
                        )
                    ):
                        raise MediaDownloadError(
                            "Informasi hasil foto tidak memenuhi pemeriksaan."
                        )

                if (
                    not isinstance(filename, str)
                    or not filename
                    or Path(filename).name != filename
                    or (
                        output_format == "mp3"
                        and Path(filename).suffix.lower() != ".mp3"
                    )
                    or not isinstance(path_value, str)
                    or not path_value
                ):
                    raise MediaDownloadError(
                        "Informasi berkas hasil unduhan tidak valid."
                    )

                candidate = Path(path_value)

                if candidate.is_symlink():
                    raise MediaDownloadError(
                        "Berkas hasil unduhan tidak valid."
                    )

                try:
                    verified_path = candidate.resolve(strict=True)
                    downloads_root = DOWNLOADS.resolve(strict=True)
                    file_size = verified_path.stat().st_size
                except (OSError, RuntimeError) as exc:
                    raise MediaDownloadError(
                        "Berkas hasil unduhan tidak ditemukan."
                    ) from exc

                if (
                    verified_path.parent != downloads_root
                    or verified_path.name != filename
                    or not verified_path.is_file()
                    or file_size < 1
                    or file_size > MAX_BYTES
                    or result.get("size") != file_size
                    or result.get("platform") != platform
                ):
                    raise MediaDownloadError(
                        "Berkas hasil unduhan tidak memenuhi pemeriksaan keamanan."
                    )

                social_output_path = verified_path
                if output_format == "mp3":
                    content_type = "audio/mpeg"
                elif output_format == "photo" and result.get("format") == "zip":
                    content_type = "application/zip"
                else:
                    content_type = (
                        mimetypes.guess_type(filename)[0]
                        or "application/octet-stream"
                    )

                response = self.send_json(200, {
                    "message": (
                        "Konversi dan unduhan MP3 selesai."
                        if output_format == "mp3"
                        else (
                            "Pengambilan foto selesai."
                            if output_format == "photo"
                            else "Unduhan selesai."
                        )
                    ),
                    "filename": filename,
                    "download_url": f"/downloads/{filename}",
                    "size_bytes": file_size,
                    "content_type": content_type,
                    "platform": platform,
                    "title": str(result.get("title") or "Media tanpa judul"),
                    **(
                        {"photo_count": result["photo_count"]}
                        if output_format == "photo"
                        else {}
                    ),
                })

                social_download_complete = True
                return response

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

        except MediaDownloadError as exc:
            return self.send_json(422, {"error": str(exc)})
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
                    if (
                        social_output_path is not None
                        and not social_download_complete
                    ):
                        try:
                            social_output_path.unlink(missing_ok=True)
                        except OSError as cleanup_error:
                            print(
                                f"[NIWAN] Gagal membersihkan hasil platform: {cleanup_error}"
                            )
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
    removed_sessions = PhotoSessionService.cleanup_orphaned_directories(
        PHOTO_SESSION_ROOT
    )
    if removed_sessions:
        print(f"[NIWAN] {removed_sessions} folder sesi foto lama dibersihkan.")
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
