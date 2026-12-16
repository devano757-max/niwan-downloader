import ctypes
import msvcrt
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from services.windows_file_guard import (
    WindowsFileGuard,
    WindowsFileGuardError,
)


@unittest.skipUnless(os.name == "nt", "Khusus Windows")
class TestWindowsFileGuard(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.guard = WindowsFileGuard(self.root)

    def tearDown(self):
        self.guard.close()
        self.temp.cleanup()

    def track_guard_closes(self):
        closed = []
        original = self.guard._close_handle

        def tracked(handle):
            if handle:
                value = ctypes.cast(
                    handle, ctypes.c_void_p
                ).value
                closed.append(value)
            original(handle)

        self.guard._close_handle = tracked
        return closed

    def test_stream_write_and_rollback(self):
        target = self.root / "data.bin"
        target.write_bytes(b"DATA_AWAL")

        with self.guard.open_file_stream("data.bin") as stream:
            stream.write(b"DATA_RUSAK")
            stream.flush()
            stream.seek(9)
            stream.truncate(9)
            stream.flush()

        self.assertEqual(target.read_bytes(), b"DATA_AWAL")
        self.assertTrue(stream.closed)

    def test_nested_valid_path(self):
        folder = self.root / "folder bertingkat"
        folder.mkdir()

        with self.guard.open_file_stream(
            r"folder bertingkat\hasil.mp3"
        ) as stream:
            stream.write(b"NIWAN")

        self.assertEqual(
            (folder / "hasil.mp3").read_bytes(),
            b"NIWAN",
        )

    def test_create_directories_creates_nested_folders(self):
        self.guard.create_directories(r"folder-baru\subfolder\hasil")

        target = self.root / "folder-baru" / "subfolder" / "hasil"

        self.assertTrue(target.is_dir())

    def test_create_directories_accepts_existing_folders(self):
        target = self.root / "folder-lama" / "subfolder"
        target.mkdir(parents=True)

        self.guard.create_directories(r"folder-lama\subfolder")

        self.assertTrue(target.is_dir())

    def test_create_directories_rejects_invalid_paths(self):
        invalid_paths = [
            r"..\\outside",
            r"folder\\..\\outside",
            r".\\outside",
            "",
            r"C:\\outside",
            "folder:stream",
            "folder.",
            "folder ",
        ]

        for name in invalid_paths:
            with self.subTest(path=name):
                with self.assertRaises(WindowsFileGuardError):
                    self.guard.create_directories(name)

    def test_ensure_directory_creates_missing_nested_folders(self):
        target = self.root / "storage-baru" / "nested" / "hasil"

        result = WindowsFileGuard.ensure_directory(target)

        self.assertTrue(target.is_dir())
        self.assertEqual(result, target.resolve())

    def test_ensure_directory_accepts_existing_folder(self):
        result = WindowsFileGuard.ensure_directory(self.root)

        self.assertTrue(self.root.is_dir())
        self.assertEqual(result, self.root.resolve())

    def test_invalid_paths_are_rejected(self):
        invalid_paths = [
            r"..\outside.bin",
            r"folder\..\outside.bin",
            r".\outside.bin",
            "",
            "file.bin:stream",
            "nama.",
            "nama ",
            r"\\server\share\file.bin",
            r"C:relative.bin",
        ]

        for name in invalid_paths:
            with self.subTest(path=name):
                with self.assertRaises(WindowsFileGuardError):
                    with self.guard.open_file_stream(name):
                        pass

    def test_open_file_handle_is_closed_by_guard(self):
        closed = self.track_guard_closes()

        with self.guard.open_file("native.bin") as handle:
            native_handle = ctypes.cast(
                handle, ctypes.c_void_p
            ).value

        self.assertIn(native_handle, closed)

    def test_stream_owns_handle_after_transfer(self):
        closed = self.track_guard_closes()

        with self.guard.open_file_stream("stream.bin") as stream:
            native_handle = msvcrt.get_osfhandle(
                stream.fileno()
            )
            stream.write(b"AMAN")
            stream.flush()

        self.assertTrue(stream.closed)
        self.assertNotIn(native_handle, closed)

    def test_conversion_failure_closes_original_handle(self):
        closed = self.track_guard_closes()
        captured = []

        def fail_conversion(raw_handle, flags):
            captured.append(raw_handle)
            raise OSError("Simulasi kegagalan konversi")

        with patch(
            "msvcrt.open_osfhandle",
            side_effect=fail_conversion,
        ):
            with self.assertRaises(WindowsFileGuardError):
                with self.guard.open_file_stream("gagal.bin"):
                    pass

        self.assertEqual(len(captured), 1)
        self.assertIn(captured[0], closed)

    def test_fdopen_failure_closes_descriptor(self):
        closed = self.track_guard_closes()
        captured = []

        def fail_fdopen(fd, *args, **kwargs):
            captured.append(fd)
            captured.append(
                msvcrt.get_osfhandle(fd)
            )
            raise OSError("Simulasi kegagalan fdopen")

        with patch("os.fdopen", side_effect=fail_fdopen):
            with self.assertRaises(OSError):
                with self.guard.open_file_stream("fdopen.bin"):
                    pass

        fd = captured[0]
        native_handle = captured[1]

        with self.assertRaises(OSError):
            os.fstat(fd)

        self.assertNotIn(native_handle, closed)

    def test_exception_closes_stream(self):
        stream = None

        with self.assertRaises(RuntimeError):
            with self.guard.open_file_stream("exception.bin") as stream:
                stream.write(b"DATA")
                raise RuntimeError("Simulasi exception")

        self.assertTrue(stream.closed)

    def test_existing_only_rejects_missing_file(self):
        target = self.root / "belum-ada.bin"

        with self.assertRaises(WindowsFileGuardError):
            with self.guard.open_file_stream(
                "belum-ada.bin", create_if_missing=False
            ):
                pass

        self.assertFalse(target.exists())

    def test_existing_only_can_write_existing_file(self):
        target = self.root / "sudah-ada.bin"
        target.write_bytes(b"AWAL")

        with self.guard.open_file_stream(
            "sudah-ada.bin", create_if_missing=False
        ) as stream:
            stream.write(b"-LANJUT")

        self.assertEqual(target.read_bytes(), b"AWAL-LANJUT")

    def test_closed_guard_rejects_new_file(self):
        self.guard.close()

        with self.assertRaises(WindowsFileGuardError):
            with self.guard.open_file_stream("closed.bin"):
                pass


if __name__ == "__main__":
    unittest.main()
