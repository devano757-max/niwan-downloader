import os
import re
import shutil
import tempfile
import uuid
import zipfile
import warnings

from PIL import Image

from pathlib import Path


class PhotoArchiveService:
    """Memvalidasi dan mengemas hasil foto asli NIWAN."""

    MAX_FILES = 50
    MAX_TOTAL_BYTES = 200 * 1024 * 1024

    IMAGE_SIGNATURES = {
        "jpg": (b"\xff\xd8\xff",),
        "png": (b"\x89PNG\r\n\x1a\n",),
        "gif": (b"GIF87a", b"GIF89a"),
        "bmp": (b"BM",),
        "tif": (b"II*\x00", b"MM\x00*"),
        "webp": (b"RIFF",),
        "avif": (b"\x00\x00\x00",),
    }

    EXTENSION_ALIASES = {
        "jpeg": "jpg",
        "jpg": "jpg",
        "png": "png",
        "gif": "gif",
        "bmp": "bmp",
        "tif": "tif",
        "tiff": "tif",
        "webp": "webp",
        "avif": "avif",
    }

    @staticmethod
    def _safe_name(value, fallback="foto"):
        value = str(value or "")
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)
        value = value.strip(" ._")
        return (value[:80] or fallback)

    @classmethod
    def _detect_image_format(cls, path):
        format_map = {
            "JPEG": "jpg",
            "PNG": "png",
            "GIF": "gif",
            "BMP": "bmp",
            "TIFF": "tif",
            "WEBP": "webp",
            "AVIF": "avif",
        }

        try:
            size = path.stat().st_size

            if size <= 0:
                raise ValueError("Berkas gambar kosong.")

            if size > cls.MAX_TOTAL_BYTES:
                raise ValueError("Ukuran gambar melewati batas.")

            with warnings.catch_warnings():
                warnings.simplefilter(
                    "error", Image.DecompressionBombWarning
                )

                with Image.open(path) as image:
                    detected = image.format
                    image.verify()

                # Buka kembali dan dekode seluruh data gambar.
                with Image.open(path) as image:
                    if image.format != detected:
                        raise ValueError("Format gambar berubah.")
                    image.load()

            result = format_map.get(detected)

            if result is None:
                raise ValueError(
                    f"Format gambar tidak diizinkan: {detected}"
                )

            return result

        except Exception as exc:
            raise ValueError(
                f"Gambar rusak, tidak valid, atau tidak didukung: {path.name}"
            ) from exc

    @classmethod
    def _collect_images(cls, source_dir):
        root = Path(source_dir).resolve(strict=True)

        if not root.is_dir():
            raise ValueError("Folder sementara foto tidak valid.")

        images = []
        total_bytes = 0

        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                raise ValueError("Tautan simbolis tidak diizinkan.")

            if path.is_dir():
                continue

            if not path.is_file():
                raise ValueError("Ditemukan jenis berkas yang tidak valid.")

            resolved = path.resolve(strict=True)

            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise ValueError(
                    "Berkas ditemukan di luar folder sementara."
                ) from exc

            # Periksa ukuran sebelum membuka dan mendekode gambar.
            size = resolved.stat().st_size

            if size <= 0:
                raise ValueError(f"Berkas gambar kosong: {path.name}")

            if size > cls.MAX_TOTAL_BYTES - total_bytes:
                raise ValueError("Total ukuran foto melebihi 200 MiB.")

            image_format = cls._detect_image_format(resolved)

            suffix = resolved.suffix.lower().lstrip(".")
            expected = cls.EXTENSION_ALIASES.get(suffix)

            if suffix and expected != image_format:
                raise ValueError(
                    f"Ekstensi tidak cocok dengan isi berkas: {path.name}"
                )

            total_bytes += size
            images.append((resolved, image_format, size))

            if len(images) > cls.MAX_FILES:
                raise ValueError("Jumlah foto melebihi 50 berkas.")

        if not images:
            raise ValueError("Tidak ditemukan foto untuk diproses.")

        return images, total_bytes

    @classmethod
    def package(cls, source_dir, output_dir, title="foto"):
        """Menghasilkan satu foto asli atau satu ZIP berisi semua foto."""
        destination = Path(output_dir).resolve(strict=True)

        if not destination.is_dir():
            raise ValueError("Folder tujuan tidak valid.")

        images, total_bytes = cls._collect_images(source_dir)
        safe_title = cls._safe_name(title)

        if len(images) == 1:
            source, image_format, size = images[0]
            filename = f"{safe_title}_{uuid.uuid4().hex[:8]}.{image_format}"
            final_path = destination / filename
            suffix = f".{image_format}"
        else:
            filename = f"{safe_title}_{uuid.uuid4().hex[:8]}.zip"
            final_path = destination / filename
            suffix = ".zip"

        fd, temporary_name = tempfile.mkstemp(
            prefix="niwan_photo_",
            suffix=suffix,
            dir=destination,
        )
        os.close(fd)
        temporary_path = Path(temporary_name)

        try:
            if len(images) == 1:
                shutil.copyfile(images[0][0], temporary_path)
            else:
                used_names = set()

                with zipfile.ZipFile(
                    temporary_path,
                    "w",
                    compression=zipfile.ZIP_STORED,
                    allowZip64=True,
                ) as archive:
                    for index, (source, image_format, _) in enumerate(
                        images, start=1
                    ):
                        stem = cls._safe_name(source.stem, "foto")
                        archive_name = f"{stem}.{image_format}"

                        if archive_name.lower() in used_names:
                            archive_name = (
                                f"{stem}_{index}.{image_format}"
                            )

                        used_names.add(archive_name.lower())
                        archive.write(source, arcname=archive_name)

            os.replace(temporary_path, final_path)

        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise

        return {
            "success": True,
            "filename": final_path.name,
            "path": str(final_path),
            "photo_count": len(images),
            "size": final_path.stat().st_size,
            "original_total_size": total_bytes,
            "format": "image" if len(images) == 1 else "zip",
        }


__all__ = ["PhotoArchiveService"]
