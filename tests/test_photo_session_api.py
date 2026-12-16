import json
import tempfile
import unittest

from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import server


class PhotoSessionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server.Handler
        )
        cls.thread = Thread(
            target=cls.httpd.serve_forever,
            daemon=True,
        )
        cls.thread.start()
        cls.base_url = (
            f"http://127.0.0.1:{cls.httpd.server_port}"
        )

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def post_json(self, endpoint, payload):
        request = Request(
            self.base_url + endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, json.loads(
                    response.read().decode("utf-8")
                )
        except HTTPError as exc:
            return exc.code, json.loads(
                exc.read().decode("utf-8")
            )

    def test_prepare_photo_session_returns_safe_preview_urls(self):
        token = "a" * 32
        fake_result = {
            "success": True,
            "session_token": token,
            "platform": "Instagram",
            "photo_count": 1,
            "total_size": 120,
            "expires_in": 900,
            "images": [{
                "index": 0,
                "width": 1600,
                "height": 900,
                "format": "jpg",
                "size": 120,
            }],
        }

        with (
            patch.object(server, "reserve_download_space", return_value=True),
            patch.object(server, "release_download_space") as release_space,
            patch.object(
                server.PhotoSessionService,
                "prepare",
                return_value=fake_result,
            ),
        ):
            status, payload = self.post_json(
                "/api/photo/prepare",
                {"url": "https://www.instagram.com/p/TEST123/"},
            )

        self.assertEqual(status, 200)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["photo_count"], 1)
        self.assertEqual(
            payload["images"][0]["preview_url"],
            f"/photo-preview/{token}/0",
        )
        self.assertEqual(
            server.PHOTO_SESSION_RESERVATIONS.get(token), 120
        )
        release_space.assert_called_once_with(
            server.MAX_BYTES - 120
        )

        server.PHOTO_SESSION_RESERVATIONS.pop(token, None)

    def test_preview_serves_image_from_session(self):
        with tempfile.TemporaryDirectory() as folder:
            image_path = Path(folder) / "preview.png"
            image_path.write_bytes(b"fake-png-preview")

            with patch.object(
                server.PhotoSessionService,
                "get_preview_path",
                return_value=image_path,
            ):
                with urlopen(
                    self.base_url
                    + "/photo-preview/"
                    + ("b" * 32)
                    + "/0",
                    timeout=3,
                ) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(
                        response.headers.get("Content-Type"),
                        "image/png",
                    )
                    self.assertEqual(
                        response.read(),
                        b"fake-png-preview",
                    )

    def test_invalid_preview_token_returns_404(self):
        with self.assertRaises(HTTPError) as caught:
            urlopen(
                self.base_url
                + "/photo-preview/invalid-token/0",
                timeout=3,
            )

        self.assertEqual(caught.exception.code, 404)

    def test_download_selected_returns_individual_files(self):
        token = "c" * 32
        filename = "foto_01_abcd1234.png"
        output_path = server.DOWNLOADS / filename
        output_path.write_bytes(b"photo-data")

        try:
            fake_files = [{
                "filename": filename,
                "path": str(output_path),
                "size": output_path.stat().st_size,
                "format": "png",
            }]

            with (
                patch.object(
                    server, "reserve_download_space",
                    return_value=True,
                ),
                patch.object(server, "release_download_space") as release_space,
                patch.object(
                    server.PhotoSessionService,
                    "selected_size",
                    return_value=10,
                ),
                patch.object(
                    server.PhotoSessionService,
                    "download_selected",
                    return_value={
                        "success": True,
                        "photo_count": 1,
                        "files": fake_files,
                    },
                ),
            ):
                status, payload = self.post_json(
                    "/api/photo/download-selected",
                    {
                        "session_token": token,
                        "indices": [0],
                    },
                )

            self.assertEqual(status, 200)
            self.assertEqual(payload["photo_count"], 1)
            self.assertEqual(
                payload["files"][0]["download_url"],
                f"/downloads/{filename}",
            )
            release_space.assert_called_once_with(10)
        finally:
            output_path.unlink(missing_ok=True)

    def test_release_session_releases_reserved_capacity(self):
        token = "d" * 32
        server.PHOTO_SESSION_RESERVATIONS[token] = 250

        with (
            patch.object(
                server.PhotoSessionService,
                "release",
                return_value=True,
            ),
            patch.object(server, "release_download_space") as release_space,
        ):
            status, payload = self.post_json(
                "/api/photo/release",
                {"session_token": token},
            )

        self.assertEqual(status, 200)
        self.assertTrue(payload["success"])
        self.assertNotIn(
            token, server.PHOTO_SESSION_RESERVATIONS
        )
        release_space.assert_called_once_with(250)

    def test_prepare_rejects_unsupported_platform(self):
        with patch.object(
            server, "reserve_download_space"
        ) as reserve_space:
            status, payload = self.post_json(
                "/api/photo/prepare",
                {"url": "https://example.org/photo.jpg"},
            )

        self.assertEqual(status, 400)
        self.assertIn("hanya tersedia", payload["error"])
        reserve_space.assert_not_called()


if __name__ == "__main__":
    unittest.main()
