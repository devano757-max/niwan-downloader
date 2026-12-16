"""Pengelola reservasi kapasitas untuk pekerjaan NIWAN Downloader."""

from pathlib import Path
from threading import RLock

from services.windows_file_guard import WindowsFileGuard, WindowsFileGuardError


MIB = 1024 * 1024


class StorageError(ValueError):
    """Kesalahan pengelolaan kapasitas penyimpanan."""


class StorageManager:
    def __init__(
        self,
        storage_dir,
        max_storage_bytes=450 * MIB,
        max_output_bytes=200 * MIB,
    ):
        self._configured_storage_dir = Path(storage_dir).absolute()
        self.storage_dir = WindowsFileGuard.ensure_directory(
            self._configured_storage_dir
        )

        self.max_storage_bytes = self._positive_int(
            max_storage_bytes, "max_storage_bytes"
        )
        self.max_output_bytes = self._positive_int(
            max_output_bytes, "max_output_bytes"
        )

        if self.max_output_bytes > self.max_storage_bytes:
            raise ValueError("Batas hasil akhir tidak boleh melebihi kapasitas total.")

        self._lock = RLock()
        self._reservations = {}
        self._active_paths = {}

    @staticmethod
    def _positive_int(value, name):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} harus berupa bilangan bulat positif.")
        return value

    @staticmethod
    def _nonnegative_int(value, name):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} harus berupa bilangan bulat nonnegatif.")
        return value

    @staticmethod
    def _validate_job_id(job_id):
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("ID pekerjaan tidak boleh kosong.")
        if len(job_id) > 128:
            raise ValueError("ID pekerjaan terlalu panjang.")
        return job_id

    def _resolve_storage_path(self, path):
        candidate = Path(path)

        if not candidate.is_absolute():
            candidate = self.storage_dir / candidate

        # Tolak symbolic link dan junction pada seluruh komponen jalur.
        for component in (candidate, *candidate.parents):
            try:
                is_symlink = component.is_symlink()
                is_junction = (
                    component.is_junction()
                    if hasattr(component, "is_junction")
                    else False
                )
            except OSError as exc:
                raise StorageError(
                    "Jenis jalur penyimpanan tidak dapat diperiksa."
                ) from exc

            if is_symlink or is_junction:
                raise StorageError(
                    "Symbolic link dan junction tidak diizinkan."
                )

        resolved = candidate.resolve(strict=False)

        try:
            resolved.relative_to(self.storage_dir)
        except ValueError:
            raise StorageError("Jalur berkas berada di luar direktori penyimpanan.")

        if resolved == self.storage_dir:
            raise StorageError("Jalur harus menunjuk ke berkas, bukan direktori utama.")

        return resolved

    def _disk_usage_locked(self):
        """Hitung berkas yang belum tercakup dalam reservasi aktif."""
        total = 0

        for item in self.storage_dir.rglob("*"):
            try:
                if item.is_symlink() or not item.is_file():
                    continue

                resolved = item.resolve(strict=True)

                if any(
                    resolved in paths
                    for paths in self._active_paths.values()
                ):
                    continue

                total += item.stat().st_size
            except (OSError, RuntimeError):
                continue

        return total

    def reserve(self, job_id, workspace_bytes):
        """Reservasi ruang kerja maksimum untuk satu pekerjaan."""
        job_id = self._validate_job_id(job_id)
        amount = self._positive_int(workspace_bytes, "workspace_bytes")

        if amount > self.max_storage_bytes:
            return False

        with self._lock:
            if job_id in self._reservations:
                raise StorageError("ID pekerjaan sudah memiliki reservasi.")

            used = self._disk_usage_locked()
            reserved = sum(self._reservations.values())

            if used + reserved + amount > self.max_storage_bytes:
                return False

            self._reservations[job_id] = amount
            self._active_paths[job_id] = set()
            return True

    def register_path(self, job_id, path):
        """Daftarkan berkas aktif sebelum pekerjaan membuatnya."""
        job_id = self._validate_job_id(job_id)
        resolved = self._resolve_storage_path(path)

        with self._lock:
            if job_id not in self._reservations:
                raise StorageError("Pekerjaan belum memiliki reservasi.")

            for owner, paths in self._active_paths.items():
                if owner != job_id and resolved in paths:
                    raise StorageError(
                        "Jalur berkas sudah digunakan pekerjaan lain."
                    )

            self._active_paths[job_id].add(resolved)
            return resolved

    def unregister_path(self, job_id, path):
        """Lepaskan pendaftaran berkas setelah berkas tidak lagi aktif."""
        job_id = self._validate_job_id(job_id)
        resolved = self._resolve_storage_path(path)

        with self._lock:
            paths = self._active_paths.get(job_id)
            if paths is None:
                return False

            paths.discard(resolved)
            return True

    def get_workspace_usage(self, job_id):
        """Hitung ukuran aktual seluruh berkas terdaftar milik pekerjaan."""
        job_id = self._validate_job_id(job_id)

        with self._lock:
            paths = self._active_paths.get(job_id)
            if paths is None:
                raise StorageError("Pekerjaan tidak memiliki reservasi.")

            total = 0

            for path in paths:
                try:
                    if path.is_symlink():
                        raise StorageError(
                            "Berkas symbolic link tidak diizinkan."
                        )

                    if path.is_file():
                        total += path.stat().st_size

                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise StorageError(
                        "Ukuran berkas tidak dapat diperiksa."
                    ) from exc

            return total

    def can_write(self, job_id, incoming_bytes):
        """Periksa apakah data baru masih muat dalam reservasi pekerjaan."""
        incoming = self._nonnegative_int(
            incoming_bytes, "incoming_bytes"
        )
        current = self.get_workspace_usage(job_id)

        return self.check_workspace_size(
            job_id, current, incoming
        )

    def write_chunk(self, job_id, path, data):
        """Tulis data melalui handle aman dengan pemulihan saat gagal."""
        job_id = self._validate_job_id(job_id)

        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("Data harus berupa bytes.")

        chunk = bytes(data)
        resolved = self._resolve_storage_path(path)

        with self._lock:
            paths = self._active_paths.get(job_id)

            if paths is None:
                raise StorageError("Pekerjaan tidak memiliki reservasi.")

            if resolved not in paths:
                raise StorageError("Berkas belum didaftarkan untuk pekerjaan.")

            for owner, active_paths in self._active_paths.items():
                if owner != job_id and resolved in active_paths:
                    raise StorageError(
                        "Jalur berkas sedang digunakan pekerjaan lain."
                    )

            other_usage = 0

            for active_path in paths:
                if active_path == resolved:
                    continue

                try:
                    if active_path.is_symlink():
                        raise StorageError(
                            "Berkas symbolic link tidak diizinkan."
                        )

                    if active_path.is_file():
                        other_usage += active_path.stat().st_size

                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise StorageError(
                        "Ukuran ruang kerja tidak dapat diperiksa."
                    ) from exc

            reservation = self._reservations[job_id]

            if other_usage + len(chunk) > reservation:
                raise StorageError(
                    "Penulisan ditolak karena melewati batas reservasi."
                )

            relative_path = resolved.relative_to(self.storage_dir)

            def append_chunk(stream):
                stream.seek(0, 2)
                original_size = stream.tell()

                if other_usage + original_size + len(chunk) > reservation:
                    raise StorageError(
                        "Penulisan ditolak karena melewati batas reservasi."
                    )

                try:
                    written = stream.write(chunk)

                    if written != len(chunk):
                        raise OSError(
                            "Penulisan hanya berhasil sebagian."
                        )

                    stream.flush()

                except (OSError, StorageError) as write_error:
                    try:
                        stream.seek(original_size)
                        stream.truncate(original_size)
                        stream.flush()
                    except OSError as recovery_error:
                        raise StorageError(
                            "Penulisan gagal dan pemulihan ukuran berkas "
                            "juga gagal. Kondisi berkas perlu diperiksa."
                        ) from recovery_error

                    raise StorageError(
                        "Penulisan gagal. Ukuran berkas telah "
                        "dikembalikan ke kondisi semula."
                    ) from write_error

            try:
                with WindowsFileGuard(
                    self._configured_storage_dir
                ) as guard:
                    try:
                        with guard.open_file_stream(
                            relative_path,
                            create_if_missing=False,
                        ) as stream:
                            append_chunk(stream)

                    except WindowsFileGuardError as open_error:
                        if open_error.errno != 2:
                            raise

                        # Berkas belum ada. Pastikan kapasitas cukup
                        # sebelum meminta guard membuat berkas baru.
                        if other_usage + len(chunk) > reservation:
                            raise StorageError(
                                "Penulisan ditolak karena melewati "
                                "batas reservasi."
                            )

                        with guard.open_file_stream(
                            relative_path,
                            create_if_missing=True,
                        ) as stream:
                            append_chunk(stream)

            except StorageError:
                raise
            except OSError as exc:
                raise StorageError(
                    "Gagal membuka atau menulis berkas dengan aman."
                ) from exc

            return len(chunk)

    def check_workspace_size(self, job_id, current_bytes, incoming_bytes=0):
        """Pastikan ukuran ruang kerja tidak melewati reservasi."""
        job_id = self._validate_job_id(job_id)
        current = self._nonnegative_int(current_bytes, "current_bytes")
        incoming = self._nonnegative_int(incoming_bytes, "incoming_bytes")

        with self._lock:
            reserved = self._reservations.get(job_id)
            if reserved is None:
                raise StorageError("Pekerjaan tidak memiliki reservasi.")

            return current + incoming <= reserved

    def check_output_size(self, output_bytes):
        """Periksa batas ukuran hasil akhir per pekerjaan."""
        size = self._nonnegative_int(output_bytes, "output_bytes")
        return size <= self.max_output_bytes

    def release(self, job_id):
        """Lepaskan reservasi; pemanggilan berulang aman."""
        job_id = self._validate_job_id(job_id)

        with self._lock:
            existed = job_id in self._reservations
            self._reservations.pop(job_id, None)
            self._active_paths.pop(job_id, None)
            return existed

    def status(self):
        """Ambil ringkasan kapasitas yang sedang digunakan."""
        with self._lock:
            disk_used = self._disk_usage_locked()
            reserved = sum(self._reservations.values())

            return {
                "disk_used_bytes": disk_used,
                "reserved_bytes": reserved,
                "available_bytes": max(
                    0, self.max_storage_bytes - disk_used - reserved
                ),
                "max_storage_bytes": self.max_storage_bytes,
                "active_jobs": len(self._reservations),
            }
