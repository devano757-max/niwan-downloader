import os
from pathlib import Path

from gallery_dl import config as gallery_config
from gallery_dl.downloader.http import HttpDownloader
from gallery_dl.job import DownloadJob

from networking.gallery_dl_security import secure_gallery_extractor


MAX_PHOTO_FILES = 50
MAX_PHOTO_BYTES = 200 * 1024 * 1024


def photo_extractor_settings(category, subcategory):
    """Mengunci pilihan media sesuai platform untuk fitur foto NIWAN."""
    settings = {
        ("instagram", "post"): {
            "videos": False,
            "audio": False,
            "previews": False,
        },
        ("tiktok", "post"): {
            "photos": True,
            "videos": False,
            "audio": False,
            "covers": False,
            "subtitles": False,
        },
        ("facebook", "photo"): {
            "videos": False,
            "author-followups": False,
        },
        ("facebook", "set"): {
            "videos": False,
            "author-followups": False,
        },
    }
    return dict(settings.get((category, subcategory), {}))


class NiwanHttpDownloader(HttpDownloader):
    """Pengunduh HTTP/HTTPS dengan batas dan pengaman NIWAN."""

    def __init__(self, job):
        self._niwan_job = job
        super().__init__(job)

        # Pastikan seluruh data melewati penghitung NIWAN.
        self.receive = self._niwan_receive

    def _extractor_opts(self, category, subcategory):
        options = super()._extractor_opts(category, subcategory) or {}
        options = dict(options)
        options.update({
            "part": False,
            "part-directory": None,
            "proxy": {},
            "filesize-max": self._niwan_job._niwan_limits["max_bytes"],
            "progress": None,
        })
        return options

    def download(self, url, pathfmt):
        limits = self._niwan_job._niwan_limits

        limits["files"] += 1
        if limits["files"] > MAX_PHOTO_FILES:
            raise ValueError(
                "Jumlah unduhan foto melebihi batas 50 berkas."
            )

        return super().download(url, pathfmt)

    def _niwan_receive(self, fp, content, bytes_total, bytes_start):
        limits = self._niwan_job._niwan_limits
        write = fp.write

        for data in content:
            next_total = limits["bytes"] + len(data)

            if next_total > limits["max_bytes"]:
                raise ValueError(
                    "Total unduhan foto melewati batas 200 MiB."
                )

            limits["bytes"] = next_total
            write(data)


class NiwanDownloadJob(DownloadJob):
    """Pekerjaan gallery-dl dengan pengamanan dan folder NIWAN."""

    def __init__(self, extr, parent=None, base_directory=None):
        self._niwan_sessions_closed = False

        if parent is not None:
            base_directory = parent.base_directory
            self._niwan_limits = parent._niwan_limits
            self._niwan_sessions = parent._niwan_sessions
        else:
            self._niwan_limits = {
                "files": 0,
                "bytes": 0,
                "max_bytes": MAX_PHOTO_BYTES,
            }
            self._niwan_sessions = {}

        if base_directory is None:
            raise ValueError("Folder sementara NIWAN wajib ditentukan.")

        self.base_directory = Path(base_directory).resolve(strict=True)

        if not self.base_directory.is_dir():
            raise ValueError("Folder sementara NIWAN tidak valid.")

        super().__init__(extr, parent)

    def close_sessions(self):
        """Tutup seluruh sesi HTTP yang tercatat pada pekerjaan induk dan anak."""
        if self._niwan_sessions_closed:
            return

        sessions = dict(self._niwan_sessions)
        current_session = getattr(self.extractor, "session", None)

        if current_session is not None:
            sessions[id(current_session)] = current_session

        errors = []

        for session in sessions.values():
            try:
                session.close()
            except Exception as exc:
                errors.append(exc)

        self._niwan_sessions.clear()
        self._niwan_sessions_closed = True

        if errors:
            raise RuntimeError(
                f"{len(errors)} sesi jaringan gagal ditutup."
            ) from errors[0]

    def get_downloader(self, scheme):
        """Hanya izinkan pengunduhan HTTP dan HTTPS."""
        if scheme not in ("http", "https"):
            self.log.error(
                "Skema unduhan '%s:' tidak diizinkan oleh NIWAN", scheme
            )
            return None

        try:
            return self.downloaders[scheme]
        except KeyError:
            pass

        if gallery_config.get(("downloader", "http"), "enabled", True):
            instance = NiwanHttpDownloader(self)
        else:
            instance = None
            self.log.error(
                "Pengunduh '%s:' tidak aktif.", scheme
            )

        self.downloaders["http"] = instance
        self.downloaders["https"] = instance
        return instance

    def _init(self):
        extr = self.extractor

        secure_gallery_extractor(extr, self._niwan_sessions)
        extr._parentdir = str(self.base_directory) + os.sep

        original_config = extr.config
        photo_settings = photo_extractor_settings(
            getattr(extr, "category", None),
            getattr(extr, "subcategory", None),
        )

        def secure_config(key, default=None):
            # Pengaturan media khusus fitur foto NIWAN.
            if key in photo_settings:
                return photo_settings[key]

            # Semua hasil diarahkan ke folder sementara NIWAN.
            if key == "directory":
                return ()
            if key == "base-directory":
                return str(self.base_directory)
            if key == "parent-directory":
                return False

            # Matikan pemrosesan tambahan dan file metadata.
            if key in (
                "postprocess",
                "metadata",
                "write-metadata",
                "write-info-json",
                "write-pages",
            ):
                return False

            # Nonaktifkan kuki tersimpan dan pembaruan kuki.
            if key in ("cookies", "cookies-file"):
                return None
            if key == "cookies-update":
                return False

            # Nonaktifkan semua jenis proksi.
            if key in ("proxy", "proxy-env"):
                return False

            if key == "init":
                return True

            return original_config(key, default)

        extr.config = secure_config
        return super()._init()


__all__ = [
    "NiwanDownloadJob",
    "NiwanHttpDownloader",
    "MAX_PHOTO_FILES",
    "MAX_PHOTO_BYTES",
]
