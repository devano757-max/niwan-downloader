import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import Request, urlopen
import json
import server


class PlatformTests(unittest.TestCase):
    def test_recognizes_supported_platforms(self):
        cases = {
            "www.tiktok.com": "TikTok",
            "vm.tiktok.com": "TikTok",
            "vt.tiktok.com": "TikTok",
            "www.instagram.com": "Instagram",
            "m.instagram.com": "Instagram",
            "www.facebook.com": "Facebook",
            "m.facebook.com": "Facebook",
            "web.facebook.com": "Facebook",
            "fb.watch": "Facebook",
            "www.youtube.com": "YouTube",
            "music.youtube.com": "YouTube",
            "youtu.be": "YouTube",
        }
        for host, expected in cases.items():
            with self.subTest(host=host):
                self.assertEqual(server.platform_for(host), expected)

    def test_rejects_unrelated_domain_suffix_spoof(self):
        self.assertIsNone(server.platform_for("tiktok.com.example.org"))
        self.assertIsNone(server.platform_for("notyoutube.com"))

    def test_unknown_domain(self):
        self.assertIsNone(server.platform_for("example.org"))


class UrlValidationTests(unittest.TestCase):
    def test_rejects_non_http_scheme(self):
        with self.assertRaises(ValueError):
            server.validate_public_url("file:///etc/passwd")

    def test_syntax_validation_does_not_require_dns(self):
        parsed = server.validate_http_url("https://www.tiktok.com/@demo/video/123")
        self.assertEqual(parsed.hostname, "www.tiktok.com")

    def test_rejects_missing_host(self):
        with self.assertRaises(ValueError):
            server.validate_public_url("https:///path")

    def test_rejects_credentials(self):
        with self.assertRaises(ValueError):
            server.validate_public_url("https://user:pass@example.com/file.mp4")

    def test_rejects_nonstandard_port(self):
        with self.assertRaises(ValueError):
            server.validate_public_url("https://example.com:8443/file.mp4")

    def test_rejects_localhost_without_dns(self):
        with self.assertRaises(ValueError):
            server.validate_public_url("http://localhost/file.mp4")

    @patch("server.socket.getaddrinfo")
    def test_rejects_private_ip(self, mocked_dns):
        mocked_dns.return_value = [
            (2, 1, 6, "", ("192.168.1.10", 0))
        ]
        with self.assertRaises(ValueError):
            server.validate_public_url("https://example.test/file.mp4")

    @patch("server.socket.getaddrinfo")
    def test_accepts_public_ip_resolution(self, mocked_dns):
        mocked_dns.return_value = [
            (2, 1, 6, "", ("93.184.216.34", 0))
        ]
        parsed = server.validate_public_url("https://example.test/file.mp4")
        self.assertEqual(parsed.hostname, "example.test")



    @patch("server.socket.getaddrinfo")
    def test_rejects_mixed_public_and_private_dns_answers(self, mocked_dns):
        mocked_dns.return_value = [
            (2, 1, 6, "", ("93.184.216.34", 0)),
            (2, 1, 6, "", ("127.0.0.1", 0)),
        ]
        with self.assertRaises(ValueError):
            server.resolve_public_addresses("https://example.test/media.mp4")

    def test_rate_limiter_blocks_after_configured_limit(self):
        client = "test-client-rate-limit"
        for _ in range(server.MAX_REQUESTS_PER_MINUTE):
            self.assertFalse(server.client_is_rate_limited(client))
        self.assertTrue(server.client_is_rate_limited(client))
        server.RATE_BUCKETS.pop(client, None)

    def test_cleanup_removes_expired_downloads_only(self):
        server.DOWNLOADS.mkdir(exist_ok=True)
        fresh = server.DOWNLOADS / "fresh_test_file.mp4"
        old = server.DOWNLOADS / "old_test_file.mp4"
        fresh.write_bytes(b"fresh")
        old.write_bytes(b"old")
        import os, time
        old_time = time.time() - server.DOWNLOAD_TTL_SECONDS - 10
        os.utime(old, (old_time, old_time))
        try:
            server.cleanup_downloads()
            self.assertTrue(fresh.exists())
            self.assertFalse(old.exists())
        finally:
            fresh.unlink(missing_ok=True)
            old.unlink(missing_ok=True)


class FilenameTests(unittest.TestCase):
    def test_sanitizes_filename(self):
        stem, extension = server.safe_filename(
            "https://example.org/a video!!.mp4", "video/mp4"
        )
        self.assertEqual(stem, "a_video")
        self.assertTrue(extension.startswith("."))


class AnalyzeApiPlatformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def analyze(self, url):
        request = Request(
            self.base_url + "/api/analyze",
            data=json.dumps({"url": url}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_sample_links_for_all_four_platforms(self):
        samples = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "YouTube"),
            ("https://youtu.be/dQw4w9WgXcQ", "YouTube"),
            ("https://www.facebook.com/watch/?v=1234567890", "Facebook"),
            ("https://fb.watch/AbCdEf1234/", "Facebook"),
            ("https://www.instagram.com/reel/ABC123xyz/", "Instagram"),
            ("https://www.instagram.com/p/ABC123xyz/", "Instagram"),
            ("https://www.tiktok.com/@sample/video/1234567890123456789", "TikTok"),
            ("https://vm.tiktok.com/ZMsample/", "TikTok"),
        ]
        for url, expected in samples:
            with self.subTest(url=url):
                status, payload = self.analyze(url)
                self.assertEqual(status, 200)
                self.assertEqual(payload["platform"], expected)
                self.assertEqual(payload["kind"], "platform")
                self.assertFalse(payload["download_supported"])

    def test_analyze_does_not_claim_social_download_is_available(self):
        status, payload = self.analyze("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(status, 200)
        self.assertIn("belum tersedia", payload["message"])

    def test_platform_download_is_refused_without_fetching_platform_page(self):
        samples = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "YouTube"),
            ("https://www.facebook.com/watch/?v=1234567890", "Facebook"),
            ("https://www.instagram.com/reel/ABC123xyz/", "Instagram"),
            ("https://www.tiktok.com/@sample/video/1234567890123456789", "TikTok"),
        ]
        for url, platform in samples:
            with self.subTest(url=url):
                request = Request(
                    self.base_url + "/api/download",
                    data=json.dumps({"url": url}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(Exception) as caught:
                    urlopen(request, timeout=3)
                error = caught.exception
                self.assertEqual(getattr(error, "code", None), 400)
                payload = json.loads(error.read().decode("utf-8"))
                self.assertIn(platform, payload["error"])
                self.assertIn("tidak didukung", payload["error"])

    def test_spoofed_platform_domain_is_not_recognized(self):
        status, payload = self.analyze("https://www.youtube.com.example.org/watch?v=abc")
        self.assertEqual(status, 200)
        self.assertEqual(payload["platform"], "Tautan langsung")
        self.assertEqual(payload["kind"], "direct")



class PublicPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def test_information_pages_are_served(self):
        for path in (
            "/", "/panduan.html", "/tentang.html", "/privasi.html",
            "/ketentuan.html", "/hak-cipta.html", "/kontak.html", "/robots.txt"
        ):
            with self.subTest(path=path):
                with urlopen(self.base_url + path, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn("X-Content-Type-Options", response.headers)

    def test_main_page_contains_indonesian_navigation(self):
        with urlopen(self.base_url + "/", timeout=3) as response:
            html = response.read().decode("utf-8")
        html = html.casefold()
        for phrase in ("tempel", "hapus", "analisis url", "privasi", "hak cipta"):
            self.assertIn(phrase, html)

    def test_download_route_rejects_path_traversal(self):
        with self.assertRaises(Exception) as caught:
            urlopen(self.base_url + "/downloads/%2e%2e%2fserver.py", timeout=3)
        self.assertEqual(getattr(caught.exception, "code", None), 404)

    def test_download_route_serves_generated_file(self):
        server.DOWNLOADS.mkdir(exist_ok=True)
        sample = server.DOWNLOADS / "test_asset_1234abcd.mp4"
        sample.write_bytes(b"sample-media")
        try:
            with urlopen(self.base_url + "/downloads/test_asset_1234abcd.mp4", timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), b"sample-media")
                self.assertIn("attachment", response.headers.get("Content-Disposition", ""))
        finally:
            sample.unlink(missing_ok=True)

    def test_health_reports_version_07(self):
        with urlopen(self.base_url + "/api/health", timeout=3) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["version"], "0.7")
        self.assertEqual(payload["status"], "online")


if __name__ == "__main__":
    unittest.main()
