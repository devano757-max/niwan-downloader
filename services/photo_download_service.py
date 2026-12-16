import tempfile
from pathlib import Path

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


class PhotoDownloadService:
    """Mengambil foto publik melalui extractor yang diamankan NIWAN."""

    def download(
        self,
        url,
        output_dir,
        max_bytes=MAX_PHOTO_BYTES,
    ):
        platform = identify_platform(url)

        if platform == "facebook":
            url = route_facebook_photo_to_album(url)

        if (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int)
            or max_bytes < 1
            or max_bytes > MAX_PHOTO_BYTES
        ):
            raise MediaDownloadError("Batas ukuran foto tidak valid.")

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


        job = None

        try:
            with tempfile.TemporaryDirectory(
                prefix="niwan_photo_"
            ) as temporary_dir:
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

                result = PhotoArchiveService.package(
                    temporary_dir,
                    destination,
                    title=f"foto_{platform}",
                )

                if (
                    result["photo_count"] < 1
                    or result["photo_count"] > MAX_PHOTO_FILES
                    or result["original_total_size"] > max_bytes
                    or result["size"] > max_bytes
                ):
                    Path(result["path"]).unlink(missing_ok=True)
                    raise MediaDownloadError(
                        "Hasil foto melewati batas yang diizinkan."
                    )

                result["platform"] = platform
                return result

        except MediaDownloadError:
            raise
        except Exception as exc:
            raise MediaDownloadError(
                "Foto tidak dapat diambil. Kiriman mungkin privat, "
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


__all__ = ["PhotoDownloadService"]
