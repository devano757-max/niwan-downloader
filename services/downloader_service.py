"""Layanan analisis metadata media untuk NIWAN Downloader."""

import http.client
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from networking.niwan_ytdlp import NiwanYoutubeDL
from networking.safe_socket import create_public_connection
from networking.url_policy import NetworkPolicyError, validate_http_url


SUPPORTED_DOMAINS = {
    "instagram.com": "Instagram",
    "instagr.am": "Instagram",
    "tiktok.com": "TikTok",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "fb.gg": "Facebook",
    "fb.me": "Facebook",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
}

SHORTLINK_HOSTS = {
    "vt.tiktok.com",
    "vm.tiktok.com",
    "lite.tiktok.com",
    "t.tiktok.com",
    "youtu.be",
    "fb.watch",
    "fb.gg",
    "fb.me",
    "instagr.am",
}

COOKIES_DIR = Path(__file__).resolve().parent.parent / "cookies"

MAX_URL_LENGTH = 4096
MAX_FORMATS = 30
MAX_TITLE_LENGTH = 300
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {
    '.mp4', '.webm', '.mkv', '.mov', '.m4v', '.3gp', '.flv', '.ts'
}
ALLOWED_AUDIO_SOURCE_EXTENSIONS = {
    '.mp4', '.webm', '.mkv', '.mov', '.m4a', '.mp3',
    '.opus', '.ogg', '.oga', '.aac', '.wav', '.flac',
    '.3gp', '.m4v', '.ts'
}


class MediaAnalysisError(ValueError):
    """Kesalahan validasi atau analisis media."""


class MediaDownloadError(ValueError):
    """Kesalahan validasi atau pengunduhan media."""


def identify_platform(url):
    """Kenali hanya domain resmi platform yang didukung."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
        raise MediaAnalysisError("Tautan kosong atau terlalu panjang.")

    try:
        parsed = validate_http_url(url)
    except NetworkPolicyError as exc:
        raise MediaAnalysisError(str(exc)) from exc

    hostname = (parsed.hostname or "").lower().rstrip(".")

    for domain, platform in SUPPORTED_DOMAINS.items():
        if hostname == domain or hostname.endswith("." + domain):
            return platform

    raise MediaAnalysisError("Platform ini belum didukung NIWAN Downloader.")


def _safe_text(value, limit):
    if not isinstance(value, str):
        return ""

    cleaned = "".join(
        char for char in value
        if char.isprintable() or char in "\t "
    )
    return cleaned.strip()[:limit]


def _safe_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value >= 0:
        return value
    return None


SUPPORTED_VIDEO_QUALITIES = (2160, 1440, 1080, 720, 480, 360)


def _effective_resolution(width, height):
    """Hitung resolusi efektif (sisi terpendek) untuk video lanskap maupun vertikal."""
    w = width if isinstance(width, int) and not isinstance(width, bool) and width > 0 else None
    h = height if isinstance(height, int) and not isinstance(height, bool) and height > 0 else None
    if w is not None and h is not None:
        return min(w, h)
    return h if h is not None else w


class _NiwanYdlLogger:
    """Menangkap pesan warning/error yt-dlp untuk log server tanpa membocorkannya ke UI."""

    def __init__(self):
        self.warnings = []
        self.errors = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        text = str(msg or "").strip()
        if text and len(self.warnings) < 10:
            self.warnings.append(text[:300])

    def error(self, msg):
        text = str(msg or "").strip()
        if text and len(self.errors) < 10:
            self.errors.append(text[:300])

    def summary(self):
        parts = []
        if self.errors:
            parts.append("errors=" + " | ".join(self.errors[-3:]))
        if self.warnings:
            parts.append("warnings=" + " | ".join(self.warnings[-2:]))
        return "; ".join(parts)


def _is_shortlink_url(url):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        path = parsed.path or ""
    except ValueError:
        return False
    if host in SHORTLINK_HOSTS:
        return True
    if (host == "tiktok.com" or host.endswith(".tiktok.com")) and path.startswith("/t/"):
        return True
    return False


def _safe_request_location(url, timeout=10, method="HEAD"):
    """Kirim permintaan HTTP/HTTPS aman tanpa redirect otomatis untuk membaca header Location."""
    parsed = validate_http_url(url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname
    port = parsed.port or (443 if scheme == "https" else 80)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"

    if scheme == "https":
        conn = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ssl.create_default_context()
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)

    conn._create_connection = create_public_connection
    try:
        conn.request(
            method,
            target,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                "Connection": "close",
            },
        )
        resp = conn.getresponse()
        status = resp.status
        location = resp.getheader("Location")
        return status, location
    finally:
        conn.close()


def resolve_shortlink(url, timeout=10, max_redirects=5):
    """Expand shortlink platform secara aman (anti-SSRF) hingga ke URL platform tujuan."""
    if not _is_shortlink_url(url):
        return url

    current = url
    for _ in range(max_redirects):
        try:
            status, location = _safe_request_location(current, timeout=timeout, method="HEAD")
            if status in (403, 405, 501) and not location:
                status, location = _safe_request_location(current, timeout=timeout, method="GET")
        except Exception as exc:
            print(
                f"[NIWAN] Shortlink resolve dilewati ({urlsplit(current).hostname}): "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            return current

        if status not in (301, 302, 303, 307, 308) or not location:
            break

        next_url = urljoin(current, location.strip())
        try:
            validate_http_url(next_url)
            identify_platform(next_url)
        except (NetworkPolicyError, MediaAnalysisError):
            # Jangan ikuti redirect keluar dari platform resmi yang didukung.
            break

        current = next_url
        if not _is_shortlink_url(current):
            break

    if current != url:
        print(
            f"[NIWAN] Shortlink diperluas: {urlsplit(url).hostname} -> {urlsplit(current).hostname}",
            flush=True,
        )
    return current


def _detect_js_runtimes():
    """Deteksi runtime JS (deno/node) untuk pemecahan challenge YouTube yt-dlp."""
    runtimes = {}
    deno_path = shutil.which("deno")
    if deno_path:
        runtimes["deno"] = {"path": deno_path}
    node_path = shutil.which("node")
    if node_path:
        runtimes["node"] = {"path": node_path}
    return runtimes


def _friendly_error_message(platform, raw_text, is_download=False):
    """Ubah error mentah platform menjadi pesan ramah & spesifik tanpa membocorkan detail internal."""
    low = (raw_text or "").lower()
    if any(k in low for k in (
        "not be comfortable for some audiences",
        "confirm your age",
        "age-restricted",
        "age restricted",
        "inappropriate for some users",
    )):
        return (
            f"Konten {platform} ini dibatasi usia atau ditandai sensitif oleh platform "
            "sehingga memerlukan login dan tidak dapat diunduh."
        )
    if any(k in low for k in (
        "private video",
        "account is private",
        "log in for access",
        "login required",
        "empty media response",
        "sign in to view",
        "members-only",
        "only available to",
    )):
        return (
            f"Konten {platform} ini bersifat privat atau memerlukan login "
            "sehingga tidak dapat diakses."
        )
    if any(k in low for k in (
        "video unavailable",
        "has been removed",
        "has been deleted",
        "does not exist",
        "status code 404",
        "http error 404",
        "item doesn't exist",
    )):
        return f"Konten {platform} ini sudah dihapus atau tidak lagi tersedia."
    if any(k in low for k in (
        "not available in your country",
        "geo-restricted",
        "region",
    )):
        return f"Konten {platform} ini dibatasi wilayah (region-locked) oleh platform."
    if any(k in low for k in (
        "no video formats found",
        "only images are available",
        "unsupported url",
    )):
        return (
            f"Tautan {platform} ini bukan video publik yang didukung "
            "(kemungkinan kiriman foto/slideshow atau halaman profil)."
        )
    if any(k in low for k in ("drm", "copyright claim")):
        return f"Konten {platform} ini dilindungi hak cipta atau DRM sehingga tidak dapat diunduh."

    if is_download:
        return (
            "Media gagal diunduh. Konten mungkin tidak tersedia, "
            "format tidak cocok, atau unduhan dibatasi platform."
        )
    return (
        "Media tidak dapat dianalisis. Konten mungkin privat, "
        "tidak tersedia, atau tidak didukung."
    )


def _resolve_cookiefile(platform):
    """Cari file cookies.txt opsional per platform (tanpa menampilkan isinya)."""
    plat_key = (platform or "").strip().lower()
    candidates = []
    if plat_key:
        env_specific = os.environ.get(f"NIWAN_COOKIES_{plat_key.upper()}", "").strip()
        if env_specific:
            candidates.append(Path(env_specific))
        candidates.append(COOKIES_DIR / f"{plat_key}.txt")

    env_global = os.environ.get("NIWAN_COOKIES_FILE", "").strip()
    if env_global:
        candidates.append(Path(env_global))
    candidates.append(COOKIES_DIR / "cookies.txt")

    for candidate in candidates:
        try:
            if candidate.exists() and not candidate.is_symlink() and candidate.is_file():
                if candidate.stat().st_size > 0:
                    return str(candidate.resolve(strict=True))
        except OSError:
            continue
    return None


def _public_format_info(item):
    """Ambil informasi format tanpa membocorkan URL media sementara."""
    return {
        "format_id": _safe_text(str(item.get("format_id") or ""), 40),
        "ext": _safe_text(str(item.get("ext") or ""), 12),
        "resolution": _safe_text(str(item.get("resolution") or ""), 40),
        "width": _safe_number(item.get("width")),
        "height": _safe_number(item.get("height")),
        "filesize": _safe_number(item.get("filesize")),
        "filesize_approx": _safe_number(item.get("filesize_approx")),
        "vcodec": _safe_text(str(item.get("vcodec") or ""), 40),
        "acodec": _safe_text(str(item.get("acodec") or ""), 40),
        "format_note": _safe_text(str(item.get("format_note") or ""), 80),
        "tbr": _safe_number(item.get("tbr")),
    }


class DownloaderService:
    """Analisis metadata media publik melalui yt-dlp yang diamankan NIWAN."""

    def __init__(
        self,
        ydl_factory=None,
        socket_timeout=15,
    ):
        self.ydl_factory = ydl_factory or NiwanYoutubeDL
        self.socket_timeout = max(5, min(int(socket_timeout), 30))

    def _probe_media(self, media_path, ffprobe):
        try:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-show_entries", "format=format_name:stream=codec_type,codec_name",
                    "-of", "json",
                    str(media_path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if result.returncode != 0:
                return None

            data = json.loads(result.stdout)
            streams = data.get("streams", [])
            codecs = {
                stream.get("codec_type"): stream.get("codec_name")
                for stream in streams
                if isinstance(stream, dict)
            }
            format_name = data.get("format", {}).get("format_name", "")
            return codecs, format_name
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            return None

    def _convert_av1_opus_to_mp4(self, source, max_bytes):
        if source.suffix.lower() != ".webm":
            return None

        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            return None

        source_info = self._probe_media(source, ffprobe)
        if source_info is None:
            return None

        source_codecs, _ = source_info
        if (
            source_codecs.get("video") != "av1"
            or source_codecs.get("audio") != "opus"
        ):
            return None

        output = source.with_name(source.stem + "_niwan.mp4")
        valid_output = False

        try:
            result = subprocess.run(
                [
                    ffmpeg,
                    "-n",
                    "-nostdin",
                    "-v", "error",
                    "-i", str(source),
                    "-map", "0:v:0",
                    "-map", "0:a:0",
                    "-c:v", "copy",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output),
                ],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )

            if result.returncode != 0 or not output.is_file():
                return None

            output_size = output.stat().st_size
            if output_size < 1 or output_size > max_bytes:
                return None

            output_info = self._probe_media(output, ffprobe)
            if output_info is None:
                return None

            output_codecs, format_name = output_info
            if (
                output_codecs.get("video") != "av1"
                or output_codecs.get("audio") != "aac"
                or "mp4" not in format_name.split(",")
            ):
                return None

            valid_output = True
            return output

        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        finally:
            if not valid_output:
                try:
                    output.unlink(missing_ok=True)
                except OSError:
                    pass

    def _convert_to_mp3(self, source, max_bytes):
        """Konversi aliran audio menjadi MP3 dan verifikasi hasilnya."""
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")

        if not ffmpeg or not ffprobe:
            raise MediaDownloadError(
                "Konversi MP3 memerlukan FFmpeg dan FFprobe."
            )

        source_info = self._probe_media(source, ffprobe)
        if source_info is None:
            raise MediaDownloadError(
                "Sumber audio tidak dapat diverifikasi."
            )

        source_codecs, _ = source_info
        if not source_codecs.get("audio"):
            raise MediaDownloadError(
                "Sumber media tidak memiliki aliran audio."
            )

        output = source.with_name(source.stem + "_niwan.mp3")
        valid_output = False

        try:
            result = subprocess.run(
                [
                    ffmpeg,
                    "-n",
                    "-nostdin",
                    "-v", "error",
                    "-i", str(source),
                    "-map", "0:a:0",
                    "-vn",
                    "-c:a", "libmp3lame",
                    "-b:a", "192k",
                    "-id3v2_version", "3",
                    str(output),
                ],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )

            if result.returncode != 0 or not output.is_file():
                raise MediaDownloadError(
                    "Konversi MP3 gagal. Sumber audio mungkin tidak cocok."
                )

            output_size = output.stat().st_size
            if output_size < 1 or output_size > max_bytes:
                raise MediaDownloadError(
                    "Ukuran hasil MP3 tidak memenuhi batas."
                )

            output_info = self._probe_media(output, ffprobe)
            if output_info is None:
                raise MediaDownloadError(
                    "Hasil MP3 tidak dapat diverifikasi."
                )

            output_codecs, format_name = output_info
            if (
                output_codecs.get("audio") != "mp3"
                or "mp3" not in format_name.split(",")
            ):
                raise MediaDownloadError(
                    "Hasil konversi bukan berkas MP3 yang valid."
                )

            valid_output = True
            return output

        except MediaDownloadError:
            raise
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise MediaDownloadError(
                "Konversi MP3 gagal diproses."
            ) from exc
        finally:
            if not valid_output:
                try:
                    output.unlink(missing_ok=True)
                except OSError:
                    pass

    def download(
        self,
        url,
        output_dir,
        max_bytes=MAX_DOWNLOAD_BYTES,
        output_format="video",
        quality="auto",
    ):
        """Unduh video sesuai kualitas sumber atau konversi audio menjadi MP3."""
        platform = identify_platform(url)
        if self.ydl_factory is NiwanYoutubeDL and _is_shortlink_url(url):
            url = resolve_shortlink(url, timeout=min(self.socket_timeout, 10))
            platform = identify_platform(url)

        if output_format not in ("video", "mp3"):
            raise MediaDownloadError("Format keluaran tidak didukung.")
        if quality == "auto":
            requested_height = None
        elif (isinstance(quality, str) and quality.isdigit()
              and int(quality) in SUPPORTED_VIDEO_QUALITIES and output_format == "video"):
            requested_height = int(quality)
        else:
            raise MediaDownloadError("Pilihan resolusi video tidak valid.")

        if (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int)
            or max_bytes < 1
            or max_bytes > MAX_DOWNLOAD_BYTES
        ):
            raise MediaDownloadError("Batas ukuran unduhan tidak valid.")

        target_dir = Path(output_dir)
        try:
            target_dir = target_dir.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise MediaDownloadError(
                "Folder penyimpanan tidak tersedia."
            ) from exc

        if not target_dir.is_dir():
            raise MediaDownloadError("Folder penyimpanan tidak valid.")

        def enforce_size_limit(progress):
            downloaded = progress.get("downloaded_bytes")
            total = progress.get("total_bytes")
            estimate = progress.get("total_bytes_estimate")
            frag_index = progress.get("fragment_index")

            for value in (downloaded, total):
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and value > max_bytes
                ):
                    raise MediaDownloadError(
                        "Ukuran media melebihi batas 200 MiB."
                    )

            # Abaikan lonjakan estimasi awal pada fragmen HLS yang belum stabil.
            if (
                isinstance(estimate, (int, float))
                and not isinstance(estimate, bool)
                and estimate > max_bytes
            ):
                is_early_fragment = (
                    isinstance(frag_index, int)
                    and not isinstance(frag_index, bool)
                    and frag_index < 10
                    and (not isinstance(downloaded, (int, float)) or downloaded < 10 * 1024 * 1024)
                )
                if not is_early_fragment:
                    raise MediaDownloadError(
                        "Ukuran media melebihi batas 200 MiB."
                    )

        try:
            with tempfile.TemporaryDirectory(
                prefix="niwan_tmp_",
                dir=str(target_dir),
                ignore_cleanup_errors=True,
            ) as temporary_dir:
                if output_format == "mp3":
                    format_selector = "bestaudio/best"
                elif requested_height is None:
                    format_selector = "bestvideo*+bestaudio/best"
                else:
                    h = requested_height
                    format_selector = (
                        f"bestvideo[aspect_ratio>=1][height<={h}]+bestaudio/"
                        f"bestvideo[aspect_ratio<1][width<={h}]+bestaudio/"
                        f"bestvideo[height<={h}]+bestaudio/"
                        f"best[aspect_ratio>=1][height<={h}]/"
                        f"best[aspect_ratio<1][width<={h}]/"
                        f"best[height<={h}]/best[width<={h}]"
                    )

                ydl_logger = _NiwanYdlLogger()
                options = {
                    "quiet": True,
                    "no_warnings": True,
                    "noplaylist": True,
                    "logger": ydl_logger,
                    "format": format_selector,
                    "format_sort": ["proto:https", "ext:mp4:m4a"],
                    "max_filesize": max_bytes,
                    "outtmpl": os.path.join(
                        temporary_dir, "%(id)s.%(ext)s"
                    ),
                    "nopart": True,
                    "overwrites": False,
                    "socket_timeout": self.socket_timeout,
                    "retries": 3,
                    "fragment_retries": 3,
                    "nocheckcertificate": False,
                    "enable_file_urls": False,
                    "progress_hooks": [enforce_size_limit],
                }
                if output_format == "video":
                    options["merge_output_format"] = "mp4"
                js_runtimes = _detect_js_runtimes()
                if js_runtimes:
                    options["js_runtimes"] = js_runtimes
                cookiefile = _resolve_cookiefile(platform)
                if cookiefile:
                    options["cookiefile"] = cookiefile

                ydl = self.ydl_factory(options)
                try:
                    try:
                        info = ydl.extract_info(url, download=True)
                    except Exception as first_exc:
                        if "HTTP Error 403" not in str(first_exc):
                            raise
                        print(
                            f"[NIWAN] Deteksi HTTP 403 sementara ({platform}), mencoba ulang sekali...",
                            flush=True,
                        )
                        close = getattr(ydl, "close", None)
                        if callable(close):
                            try:
                                close()
                            except Exception:
                                pass
                        for leftover in Path(temporary_dir).iterdir():
                            try:
                                if leftover.is_file():
                                    leftover.unlink(missing_ok=True)
                            except OSError:
                                pass
                        ydl = self.ydl_factory(options)
                        info = ydl.extract_info(url, download=True)

                    if not isinstance(info, dict):
                        raise MediaDownloadError(
                            "Platform tidak memberikan hasil unduhan valid."
                        )

                    if info.get("_type") in ("playlist", "multi_video"):
                        raise MediaDownloadError(
                            "Unduhan playlist atau kumpulan video belum didukung."
                        )

                    actual_resolutions = []
                    res = _effective_resolution(info.get("width"), info.get("height"))
                    if res is not None:
                        actual_resolutions.append(res)
                    for selected in info.get("requested_formats") or []:
                        if isinstance(selected, dict):
                            res = _effective_resolution(
                                selected.get("width"), selected.get("height")
                            )
                            if res is not None:
                                actual_resolutions.append(res)
                    actual_height = max(actual_resolutions, default=None)
                    if requested_height is not None and (actual_height is None or actual_height < requested_height):
                        raise MediaDownloadError(f"Resolusi {requested_height}p tidak tersedia atau tidak dapat diverifikasi dari sumber.")

                    candidates = [
                        item for item in Path(temporary_dir).iterdir()
                        if item.is_file() and not item.is_symlink()
                    ]

                    if len(candidates) != 1:
                        raise MediaDownloadError(
                            "Hasil unduhan tidak valid atau tidak tunggal."
                        )

                    downloaded_file = candidates[0]
                    extension = downloaded_file.suffix.lower()

                    allowed_extensions = (
                        ALLOWED_AUDIO_SOURCE_EXTENSIONS
                        if output_format == "mp3"
                        else ALLOWED_VIDEO_EXTENSIONS
                    )
                    if extension not in allowed_extensions:
                        raise MediaDownloadError(
                            "Format sumber media hasil unduhan tidak didukung."
                        )

                    size = downloaded_file.stat().st_size

                    if size < 1 or size > max_bytes:
                        raise MediaDownloadError(
                            "Ukuran hasil unduhan tidak memenuhi batas."
                        )

                    if output_format == "mp3":
                        downloaded_file = self._convert_to_mp3(
                            downloaded_file, max_bytes
                        )
                        extension = ".mp3"
                        size = downloaded_file.stat().st_size
                    else:
                        converted_file = self._convert_av1_opus_to_mp4(
                            downloaded_file, max_bytes
                        )
                        if converted_file is not None:
                            downloaded_file = converted_file
                            extension = ".mp4"
                            size = downloaded_file.stat().st_size

                    final_path = target_dir / (
                        uuid.uuid4().hex + extension
                    )
                    os.replace(downloaded_file, final_path)

                    return {
                        "success": True,
                        "platform": platform,
                        "title": _safe_text(
                            str(info.get("title") or "Media tanpa judul"),
                            MAX_TITLE_LENGTH,
                        ),
                        "filename": final_path.name,
                        "path": str(final_path),
                        "size": size,
                        "extension": extension,
                        "height": actual_height,
                    }

                finally:
                    close = getattr(ydl, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass

        except MediaDownloadError:
            raise
        except Exception as exc:
            raw_detail = ydl_logger.summary() if "ydl_logger" in locals() else ""
            suffix = f" | {raw_detail}" if raw_detail else ""
            print(
                f"[NIWAN] Download gagal ({platform}, format={output_format}, quality={quality}): "
                f"{type(exc).__name__}: {exc}{suffix}",
                flush=True,
            )
            raise MediaDownloadError(
                _friendly_error_message(platform, f"{exc} {raw_detail}", is_download=True)
            ) from exc

    def analyze(self, url):
        platform = identify_platform(url)
        if self.ydl_factory is NiwanYoutubeDL and _is_shortlink_url(url):
            url = resolve_shortlink(url, timeout=min(self.socket_timeout, 10))
            platform = identify_platform(url)

        ydl_logger = _NiwanYdlLogger()
        options = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "logger": ydl_logger,
            "socket_timeout": self.socket_timeout,
            "retries": 2,
            "fragment_retries": 2,
            "nocheckcertificate": False,
            "enable_file_urls": False,
        }
        js_runtimes = _detect_js_runtimes()
        if js_runtimes:
            options["js_runtimes"] = js_runtimes
        cookiefile = _resolve_cookiefile(platform)
        if cookiefile:
            options["cookiefile"] = cookiefile

        ydl = self.ydl_factory(options)

        try:
            info = ydl.extract_info(url, download=False)

            if not isinstance(info, dict):
                raise MediaAnalysisError(
                    "Platform tidak memberikan informasi media yang valid."
                )

            if info.get("_type") in ("playlist", "multi_video"):
                raise MediaAnalysisError(
                    "Analisis daftar putar atau kumpulan video belum didukung."
                )

            raw_formats = info.get("formats") or []
            source_resolutions = []
            for item in raw_formats:
                if (
                    isinstance(item, dict)
                    and str(item.get("vcodec") or "none").lower() != "none"
                ):
                    res = _effective_resolution(
                        item.get("width"), item.get("height")
                    )
                    if res is not None:
                        source_resolutions.append(res)
            available_qualities = [
                quality for quality in SUPPORTED_VIDEO_QUALITIES
                if any(quality <= res <= quality + 8 for res in source_resolutions)
            ]
            formats = [
                _public_format_info(item)
                for item in raw_formats[:MAX_FORMATS]
                if isinstance(item, dict)
            ]

            return {
                "success": True,
                "platform": platform,
                "id": _safe_text(str(info.get("id") or ""), 100),
                "title": _safe_text(
                    str(info.get("title") or "Media tanpa judul"),
                    MAX_TITLE_LENGTH,
                ),
                "extractor": _safe_text(
                    str(info.get("extractor_key") or info.get("extractor") or ""),
                    80,
                ),
                "duration": _safe_number(info.get("duration")),
                # URL thumbnail mentah tidak diteruskan ke frontend.
                # Fitur gambar akan ditambahkan setelah tersedia pemuatan aman.
                "thumbnail": None,
                "formats": formats,
                "format_count": len(formats),
                "available_qualities": available_qualities,
            }

        except MediaAnalysisError:
            raise
        except Exception as exc:
            raw_detail = ydl_logger.summary()
            suffix = f" | {raw_detail}" if raw_detail else ""
            print(
                f"[NIWAN] Analisis gagal ({platform}): {type(exc).__name__}: {exc}{suffix}",
                flush=True,
            )
            raise MediaAnalysisError(
                _friendly_error_message(platform, f"{exc} {raw_detail}", is_download=False)
            ) from exc
        finally:
            close = getattr(ydl, "close", None)
            if callable(close):
                close()
