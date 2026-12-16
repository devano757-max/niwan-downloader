"""Pengamanan pembukaan berkas berbasis Windows Native API."""

import ctypes
import os
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path


class WindowsFileGuardError(OSError):
    """Kesalahan pembukaan berkas yang aman pada Windows."""


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", wintypes.LPWSTR),
    ]


class OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.ULONG),
        ("RootDirectory", wintypes.HANDLE),
        ("ObjectName", ctypes.POINTER(UNICODE_STRING)),
        ("Attributes", wintypes.ULONG),
        ("SecurityDescriptor", ctypes.c_void_p),
        ("SecurityQualityOfService", ctypes.c_void_p),
    ]


class IO_STATUS_BLOCK(ctypes.Structure):
    _fields_ = [
        ("Status", ctypes.c_void_p),
        ("Information", ctypes.c_size_t),
    ]


class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
    _fields_ = [
        ("FileAttributes", wintypes.DWORD),
        ("ReparseTag", wintypes.DWORD),
    ]


class WindowsFileGuard:
    """Membuka berkas relatif terhadap handle direktori yang diverifikasi."""

    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    FILE_SHARE_READ = 0x01
    FILE_SHARE_WRITE = 0x02

    FILE_LIST_DIRECTORY = 0x01
    FILE_READ_ATTRIBUTES = 0x80
    FILE_WRITE_DATA = 0x02
    SYNCHRONIZE = 0x00100000

    FILE_ATTRIBUTE_DIRECTORY = 0x10
    FILE_ATTRIBUTE_REPARSE_POINT = 0x400

    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000

    OPEN_EXISTING = 3

    OBJ_CASE_INSENSITIVE = 0x40
    OBJ_DONT_REPARSE = 0x1000

    FILE_DIRECTORY_FILE = 0x01
    FILE_NON_DIRECTORY_FILE = 0x40
    FILE_SYNCHRONOUS_IO_NONALERT = 0x20
    FILE_OPEN_REPARSE_POINT = 0x00200000

    FILE_OPEN = 1
    FILE_OPEN_IF = 3
    FILE_ATTRIBUTE_NORMAL = 0x80
    FILE_ATTRIBUTE_TAG_INFO_CLASS = 9

    @classmethod
    def ensure_directory(cls, storage_dir):
        """Buat direktori penyimpanan melalui induk yang telah diverifikasi."""
        target = Path(storage_dir).absolute()

        missing = []
        current = target

        while not current.exists():
            if current == current.parent:
                raise WindowsFileGuardError(
                    "Tidak ditemukan direktori induk yang dapat diverifikasi."
                )

            missing.append(current.name)
            current = current.parent

        if not current.is_dir():
            raise WindowsFileGuardError(
                "Direktori induk penyimpanan bukan sebuah folder."
            )

        with cls(current) as guard:
            if missing:
                guard.create_directories(
                    Path(*reversed(missing))
                )

        with cls(target):
            return target.resolve()

    def __init__(self, storage_dir):
        if os.name != "nt":
            raise OSError("WindowsFileGuard hanya tersedia pada Windows.")

        self._kernel32 = ctypes.WinDLL(
            "kernel32", use_last_error=True
        )
        self._ntdll = ctypes.WinDLL("ntdll")

        self._configure_api()

        self.storage_dir = Path(storage_dir).absolute()
        self._root_handle = None
        self._closed = False

        self._open_root()

    def _configure_api(self):
        self._kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        self._kernel32.CreateFileW.restype = wintypes.HANDLE

        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL

        self._kernel32.GetFileInformationByHandleEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        self._kernel32.GetFileInformationByHandleEx.restype = wintypes.BOOL

        self._kernel32.GetFinalPathNameByHandleW.argtypes = [
            wintypes.HANDLE,
            wintypes.LPWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self._kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD

        self._ntdll.NtCreateFile.argtypes = [
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.ULONG,
            ctypes.POINTER(OBJECT_ATTRIBUTES),
            ctypes.POINTER(IO_STATUS_BLOCK),
            ctypes.c_void_p,
            wintypes.ULONG,
            wintypes.ULONG,
            wintypes.ULONG,
            wintypes.ULONG,
            ctypes.c_void_p,
            wintypes.ULONG,
        ]
        self._ntdll.NtCreateFile.restype = ctypes.c_long

        self._ntdll.RtlNtStatusToDosError.argtypes = [ctypes.c_long]
        self._ntdll.RtlNtStatusToDosError.restype = wintypes.ULONG

    def _close_handle(self, handle):
        if handle:
            self._kernel32.CloseHandle(handle)

    def _get_attributes(self, handle):
        info = FILE_ATTRIBUTE_TAG_INFO()

        result = self._kernel32.GetFileInformationByHandleEx(
            handle,
            self.FILE_ATTRIBUTE_TAG_INFO_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )

        if not result:
            raise ctypes.WinError(ctypes.get_last_error())

        return info

    def _reject_reparse(self, handle, expect_directory):
        info = self._get_attributes(handle)
        attrs = info.FileAttributes

        if attrs & self.FILE_ATTRIBUTE_REPARSE_POINT:
            raise WindowsFileGuardError(
                "Reparse point, symbolic link, atau junction ditolak."
            )

        is_directory = bool(attrs & self.FILE_ATTRIBUTE_DIRECTORY)

        if is_directory != expect_directory:
            raise WindowsFileGuardError(
                "Jenis objek berkas tidak sesuai."
            )

    def _get_final_path(self, handle):
        buffer_size = 512

        while buffer_size <= 32768:
            buffer = ctypes.create_unicode_buffer(buffer_size)

            length = self._kernel32.GetFinalPathNameByHandleW(
                handle,
                buffer,
                buffer_size,
                0,
            )

            if not length:
                raise ctypes.WinError(ctypes.get_last_error())

            if length < buffer_size:
                return buffer.value

            buffer_size = length + 1

        raise WindowsFileGuardError(
            "Jalur aktual folder penyimpanan terlalu panjang."
        )

    @staticmethod
    def _normalize_path_for_compare(path):
        path = str(path)

        if path[:8].lower() == "\\\\?\\unc\\":
            path = "\\\\" + path[8:]
        elif path.startswith("\\\\?\\"):
            path = path[4:]

        return os.path.normcase(os.path.normpath(path))

    def _verify_root_path(self, handle):
        configured = os.path.abspath(str(self.storage_dir))
        actual = self._get_final_path(handle)

        configured_normalized = self._normalize_path_for_compare(
            configured
        )
        actual_normalized = self._normalize_path_for_compare(actual)

        if configured_normalized != actual_normalized:
            raise WindowsFileGuardError(
                "Lokasi aktual folder penyimpanan tidak cocok "
                "dengan jalur yang dikonfigurasi."
            )

    def _open_root(self):
        handle = self._kernel32.CreateFileW(
            str(self.storage_dir),
            self.FILE_LIST_DIRECTORY
            | self.FILE_READ_ATTRIBUTES
            | self.SYNCHRONIZE,
            self.FILE_SHARE_READ | self.FILE_SHARE_WRITE,
            None,
            self.OPEN_EXISTING,
            self.FILE_FLAG_BACKUP_SEMANTICS
            | self.FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )

        if not handle or handle == self.INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())

        try:
            self._reject_reparse(handle, expect_directory=True)
            self._verify_root_path(handle)
            self._root_handle = handle
        except Exception:
            self._close_handle(handle)
            raise

    def _open_relative_component(
        self,
        parent_handle,
        name,
        directory,
        create_if_missing=True,
        create_directory=False,
    ):
        encoded = name.encode("utf-16-le")
        name_buffer = ctypes.create_unicode_buffer(name)

        unicode_name = UNICODE_STRING(
            len(encoded),
            len(encoded) + 2,
            ctypes.cast(name_buffer, wintypes.LPWSTR),
        )

        attributes = OBJECT_ATTRIBUTES(
            ctypes.sizeof(OBJECT_ATTRIBUTES),
            parent_handle,
            ctypes.pointer(unicode_name),
            self.OBJ_CASE_INSENSITIVE | self.OBJ_DONT_REPARSE,
            None,
            None,
        )

        io_status = IO_STATUS_BLOCK()
        handle = wintypes.HANDLE()

        if directory:
            access = (
                self.FILE_LIST_DIRECTORY
                | self.FILE_READ_ATTRIBUTES
                | self.SYNCHRONIZE
            )
            disposition = (
                self.FILE_OPEN_IF if create_directory else self.FILE_OPEN
            )
            options = (
                self.FILE_DIRECTORY_FILE
                | self.FILE_SYNCHRONOUS_IO_NONALERT
                | self.FILE_OPEN_REPARSE_POINT
            )
        else:
            access = (
                self.FILE_WRITE_DATA
                | self.FILE_READ_ATTRIBUTES
                | self.SYNCHRONIZE
            )
            disposition = (
                self.FILE_OPEN_IF
                if create_if_missing
                else self.FILE_OPEN
            )
            options = (
                self.FILE_NON_DIRECTORY_FILE
                | self.FILE_SYNCHRONOUS_IO_NONALERT
                | self.FILE_OPEN_REPARSE_POINT
            )

        status = self._ntdll.NtCreateFile(
            ctypes.byref(handle),
            access,
            ctypes.byref(attributes),
            ctypes.byref(io_status),
            None,
            self.FILE_ATTRIBUTE_NORMAL,
            self.FILE_SHARE_READ | self.FILE_SHARE_WRITE,
            disposition,
            options,
            None,
            0,
        )

        if status < 0:
            error = self._ntdll.RtlNtStatusToDosError(status)
            raise WindowsFileGuardError(
                error,
                f"NtCreateFile gagal. NTSTATUS: 0x{status & 0xffffffff:08X}",
            )

        try:
            self._reject_reparse(
                handle, expect_directory=directory
            )
            return handle
        except Exception:
            self._close_handle(handle)
            raise

    def create_directories(self, relative_path):
        """Buat direktori bertingkat relatif terhadap root yang sudah diverifikasi."""
        if self._closed or not self._root_handle:
            raise WindowsFileGuardError(
                "Handle direktori utama sudah ditutup."
            )

        raw_path = os.fspath(relative_path)

        if not isinstance(raw_path, str) or not raw_path:
            raise WindowsFileGuardError(
                "Jalur direktori harus berupa teks yang valid."
            )

        relative = Path(raw_path)

        if relative.is_absolute():
            raise WindowsFileGuardError(
                "Jalur direktori harus relatif terhadap root."
            )

        raw_parts = raw_path.replace("/", os.sep).split(os.sep)

        if not raw_parts or any(
            part in ("", ".", "..") for part in raw_parts
        ):
            raise WindowsFileGuardError(
                "Komponen jalur direktori tidak valid."
            )

        parts = relative.parts

        if not parts or any(
            part in ("", ".", "..") for part in parts
        ):
            raise WindowsFileGuardError(
                "Komponen jalur direktori tidak valid."
            )

        if any(
            "\\" in part or "/" in part or ":" in part
            for part in parts
        ):
            raise WindowsFileGuardError(
                "Komponen jalur direktori tidak valid."
            )

        if any(part.endswith((".", " ")) for part in parts):
            raise WindowsFileGuardError(
                "Nama direktori tidak boleh diakhiri titik atau spasi."
            )

        opened_handles = []
        current = self._root_handle

        try:
            for part in parts:
                child = self._open_relative_component(
                    current,
                    part,
                    directory=True,
                    create_directory=True,
                )
                opened_handles.append(child)
                current = child
        finally:
            for handle in reversed(opened_handles):
                self._close_handle(handle)

    @contextmanager
    def _open_file_handle(self, relative_path, create_if_missing=True):
        """Kelola handle berkas dan direktori induk."""
        if self._closed or not self._root_handle:
            raise WindowsFileGuardError("Handle direktori utama sudah ditutup.")

        raw_path = os.fspath(relative_path)

        if not isinstance(raw_path, str) or not raw_path:
            raise WindowsFileGuardError("Jalur harus berupa teks yang valid.")

        relative = Path(raw_path)

        if relative.is_absolute():
            raise WindowsFileGuardError(
                "Jalur harus relatif terhadap direktori penyimpanan."
            )

        raw_parts = raw_path.replace("/", os.sep).split(os.sep)

        if not raw_parts or any(part in ("", ".", "..") for part in raw_parts):
            raise WindowsFileGuardError("Komponen jalur tidak valid.")

        if any(part.endswith((".", " ")) for part in raw_parts):
            raise WindowsFileGuardError(
                "Nama komponen tidak boleh diakhiri titik atau spasi."
            )

        parts = relative.parts

        if not parts or any(part in ("", ".", "..") for part in parts):
            raise WindowsFileGuardError("Komponen jalur tidak valid.")

        if any("\\" in part or "/" in part or ":" in part for part in parts):
            raise WindowsFileGuardError("Komponen jalur tidak valid.")

        parent_handles = []
        file_handle = None

        def transfer_handle():
            nonlocal file_handle
            if file_handle is None:
                raise WindowsFileGuardError("Handle tidak tersedia.")
            transferred = file_handle
            file_handle = None
            return transferred

        try:
            current = self._root_handle

            for part in parts[:-1]:
                child = self._open_relative_component(
                    current, part, directory=True
                )
                parent_handles.append(child)
                current = child

            file_handle = self._open_relative_component(
                current,
                parts[-1],
                directory=False,
                create_if_missing=create_if_missing,
            )

            yield file_handle, transfer_handle

        finally:
            self._close_handle(file_handle)

            for handle in reversed(parent_handles):
                self._close_handle(handle)

    @contextmanager
    def open_file(self, relative_path, create_if_missing=True):
        """Buka berkas dengan pilihan untuk membuatnya jika belum ada."""
        with self._open_file_handle(
            relative_path, create_if_missing=create_if_missing
        ) as (handle, _):
            yield handle

    @contextmanager
    def open_file_stream(self, relative_path, create_if_missing=True):
        """Buka stream dengan pilihan untuk membuat berkas baru."""
        import msvcrt

        with self._open_file_handle(
            relative_path, create_if_missing=create_if_missing
        ) as (handle, transfer_handle):
            raw_handle = ctypes.cast(handle, ctypes.c_void_p).value

            try:
                fd = msvcrt.open_osfhandle(
                    raw_handle,
                    os.O_WRONLY | os.O_BINARY | os.O_APPEND,
                )
            except OSError as exc:
                raise WindowsFileGuardError(
                    "Handle Windows gagal dialihkan ke file descriptor."
                ) from exc

            # Setelah open_osfhandle berhasil, file descriptor memiliki handle.
            transfer_handle()

            stream = None

            try:
                stream = os.fdopen(fd, "ab", buffering=0)
                fd = None
                yield stream
            finally:
                if stream is not None:
                    stream.close()
                elif fd is not None:
                    os.close(fd)

    def close(self):
        if not self._closed:
            self._close_handle(self._root_handle)
            self._root_handle = None
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
