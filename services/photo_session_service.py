import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from PIL import Image
from gallery_dl import extractor

from networking.facebook_photo_url import route_facebook_photo_to_album
from networking.gallery_dl_job import (
    NiwanDownloadJob,
    MAX_PHOTO_FILES,
    MAX_PHOTO_BYTES,
)
from services.downloader_service import (
    identify_platform,
    MediaDownloadError,
)
from services.photo_archive_service import PhotoArchiveService


class PhotoSessionService:
    """Menyiapkan sesi pratinjau dan unduhan foto individual."""

    SESSION_TTL_SECONDS = 15 * 60
    MAX_ACTIVE_SESSIONS = 2

    _sessions = {}
    _lock = threading.RLock()

    def __init__(self, session_root):
        root = Path(session_root)
        root.mkdir(parents=True, exist_ok=True)
        self.session_root = root.resolve(strict=True)

        if not self.session_root.is_dir():
            raise MediaDownloadError(
                "Folder sesi foto tidak valid."
            )

    @classmethod
    def _remove_session_locked(cls, token):
        session = cls._sessions.pop(token, None)

        if session is not None:
            shutil.rmtree(
                session["directory"],
                ignore_errors=True,
            )

    @classmethod
    def _cleanup_expired_locked(cls):
        now = time.monotonic()

        expired = [
            token
            for token, session in cls._sessions.items()
            if now - session["created_at"] >= cls.SESSION_TTL_SECONDS
        ]

        for token in expired:
            cls._remove_session_locked(token)

        return expired

    @classmethod
    def cleanup_expired(cls):
        with cls._lock:
            return cls._cleanup_expired_locked()

    @classmethod
    def cleanup_orphaned_directories(cls, session_root):
        """Membersihkan folder sesi lama yang tidak tercatat di memori."""
        root = Path(session_root).resolve(strict=True)

        if not root.is_dir():
            return 0

        removed = 0

        with cls._lock:
            active = {
                Path(item["directory"]).resolve()
                for item in cls._sessions.values()
            }

            for item in root.iterdir():
                if item.is_symlink() or not item.is_dir():
                    continue

                try:
                    resolved = item.resolve(strict=True)
                    resolved.relative_to(root)
                except (OSError, RuntimeError, ValueError):
                    continue

                if resolved not in active:
                    shutil.rmtree(resolved, ignore_errors=True)
                    if not resolved.exists():
                        removed += 1

        return removed

    @staticmethod
    def _validate_max_bytes(max_bytes):
        if (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int)
            or max_bytes < 1
            or max_bytes > MAX_PHOTO_BYTES
        ):
            raise MediaDownloadError(
                "Batas ukuran foto tidak valid."
            )

    def prepare(self, url, max_bytes=MAX_PHOTO_BYTES):
        """Mengambil foto dan menyimpannya dalam sesi sementara."""

        self._validate_max_bytes(max_bytes)

        platform = identify_platform(url).lower()

        if platform not in ("instagram", "tiktok", "facebook"):
            raise MediaDownloadError(
                "Tautan ini bukan sumber foto yang didukung."
            )

        if platform == "facebook":
            url = route_facebook_photo_to_album(url)

        try:
            extr = extractor.find(url)
        except Exception as exc:
            raise MediaDownloadError(
                "Tautan tidak dapat dikenali oleh pengambil foto."
            ) from exc

        if extr is None:
            raise MediaDownloadError(
                "Jenis kiriman foto ini belum didukung."
            )

        token = uuid.uuid4().hex
        session_dir = None
        job = None

        try:
            with tempfile.TemporaryDirectory(
                prefix=f"niwan_photo_{token}_",
                dir=self.session_root,
            ) as temporary_dir:
                session_dir = Path(temporary_dir)

                job = NiwanDownloadJob(
                    extr,
                    base_directory=temporary_dir,
                )
                job._niwan_limits["max_bytes"] = max_bytes

                status = job.run()

                if status != 0:
                    raise MediaDownloadError(
                        "Pengambilan foto gagal atau tidak selesai."
                    )

                images, total_bytes = (
                    PhotoArchiveService._collect_images(
                        temporary_dir
                    )
                )

                if (
                    not images
                    or len(images) > MAX_PHOTO_FILES
                    or total_bytes > max_bytes
                ):
                    raise MediaDownloadError(
                        "Hasil foto melewati batas yang diizinkan."
                    )

                image_items = []

                for index, (path, image_format, size) in enumerate(
                    images
                ):
                    with Image.open(path) as image:
                        width, height = image.size

                    image_items.append({
                        "index": index,
                        "filename": path.name,
                        "relative_path": path.relative_to(
                            Path(temporary_dir)
                        ).as_posix(),
                        "format": image_format,
                        "size": size,
                        "width": width,
                        "height": height,
                    })

                # Folder sementara harus tetap hidup setelah
                # TemporaryDirectory selesai. Pindahkan ke nama sesi.
                persistent_dir = self.session_root / token

                if persistent_dir.exists():
                    raise MediaDownloadError(
                        "Sesi foto tidak dapat dibuat."
                    )

                os.replace(session_dir, persistent_dir)
                session_dir = persistent_dir

            with self._lock:
                self._cleanup_expired_locked()

                if len(self._sessions) >= self.MAX_ACTIVE_SESSIONS:
                    raise MediaDownloadError(
                        "Sesi foto sedang penuh. Coba lagi beberapa saat."
                    )

                self._sessions[token] = {
                    "directory": session_dir,
                    "images": image_items,
                    "platform": platform,
                    "created_at": time.monotonic(),
                }

            return {
                "success": True,
                "session_token": token,
                "platform": platform,
                "photo_count": len(image_items),
                "total_size": total_bytes,
                "images": image_items,
                "expires_in": self.SESSION_TTL_SECONDS,
            }

        except MediaDownloadError:
            if session_dir is not None:
                shutil.rmtree(session_dir, ignore_errors=True)
            raise
        except Exception as exc:
            if session_dir is not None:
                shutil.rmtree(session_dir, ignore_errors=True)

            raise MediaDownloadError(
                "Foto tidak dapat disiapkan. Kiriman mungkin privat, "
                "tidak tersedia, atau belum didukung."
            ) from exc
        finally:
            if job is not None:
                try:
                    job.close_sessions()
                except Exception:
                    pass
            else:
                session = getattr(extr, "session", None)
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass

    @classmethod
    def _get_session_locked(cls, token):
        if (
            not isinstance(token, str)
            or re.fullmatch(r"[a-f0-9]{32}", token) is None
        ):
            raise MediaDownloadError(
                "Sesi foto tidak valid atau sudah berakhir."
            )

        cls._cleanup_expired_locked()
        session = cls._sessions.get(token)

        if session is None:
            raise MediaDownloadError(
                "Sesi foto tidak ditemukan atau sudah kedaluwarsa."
            )

        return session

    @classmethod
    def get_preview_path(cls, token, index):
        """Mengambil lokasi satu foto untuk endpoint pratinjau."""

        if (
            isinstance(index, bool)
            or not isinstance(index, int)
            or index < 0
        ):
            raise MediaDownloadError(
                "Nomor foto tidak valid."
            )

        with cls._lock:
            session = cls._get_session_locked(token)

            if index >= len(session["images"]):
                raise MediaDownloadError(
                    "Foto yang diminta tidak ditemukan."
                )

            item = session["images"][index]
            root = session["directory"].resolve(strict=True)
            relative_value = item.get("relative_path")

            if not isinstance(relative_value, str) or not relative_value:
                raise MediaDownloadError(
                    "Lokasi foto tidak valid."
                )

            relative_parts = relative_value.split("/")

            if (
                relative_value.startswith("/")
                or any(part in ("", ".", "..") for part in relative_parts)
            ):
                raise MediaDownloadError(
                    "Lokasi foto tidak diizinkan."
                )

            path = root.joinpath(*relative_parts)

            # Tolak tautan simbolis pada setiap tingkat folder sebelum resolve.
            current = path
            while current != root:
                if current.is_symlink():
                    raise MediaDownloadError(
                        "Lokasi foto tidak diizinkan."
                    )
                current = current.parent

            resolved = path.resolve(strict=True)

            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise MediaDownloadError(
                    "Lokasi foto tidak diizinkan."
                ) from exc

            if (
                not resolved.is_file()
                or PhotoArchiveService._detect_image_format(
                    resolved
                ) != item["format"]
            ):
                raise MediaDownloadError(
                    "Berkas pratinjau tidak valid."
                )

            return resolved

    @classmethod
    def selected_size(cls, token, indices):
        """Memvalidasi pilihan dan menghitung kapasitas yang diperlukan."""
        if not isinstance(indices, list) or not indices:
            raise MediaDownloadError("Pilih minimal satu foto.")

        if len(indices) > MAX_PHOTO_FILES:
            raise MediaDownloadError(
                "Jumlah foto yang dipilih melewati batas."
            )

        if any(
            isinstance(index, bool)
            or not isinstance(index, int)
            or index < 0
            for index in indices
        ):
            raise MediaDownloadError("Pilihan foto tidak valid.")

        if len(set(indices)) != len(indices):
            raise MediaDownloadError(
                "Pilihan foto mengandung nomor yang sama."
            )

        with cls._lock:
            session = cls._get_session_locked(token)

            if any(index >= len(session["images"]) for index in indices):
                raise MediaDownloadError(
                    "Salah satu foto yang dipilih tidak ditemukan."
                )

            total_size = sum(
                session["images"][index]["size"]
                for index in indices
            )

            if total_size < 1 or total_size > MAX_PHOTO_BYTES:
                raise MediaDownloadError(
                    "Total ukuran foto pilihan tidak valid."
                )

            return total_size

    @classmethod
    def download_selected(cls, token, indices, output_dir):
        """Menyalin foto pilihan sebagai berkas individual."""

        if not isinstance(indices, list) or not indices:
            raise MediaDownloadError(
                "Pilih minimal satu foto."
            )

        if len(indices) > MAX_PHOTO_FILES:
            raise MediaDownloadError(
                "Jumlah foto yang dipilih melewati batas."
            )

        if any(
            isinstance(index, bool)
            or not isinstance(index, int)
            or index < 0
            for index in indices
        ):
            raise MediaDownloadError(
                "Pilihan foto tidak valid."
            )

        if len(set(indices)) != len(indices):
            raise MediaDownloadError(
                "Pilihan foto mengandung nomor yang sama."
            )

        destination = Path(output_dir)

        try:
            destination = destination.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise MediaDownloadError(
                "Folder penyimpanan foto tidak tersedia."
            ) from exc

        if not destination.is_dir():
            raise MediaDownloadError(
                "Folder penyimpanan foto tidak valid."
            )

        created_files = []

        with cls._lock:
            session = cls._get_session_locked(token)

            if any(index >= len(session["images"]) for index in indices):
                raise MediaDownloadError(
                    "Salah satu foto yang dipilih tidak ditemukan."
                )

            try:
                total_size = sum(
                    session["images"][index]["size"]
                    for index in indices
                )

                if total_size > MAX_PHOTO_BYTES:
                    raise MediaDownloadError(
                        "Total ukuran foto pilihan melewati batas."
                    )

                for index in indices:
                    item = session["images"][index]
                    source = cls.get_preview_path(token, index)

                    image_format = PhotoArchiveService._detect_image_format(
                        source
                    )

                    if image_format != item["format"]:
                        raise MediaDownloadError(
                            "Format foto berubah dan tidak dapat diunduh."
                        )

                    filename = (
                        f"foto_{index + 1:02d}_"
                        f"{uuid.uuid4().hex[:8]}."
                        f"{image_format}"
                    )
                    final_path = destination / filename

                    fd, temporary_name = tempfile.mkstemp(
                        prefix="niwan_photo_",
                        suffix=f".{image_format}",
                        dir=destination,
                    )
                    os.close(fd)
                    temporary_path = Path(temporary_name)

                    try:
                        shutil.copyfile(source, temporary_path)
                        os.replace(temporary_path, final_path)
                    except Exception:
                        temporary_path.unlink(missing_ok=True)
                        raise

                    created_files.append({
                        "filename": final_path.name,
                        "path": str(final_path),
                        "size": final_path.stat().st_size,
                        "format": image_format,
                    })

                return {
                    "success": True,
                    "photo_count": len(created_files),
                    "files": created_files,
                }

            except Exception as exc:
                for item in created_files:
                    Path(item["path"]).unlink(missing_ok=True)

                if isinstance(exc, MediaDownloadError):
                    raise

                raise MediaDownloadError(
                    "Foto pilihan gagal disimpan."
                ) from exc

    @classmethod
    def release(cls, token):
        """Mengakhiri sesi dan menghapus foto sementara."""

        with cls._lock:
            if (
                not isinstance(token, str)
                or re.fullmatch(r"[a-f0-9]{32}", token) is None
            ):
                return False

            existed = token in cls._sessions
            cls._remove_session_locked(token)
            return existed


__all__ = ["PhotoSessionService"]
