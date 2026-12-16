"""Integrasi yt-dlp dengan pengelola jaringan aman NIWAN."""

from yt_dlp import YoutubeDL

from networking.niwan_urllib import NiwanUrllibRH


class NiwanYoutubeDL(YoutubeDL):
    """YoutubeDL yang hanya menggunakan jaringan aman NIWAN."""

    def __init__(self, params=None, auto_init=True):
        safe_params = dict(params or {})

        if safe_params.get("proxy"):
            raise ValueError(
                "Penggunaan proxy tidak diizinkan oleh NIWAN."
            )

        if safe_params.get("nocheckcertificate"):
            raise ValueError(
                "Verifikasi sertifikat HTTPS wajib diaktifkan."
            )

        if safe_params.get("enable_file_urls"):
            raise ValueError(
                "Akses URL berkas lokal tidak diizinkan."
            )

        compat_opts = set(safe_params.get("compat_opts", ()))

        if "prefer-legacy-http-handler" in compat_opts:
            raise ValueError(
                "Penggunaan pengelola HTTP alternatif tidak diizinkan."
            )

        safe_params["nocheckcertificate"] = False
        safe_params["enable_file_urls"] = False
        safe_params["compat_opts"] = compat_opts

        super().__init__(safe_params, auto_init=auto_init)

    def build_request_director(self, handlers, preferences=None):
        """Memasang hanya pengelola jaringan NIWAN."""
        return super().build_request_director(
            [NiwanUrllibRH],
            preferences,
        )
