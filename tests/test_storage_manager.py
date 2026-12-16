import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from threading import Barrier, Thread

from services.storage_manager import StorageManager, StorageError, MIB
from services.windows_file_guard import WindowsFileGuard


class StorageManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.manager = StorageManager(
            self.root,
            max_storage_bytes=450 * MIB,
            max_output_bytes=200 * MIB,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_reserves_capacity_for_job(self):
        self.assertTrue(self.manager.reserve("job-1", 200 * MIB))
        status = self.manager.status()
        self.assertEqual(status["reserved_bytes"], 200 * MIB)
        self.assertEqual(status["active_jobs"], 1)

    def test_rejects_reservation_over_global_limit(self):
        self.assertFalse(self.manager.reserve("job-1", 451 * MIB))
        self.assertEqual(self.manager.status()["active_jobs"], 0)

    def test_rejects_reservation_when_disk_and_reservations_exceed_limit(self):
        (self.root / "existing.bin").write_bytes(b"x" * (300 * MIB))
        self.assertFalse(self.manager.reserve("job-1", 200 * MIB))

    def test_existing_files_reduce_available_capacity(self):
        (self.root / "existing.bin").write_bytes(b"x" * (100 * MIB))
        self.assertTrue(self.manager.reserve("job-1", 200 * MIB))
        self.assertEqual(self.manager.status()["available_bytes"], 150 * MIB)

    def test_rejects_duplicate_job_reservation(self):
        self.manager.reserve("job-1", 100 * MIB)
        with self.assertRaises(StorageError):
            self.manager.reserve("job-1", 100 * MIB)

    def test_get_workspace_usage_counts_registered_file(self):
        self.manager.reserve("job-1", 100)

        path = self.manager.register_path("job-1", "video.part")
        path.write_bytes(b"x" * 60)

        self.assertEqual(
            self.manager.get_workspace_usage("job-1"),
            60,
        )

    def test_get_workspace_usage_sums_multiple_files(self):
        self.manager.reserve("job-1", 100)

        first = self.manager.register_path("job-1", "video.part")
        second = self.manager.register_path("job-1", "audio.part")

        first.write_bytes(b"x" * 40)
        second.write_bytes(b"y" * 35)

        self.assertEqual(
            self.manager.get_workspace_usage("job-1"),
            75,
        )

    def test_can_write_respects_actual_workspace_usage(self):
        self.manager.reserve("job-1", 100)

        path = self.manager.register_path("job-1", "video.part")
        path.write_bytes(b"x" * 80)

        self.assertTrue(self.manager.can_write("job-1", 20))
        self.assertFalse(self.manager.can_write("job-1", 21))

    def test_resolve_storage_path_rejects_junction(self):
        junction = self.root / "junction"
        target = junction / "video.part"

        with patch.object(
            Path,
            "is_junction",
            autospec=True,
            side_effect=lambda path: path == junction,
        ):
            with self.assertRaises(StorageError):
                self.manager._resolve_storage_path(target)

    def test_write_chunk_writes_registered_file(self):
        self.manager.reserve("job-1", 100)
        path = self.manager.register_path("job-1", "video.part")

        written = self.manager.write_chunk("job-1", path, b"video-data")

        self.assertEqual(written, 10)
        self.assertEqual(path.read_bytes(), b"video-data")
        self.assertEqual(self.manager.get_workspace_usage("job-1"), 10)

    def test_write_chunk_rejects_reservation_overflow(self):
        self.manager.reserve("job-1", 5)
        path = self.manager.register_path("job-1", "video.part")

        self.manager.write_chunk("job-1", path, b"1234")

        with self.assertRaises(StorageError):
            self.manager.write_chunk("job-1", path, b"56")

        self.assertEqual(path.read_bytes(), b"1234")

    def test_write_chunk_rejects_unregistered_path(self):
        self.manager.reserve("job-1", 100)

        with self.assertRaises(StorageError):
            self.manager.write_chunk(
                "job-1",
                self.root / "unknown.part",
                b"data",
            )

    def test_write_chunk_restores_file_after_partial_write_failure(self):
        self.manager.reserve("job-1", 100)
        path = self.manager.register_path("job-1", "video.part")
        path.write_bytes(b"data-lama")

        original_open = Path.open

        class PartialFailureStream:
            def __enter__(self):
                self.stream = original_open(path, "ab", buffering=0)
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                self.stream.close()

            def write(self, data):
                self.stream.write(data[:2])
                raise OSError("Simulasi penulisan parsial")

            def seek(self, *args):
                return self.stream.seek(*args)

            def truncate(self, *args):
                return self.stream.truncate(*args)

            def tell(self):
                return self.stream.tell()

            def flush(self):
                return self.stream.flush()

        original_guard_open = WindowsFileGuard.open_file_stream

        def patched_guard_open(guard, relative_path, create_if_missing=True):
            if Path(relative_path) == Path("video.part"):
                return PartialFailureStream()
            return original_guard_open(
                guard,
                relative_path,
                create_if_missing=create_if_missing,
            )

        with patch.object(
            WindowsFileGuard,
            "open_file_stream",
            patched_guard_open,
        ):
            with self.assertRaises(StorageError):
                self.manager.write_chunk("job-1", path, b"data-baru")

        self.assertEqual(path.read_bytes(), b"data-lama")

    def test_write_chunk_restores_file_after_flush_failure(self):
        self.manager.reserve("job-1", 100)
        path = self.manager.register_path("job-1", "video.part")
        path.write_bytes(b"data-lama")

        original_open = Path.open

        class FlushFailureStream:
            def __enter__(self):
                self.stream = original_open(path, "ab", buffering=0)
                self.flush_calls = 0
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                self.stream.close()

            def write(self, data):
                return self.stream.write(data)

            def seek(self, *args):
                return self.stream.seek(*args)

            def truncate(self, *args):
                return self.stream.truncate(*args)

            def tell(self):
                return self.stream.tell()

            def flush(self):
                self.flush_calls += 1
                if self.flush_calls == 1:
                    raise OSError("Simulasi kegagalan flush")
                return self.stream.flush()

        original_guard_open = WindowsFileGuard.open_file_stream

        def patched_guard_open(guard, relative_path, create_if_missing=True):
            if Path(relative_path) == Path("video.part"):
                return FlushFailureStream()
            return original_guard_open(
                guard,
                relative_path,
                create_if_missing=create_if_missing,
            )

        with patch.object(
            WindowsFileGuard,
            "open_file_stream",
            patched_guard_open,
        ):
            with self.assertRaises(StorageError):
                self.manager.write_chunk("job-1", path, b"data-baru")

        self.assertEqual(path.read_bytes(), b"data-lama")

    def test_write_chunk_rejects_non_bytes_data(self):
        self.manager.reserve("job-1", 100)
        path = self.manager.register_path("job-1", "video.part")

        with self.assertRaises(TypeError):
            self.manager.write_chunk("job-1", path, "bukan bytes")

    def test_workspace_limit_is_checked(self):
        self.manager.reserve("job-1", 100)
        self.assertTrue(self.manager.check_workspace_size("job-1", 60, 40))
        self.assertFalse(self.manager.check_workspace_size("job-1", 60, 41))

    def test_output_limit_is_checked(self):
        self.assertTrue(self.manager.check_output_size(200 * MIB))
        self.assertFalse(self.manager.check_output_size(200 * MIB + 1))

    def test_active_registered_file_is_covered_by_reservation(self):
        self.manager.reserve("job-1", 100)
        path = self.manager.register_path("job-1", "job-1.part")
        path.write_bytes(b"x" * 80)

        status = self.manager.status()
        self.assertEqual(status["disk_used_bytes"], 0)
        self.assertEqual(status["reserved_bytes"], 100)

        self.manager.unregister_path("job-1", path)
        self.assertEqual(self.manager.status()["disk_used_bytes"], 80)

    def test_rejects_path_registered_by_another_job(self):
        self.manager.reserve("job-1", 100)
        self.manager.reserve("job-2", 100)

        self.manager.register_path("job-1", "shared.part")

        with self.assertRaises(StorageError):
            self.manager.register_path("job-2", "shared.part")

    def test_same_job_can_register_its_path_again(self):
        self.manager.reserve("job-1", 100)

        first = self.manager.register_path("job-1", "job-1.part")
        second = self.manager.register_path("job-1", "job-1.part")

        self.assertEqual(first, second)

    def test_release_is_safe_when_called_twice(self):
        self.manager.reserve("job-1", 100)
        self.assertTrue(self.manager.release("job-1"))
        self.assertFalse(self.manager.release("job-1"))
        self.assertEqual(self.manager.status()["reserved_bytes"], 0)

    def test_rejects_path_outside_storage_directory(self):
        self.manager.reserve("job-1", 100)
        with self.assertRaises(StorageError):
            self.manager.register_path("job-1", self.root.parent / "outside.bin")


    def test_rejects_symbolic_link(self):
        self.manager.reserve("job-1", 100)

        link = self.root / "link.bin"

        with patch.object(
            Path,
            "is_symlink",
            autospec=True,
            side_effect=lambda path: path == link,
        ):
            with self.assertRaises(StorageError):
                self.manager.register_path("job-1", link)

    def test_rejects_operations_without_reservation(self):
        with self.assertRaises(StorageError):
            self.manager.check_workspace_size("missing", 0, 1)

        with self.assertRaises(StorageError):
            self.manager.register_path("missing", "missing.part")

    def test_concurrent_reservations_do_not_overbook_storage(self):
        barrier = Barrier(3)
        results = []
        result_lock = __import__("threading").Lock()

        def worker(job_id):
            barrier.wait()
            result = self.manager.reserve(job_id, 300 * MIB)
            with result_lock:
                results.append(result)

        threads = [
            Thread(target=worker, args=("job-a",)),
            Thread(target=worker, args=("job-b",)),
        ]

        for thread in threads:
            thread.start()

        barrier.wait()

        for thread in threads:
            thread.join(timeout=3)

        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 1)
        self.assertEqual(self.manager.status()["reserved_bytes"], 300 * MIB)


if __name__ == "__main__":
    unittest.main()

