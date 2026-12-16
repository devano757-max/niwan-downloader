import unittest

from networking.niwan_urllib import NiwanUrllibRH
from networking.niwan_ytdlp import NiwanYoutubeDL


class TestNiwanYoutubeDL(unittest.TestCase):

    def setUp(self):
        self.ydl = NiwanYoutubeDL({
            "quiet": True,
            "no_warnings": True,
        })

    def tearDown(self):
        self.ydl.close()

    def test_uses_only_niwan_network_handler(self):
        director = self.ydl._request_director

        self.assertEqual(len(director.handlers), 1)
        self.assertIsInstance(
            director.handlers.get(NiwanUrllibRH.RH_KEY),
            NiwanUrllibRH,
        )

    def test_https_certificate_verification_is_enabled(self):
        handler = self.ydl._request_director.handlers[
            NiwanUrllibRH.RH_KEY
        ]

        self.assertTrue(handler.verify)

    def test_file_urls_are_disabled(self):
        self.assertFalse(self.ydl.params["enable_file_urls"])

    def test_rejects_proxy_configuration(self):
        with self.assertRaisesRegex(ValueError, "proxy"):
            NiwanYoutubeDL({
                "quiet": True,
                "proxy": "http://127.0.0.1:8080",
            })

    def test_rejects_disabled_certificate_verification(self):
        with self.assertRaisesRegex(ValueError, "sertifikat"):
            NiwanYoutubeDL({
                "quiet": True,
                "nocheckcertificate": True,
            })

    def test_rejects_file_url_access(self):
        with self.assertRaisesRegex(ValueError, "berkas lokal"):
            NiwanYoutubeDL({
                "quiet": True,
                "enable_file_urls": True,
            })

    def test_rejects_legacy_http_handler(self):
        with self.assertRaisesRegex(ValueError, "alternatif"):
            NiwanYoutubeDL({
                "quiet": True,
                "compat_opts": ["prefer-legacy-http-handler"],
            })


if __name__ == "__main__":
    unittest.main()
