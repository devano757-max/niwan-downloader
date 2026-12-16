import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from networking.gallery_dl_job import MAX_PHOTO_BYTES
from services.downloader_service import MediaDownloadError
from services.photo_archive_service import PhotoArchiveService
from services.photo_download_service import PhotoDownloadService


class PhotoArchiveServiceTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.output = self.root / "output"
        self.source.mkdir()
        self.output.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def create_png(self, path):
        Image.new("RGB", (4, 4), (120, 80, 40)).save(path, format="PNG")

    def test_single_photo_preserves_original_png(self):
        source = self.source / "original.png"
        self.create_png(source)

        result = PhotoArchiveService.package(
            self.source, self.output, "uji"
        )

        output = Path(result["path"])
        self.assertTrue(output.is_file())
        self.assertEqual(result["photo_count"], 1)
        self.assertEqual(result["format"], "image")
        self.assertEqual(output.suffix, ".png")
        self.assertEqual(output.read_bytes(), source.read_bytes())

    def test_multiple_photos_are_packaged_into_zip(self):
        for name in ("satu.png", "dua.png", "tiga.png"):
            self.create_png(self.source / name)

        result = PhotoArchiveService.package(
            self.source, self.output, "album"
        )

        output = Path(result["path"])
        self.assertEqual(result["photo_count"], 3)
        self.assertEqual(result["format"], "zip")

        with zipfile.ZipFile(output, "r") as archive:
            self.assertEqual(len(archive.namelist()), 3)
            self.assertEqual(
                set(archive.namelist()),
                {"satu.png", "dua.png", "tiga.png"},
            )
            for name in archive.namelist():
                with Image.open(archive.open(name)) as image:
                    image.verify()

    def test_non_image_file_is_rejected(self):
        (self.source / "bukan_foto.txt").write_text(
            "bukan gambar", encoding="utf-8"
        )

        with self.assertRaises(ValueError):
            PhotoArchiveService.package(
                self.source, self.output, "uji"
            )

    def test_empty_source_directory_is_rejected(self):
        with self.assertRaises(ValueError):
            PhotoArchiveService.package(
                self.source, self.output, "kosong"
            )

    def test_more_than_50_photos_are_rejected(self):
        for index in range(51):
            self.create_png(self.source / f"foto_{index}.png")

        with self.assertRaises(ValueError):
            PhotoArchiveService.package(
                self.source, self.output, "terlalu_banyak"
            )


class PhotoDownloadServiceTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name)
        self.service = PhotoDownloadService()
        self.url = "https://www.instagram.com/p/PHOTO123/"

    def tearDown(self):
        self.temp.cleanup()

    def make_extractor(self):
        extr = Mock()
        extr.session = Mock()
        return extr

    def make_job(self, status=0):
        job = Mock()
        job._niwan_limits = {
            "files": 0,
            "bytes": 0,
            "max_bytes": MAX_PHOTO_BYTES,
        }
        job.run.return_value = status
        job.close_sessions = Mock()
        return job

    def fake_package(self, source_dir, output_dir, title):
        path = Path(output_dir) / "hasil_uji.png"
        data = b"hasil-foto-uji"
        path.write_bytes(data)

        return {
            "success": True,
            "filename": path.name,
            "path": str(path),
            "photo_count": 1,
            "size": len(data),
            "original_total_size": len(data),
            "format": "image",
        }

    def test_success_closes_session_and_cleans_temporary_folder(self):
        extr = self.make_extractor()
        job = self.make_job()
        temporary_paths = []

        def package(source_dir, output_dir, title):
            temporary_paths.append(Path(source_dir))
            self.assertTrue(Path(source_dir).is_dir())
            return self.fake_package(source_dir, output_dir, title)

        with patch(
            "services.photo_download_service.extractor.find",
            return_value=extr,
        ), patch(
            "services.photo_download_service.NiwanDownloadJob",
            return_value=job,
        ) as job_class, patch(
            "services.photo_download_service.PhotoArchiveService.package",
            side_effect=package,
        ):
            result = self.service.download(
                self.url, self.output, max_bytes=1024
            )

        self.assertTrue(result["success"])
        self.assertEqual(result["platform"], "Instagram")
        self.assertEqual(result["photo_count"], 1)
        self.assertEqual(job._niwan_limits["max_bytes"], 1024)
        job.close_sessions.assert_called_once()
        self.assertEqual(len(temporary_paths), 1)
        self.assertFalse(temporary_paths[0].exists())
        job_class.assert_called_once()

    def test_failed_job_closes_session_and_cleans_temporary_folder(self):
        extr = self.make_extractor()
        job = self.make_job(status=1)
        temporary_paths = []

        def capture_job(extractor, base_directory):
            temporary_paths.append(Path(base_directory))
            return job

        with patch(
            "services.photo_download_service.extractor.find",
            return_value=extr,
        ), patch(
            "services.photo_download_service.NiwanDownloadJob",
            side_effect=capture_job,
        ), patch(
            "services.photo_download_service.PhotoArchiveService.package"
        ) as package:
            with self.assertRaises(MediaDownloadError):
                self.service.download(self.url, self.output)

        package.assert_not_called()
        job.close_sessions.assert_called_once()
        self.assertEqual(len(temporary_paths), 1)
        self.assertFalse(temporary_paths[0].exists())

    def test_archive_failure_still_closes_session(self):
        extr = self.make_extractor()
        job = self.make_job()

        with patch(
            "services.photo_download_service.extractor.find",
            return_value=extr,
        ), patch(
            "services.photo_download_service.NiwanDownloadJob",
            return_value=job,
        ), patch(
            "services.photo_download_service.PhotoArchiveService.package",
            side_effect=ValueError("Arsip uji gagal"),
        ):
            with self.assertRaises(MediaDownloadError):
                self.service.download(self.url, self.output)

        job.close_sessions.assert_called_once()

    def test_invalid_size_limit_is_rejected_before_extractor(self):
        with patch(
            "services.photo_download_service.extractor.find"
        ) as find_extractor:
            with self.assertRaises(MediaDownloadError):
                self.service.download(
                    self.url,
                    self.output,
                    max_bytes=MAX_PHOTO_BYTES + 1,
                )

        find_extractor.assert_not_called()


if __name__ == "__main__":
    unittest.main()