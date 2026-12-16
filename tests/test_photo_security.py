import tempfile
import unittest
from pathlib import Path

from PIL import Image

from services.photo_archive_service import PhotoArchiveService


class PhotoFileSecurityTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.output = self.root / "output"
        self.source.mkdir()
        self.output.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_corrupt_image_is_rejected(self):
        path = self.source / "rusak.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\nini bukan gambar utuh")

        with self.assertRaises(ValueError):
            PhotoArchiveService.package(self.source, self.output)

    def test_fake_extension_is_rejected(self):
        path = self.source / "gambar.jpg"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(
            path, format="PNG"
        )

        with self.assertRaises(ValueError):
            PhotoArchiveService.package(self.source, self.output)

    def test_symbolic_link_is_rejected(self):
        outside = self.root / "gambar_luar.png"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(
            outside, format="PNG"
        )

        link = self.source / "tautan.png"

        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Pembuatan symlink tidak tersedia: {exc}")

        with self.assertRaises(ValueError):
            PhotoArchiveService.package(self.source, self.output)


if __name__ == "__main__":
    unittest.main()