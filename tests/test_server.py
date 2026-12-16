import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import Request, urlopen
from pathlib import Path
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

    def analyze(self, url, analyzer_error=None):
        request = Request(
            self.base_url + "/api/analyze",
            data=json.dumps({"url": url}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with patch.object(server, "DownloaderService") as service_class:
            if analyzer_error is not None:
                service_class.return_value.analyze.side_effect = analyzer_error
            else:
                service_class.return_value.analyze.return_value = {
                    "success": True,
                    "id": "sample123",
                    "title": "Video Contoh",
                    "extractor": "Youtube",
                    "duration": 120,
                    "thumbnail": "https://img.example.org/preview.jpg",
                    "formats": [
                        {
                            "format_id": "18",
                            "ext": "mp4",
                            "resolution": "720p",
                            "width": 1280,
                            "height": 720,
                            "filesize": 123456,
                        }
                    ],
                    "format_count": 1,
                }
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
                self.assertTrue(payload["download_supported"])

    def test_analyze_reports_social_download_as_available(self):
        status, payload = self.analyze("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(status, 200)
        self.assertIn("Pengunduhan tersedia", payload["message"])

    def test_platform_analysis_returns_safe_metadata(self):
        status, payload = self.analyze(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["title"], "Video Contoh")
        self.assertEqual(payload["duration"], 120)
        self.assertEqual(payload["format_count"], 1)
        self.assertEqual(payload["formats"][0]["format_id"], "18")
        self.assertNotIn("url", payload["formats"][0])
        self.assertTrue(payload["download_supported"])

    def test_analysis_failure_returns_safe_client_error(self):
        status = None
        request = Request(
            self.base_url + "/api/analyze",
            data=json.dumps({
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with patch.object(server, "DownloaderService") as service_class:
            service_class.return_value.analyze.side_effect = (
                server.MediaAnalysisError("Media tidak dapat dianalisis.")
            )
            try:
                urlopen(request, timeout=3)
            except Exception as error:
                status = getattr(error, "code", None)
                payload = json.loads(error.read().decode("utf-8"))

        self.assertEqual(status, 422)
        self.assertIn("tidak dapat dianalisis", payload["message"])
        self.assertFalse(payload["download_supported"])

    def test_platform_downloads_all_four_platforms(self):
        samples = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "YouTube"),
            ("https://www.facebook.com/watch/?v=1234567890", "Facebook"),
            ("https://www.instagram.com/reel/ABC123xyz/", "Instagram"),
            ("https://www.tiktok.com/@sample/video/1234567890123456789", "TikTok"),
        ]

        for url, platform in samples:
            with self.subTest(platform=platform):
                created_files = []

                def fake_download(requested_url, output_dir, max_bytes):
                    self.assertEqual(requested_url, url)
                    self.assertEqual(max_bytes, server.MAX_BYTES)

                    filename = (
                        f"test_{platform.lower()}_"
                        f"{server.secrets.token_hex(6)}.mp4"
                    )
                    output_path = Path(output_dir) / filename
                    content = b"fake-video-content"
                    output_path.write_bytes(content)
                    created_files.append(output_path)

                    return {
                        "success": True,
                        "platform": platform,
                        "title": "Video Uji",
                        "filename": filename,
                        "path": str(output_path),
                        "size": len(content),
                        "extension": ".mp4",
                    }

                request = Request(
                    self.base_url + "/api/download",
                    data=json.dumps({"url": url}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )

                try:
                    with patch.object(server, "DownloaderService") as service_class:
                        service_class.return_value.download.side_effect = fake_download

                        with urlopen(request, timeout=3) as response:
                            status = response.status
                            payload = json.loads(
                                response.read().decode("utf-8")
                            )

                    self.assertEqual(status, 200)
                    self.assertEqual(payload["platform"], platform)
                    self.assertEqual(payload["message"], "Unduhan selesai.")
                    self.assertEqual(payload["size_bytes"], len(b"fake-video-content"))
                    self.assertTrue(
                        payload["download_url"].startswith("/downloads/")
                    )
                    service_class.return_value.download.assert_called_once()
                finally:
                    for output_path in created_files:
                        output_path.unlink(missing_ok=True)

    def test_platform_download_failure_returns_422_and_releases_reservation(self):
        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        reserved_before = server.RESERVED_STORAGE_BYTES

        with patch.object(server, "DownloaderService") as service_class:
            service_class.return_value.download.side_effect = (
                server.MediaDownloadError("Media tidak dapat diunduh.")
            )

            with self.assertRaises(Exception) as caught:
                urlopen(request, timeout=3)

        error = caught.exception
        payload = json.loads(error.read().decode("utf-8"))

        self.assertEqual(getattr(error, "code", None), 422)
        self.assertIn("tidak dapat diunduh", payload["error"])
        self.assertEqual(
            server.RESERVED_STORAGE_BYTES,
            reserved_before,
        )

    def test_platform_download_is_not_started_when_storage_is_full(self):
        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with patch.object(server, "reserve_download_space", return_value=False):
            with patch.object(server, "DownloaderService") as service_class:
                with self.assertRaises(Exception) as caught:
                    urlopen(request, timeout=3)

        self.assertEqual(getattr(caught.exception, "code", None), 507)
        service_class.return_value.download.assert_not_called()

    def test_spoofed_platform_domain_is_not_recognized(self):
        status, payload = self.analyze("https://www.youtube.com.example.org/watch?v=abc")
        self.assertEqual(status, 200)
        self.assertEqual(payload["platform"], "Tautan langsung")
        self.assertEqual(payload["kind"], "direct")



    def test_photo_download_single_image_api(self):
        url = "https://www.instagram.com/p/PHOTO123/"
        created_files = []

        def fake_download(requested_url, output_dir, max_bytes):
            self.assertEqual(requested_url, url)
            self.assertEqual(max_bytes, server.MAX_BYTES)

            filename = f"test_photo_{server.secrets.token_hex(6)}.png"
            output_path = Path(output_dir) / filename
            data = b"\x89PNG\r\n\x1a\nfake-png-content"
            output_path.write_bytes(data)
            created_files.append(output_path)

            return {
                "success": True,
                "platform": "Instagram",
                "filename": filename,
                "path": str(output_path),
                "size": len(data),
                "photo_count": 1,
                "original_total_size": len(data),
                "format": "image",
            }

        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": url,
                "format": "photo",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with patch.object(server, "PhotoDownloadService") as service_class:
                service_class.return_value.download.side_effect = fake_download

                with urlopen(request, timeout=3) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                    status = response.status

            self.assertEqual(status, 200)
            self.assertEqual(payload["platform"], "Instagram")
            self.assertEqual(payload["photo_count"], 1)
            self.assertEqual(payload["content_type"], "image/png")
            self.assertTrue(payload["download_url"].startswith("/downloads/"))
            service_class.return_value.download.assert_called_once()
        finally:
            for path in created_files:
                path.unlink(missing_ok=True)

    def test_photo_download_multiple_images_zip_api(self):
        url = "https://www.instagram.com/p/CAROUSEL123/"
        created_files = []

        def fake_download(requested_url, output_dir, max_bytes):
            self.assertEqual(requested_url, url)

            filename = f"test_photos_{server.secrets.token_hex(6)}.zip"
            output_path = Path(output_dir) / filename
            data = b"PK\x03\x04fake-photo-archive"
            output_path.write_bytes(data)
            created_files.append(output_path)

            return {
                "success": True,
                "platform": "Instagram",
                "filename": filename,
                "path": str(output_path),
                "size": len(data),
                "photo_count": 3,
                "original_total_size": 300,
                "format": "zip",
            }

        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": url,
                "format": "photo",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with patch.object(server, "PhotoDownloadService") as service_class:
                service_class.return_value.download.side_effect = fake_download

                with urlopen(request, timeout=3) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                    status = response.status

            self.assertEqual(status, 200)
            self.assertEqual(payload["photo_count"], 3)
            self.assertEqual(payload["content_type"], "application/zip")
            self.assertTrue(payload["filename"].endswith(".zip"))
            service_class.return_value.download.assert_called_once()
        finally:
            for path in created_files:
                path.unlink(missing_ok=True)

    def test_photo_download_rejects_unsupported_domain(self):
        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": "https://example.org/photo.png",
                "format": "photo",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with patch.object(server, "PhotoDownloadService") as service_class:
            with self.assertRaises(Exception) as caught:
                urlopen(request, timeout=3)

        self.assertEqual(getattr(caught.exception, "code", None), 400)
        service_class.return_value.download.assert_not_called()

    def test_photo_download_failure_returns_422_and_releases_reservation(self):
        request = Request(
            self.base_url + "/api/download",
            data=json.dumps({
                "url": "https://www.instagram.com/p/FAIL123/",
                "format": "photo",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        reserved_before = server.RESERVED_STORAGE_BYTES

        with patch.object(server, "PhotoDownloadService") as service_class:
            service_class.return_value.download.side_effect = (
                server.MediaDownloadError("Foto tidak dapat diambil.")
            )

            with self.assertRaises(Exception) as caught:
                urlopen(request, timeout=3)

        error = caught.exception
        payload = json.loads(error.read().decode("utf-8"))

        self.assertEqual(getattr(error, "code", None), 422)
        self.assertIn("Foto tidak dapat diambil", payload["error"])
        self.assertEqual(server.RESERVED_STORAGE_BYTES, reserved_before)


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
        for phrase in ("tempel", "hapus", "video biasa", "hd", "mp3", "privasi", "hak cipta"):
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

