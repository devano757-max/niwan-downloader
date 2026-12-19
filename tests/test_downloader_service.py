import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from services.downloader_service import (
    DownloaderService,
    MediaAnalysisError,
    MediaDownloadError,
    MAX_DOWNLOAD_BYTES,
    identify_platform,
    resolve_shortlink,
)


class FakeYoutubeDL:
    def __init__(self, options=None, info=None, error=None):
        self.options = options
        self.info = info
        self.error = error
        self.extract_calls = []
        self.closed = False

    def extract_info(self, url, download=False):
        self.extract_calls.append((url, download))
        if self.error:
            raise self.error
        return self.info

    def close(self):
        self.closed = True


class DownloaderServiceTests(unittest.TestCase):

    def test_recognizes_four_platforms(self):
        cases = {
            "https://www.instagram.com/reel/example/": "Instagram",
            "https://instagr.am/p/example/": "Instagram",
            "https://vt.tiktok.com/example/": "TikTok",
            "https://vm.tiktok.com/example/": "TikTok",
            "https://www.facebook.com/watch/example": "Facebook",
            "https://fb.watch/example/": "Facebook",
            "https://youtu.be/example": "YouTube",
        }

        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(identify_platform(url), expected)

    def test_rejects_spoofed_domains(self):
        urls = [
            "https://instagram.com.example.org/video",
            "https://evilinstagram.com/video",
            "https://youtube.com.evil.org/watch",
            "https://notfacebook.com/video",
        ]

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(MediaAnalysisError):
                    identify_platform(url)

    def test_rejects_unsupported_and_unsafe_urls(self):
        urls = [
            "https://example.org/video.mp4",
            "http://127.0.0.1/video",
            "http://localhost/video",
            "https://user:pass@youtube.com/watch?v=1",
            "file:///etc/passwd",
            "data:text/plain,hello",
        ]

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(MediaAnalysisError):
                    identify_platform(url)

    def test_rejects_empty_and_overlong_urls(self):
        for url in ("", None, "x" * 4097):
            with self.subTest(url=url):
                with self.assertRaises(MediaAnalysisError):
                    identify_platform(url)

    def test_analyzes_media_without_downloading(self):
        fake = FakeYoutubeDL(
            info={
                "id": "abc123",
                "title": "Contoh Video",
                "extractor_key": "Youtube",
                "duration": 120,
                "formats": [
                    {
                        "format_id": "18",
                        "ext": "mp4",
                        "height": 720,
                        "width": 1280,
                        "filesize": 123456,
                        "url": "https://signed.example/private-token",
                    }
                ],
                "thumbnail": "http://127.0.0.1/internal-image",
            }
        )

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))
        result = service.analyze("https://youtu.be/abc123")

        self.assertTrue(result["success"])
        self.assertEqual(result["platform"], "YouTube")
        self.assertEqual(result["title"], "Contoh Video")
        self.assertEqual(result["format_count"], 1)
        self.assertNotIn("url", result["formats"][0])
        self.assertIsNone(result["thumbnail"])
        self.assertFalse(fake.extract_calls[0][1])
        self.assertTrue(fake.closed)

    def test_uses_restricted_analysis_options(self):
        fake = FakeYoutubeDL(info={"id": "1", "formats": []})

        service = DownloaderService(
            ydl_factory=lambda options: (setattr(fake, "options", options) or fake),
            socket_timeout=999,
        )
        service.analyze("https://youtu.be/abc123")

        self.assertTrue(fake.options["quiet"])
        self.assertTrue(fake.options["noplaylist"])
        self.assertTrue(fake.options["skip_download"])
        self.assertFalse(fake.options["nocheckcertificate"])
        self.assertFalse(fake.options["enable_file_urls"])
        self.assertEqual(fake.options["socket_timeout"], 30)

    def test_limits_returned_formats(self):
        fake = FakeYoutubeDL(
            info={
                "id": "1",
                "formats": [
                    {"format_id": str(number), "ext": "mp4"}
                    for number in range(50)
                ],
            }
        )

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))
        result = service.analyze("https://youtu.be/abc123")

        self.assertEqual(result["format_count"], 30)

    def test_rejects_playlist_results(self):
        fake = FakeYoutubeDL(info={"_type": "playlist", "entries": []})

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))

        with self.assertRaises(MediaAnalysisError):
            service.analyze("https://youtu.be/abc123")

        self.assertTrue(fake.closed)

    def test_handles_extraction_failure(self):
        fake = FakeYoutubeDL(error=RuntimeError("internal detail"))

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))

        with self.assertRaises(MediaAnalysisError) as context:
            service.analyze("https://youtu.be/abc123")

        self.assertNotIn("internal detail", str(context.exception))
        self.assertTrue(fake.closed)

    def test_handles_invalid_extractor_result(self):
        fake = FakeYoutubeDL(info=None)

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))

        with self.assertRaises(MediaAnalysisError):
            service.analyze("https://youtu.be/abc123")

        self.assertTrue(fake.closed)

    def test_analyze_detects_vertical_video_resolutions(self):
        fake = FakeYoutubeDL(
            info={
                "id": "reel1",
                "title": "Vertical Reel",
                "extractor_key": "Instagram",
                "formats": [
                    {"format_id": "v1", "ext": "mp4", "width": 720, "height": 1280, "vcodec": "h264"},
                    {"format_id": "v2", "ext": "mp4", "width": 1080, "height": 1920, "vcodec": "vp9"},
                    {"format_id": "a1", "ext": "m4a", "vcodec": "none", "acodec": "aac"},
                ],
            }
        )

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))
        result = service.analyze("https://www.instagram.com/reel/reel1/")

        self.assertEqual(result["available_qualities"], [1080, 720])

    def test_analyze_falls_back_when_width_or_height_missing(self):
        fake = FakeYoutubeDL(
            info={
                "id": "vid2",
                "title": "Partial Dimension",
                "formats": [
                    {"format_id": "v1", "ext": "mp4", "width": None, "height": 720, "vcodec": "h264"},
                    {"format_id": "v2", "ext": "mp4", "width": 480, "height": None, "vcodec": "h264"},
                ],
            }
        )

        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))
        result = service.analyze("https://vt.tiktok.com/vid2/")

        self.assertEqual(result["available_qualities"], [720, 480])

    def test_resolve_shortlink_expands_supported_redirect_only(self):
        with patch(
            "services.downloader_service._safe_request_location",
            return_value=(302, "https://www.tiktok.com/@creator/video/1234567890"),
        ):
            resolved = resolve_shortlink("https://vt.tiktok.com/ZSsuhhcxE/")
        self.assertEqual(resolved, "https://www.tiktok.com/@creator/video/1234567890")

        with patch(
            "services.downloader_service._safe_request_location",
            return_value=(302, "http://127.0.0.1/internal"),
        ):
            blocked = resolve_shortlink("https://vt.tiktok.com/ZSsuhhcxE/")
        self.assertEqual(blocked, "https://vt.tiktok.com/ZSsuhhcxE/")

    def test_analyze_returns_specific_message_for_age_restricted_tiktok(self):
        fake = FakeYoutubeDL(
            error=RuntimeError(
                "ERROR: [TikTok] 7720714877626600725: This post may not be comfortable "
                "for some audiences. Log in for access."
            )
        )
        service = DownloaderService(ydl_factory=lambda options: (setattr(fake, "options", options) or fake))
        with self.assertRaises(MediaAnalysisError) as ctx:
            service.analyze("https://www.tiktok.com/@user/video/7720714877626600725")
        self.assertIn("dibatasi usia", str(ctx.exception).lower())
        self.assertNotIn("7720714877626600725", str(ctx.exception))


class FakeDownloadYoutubeDL(FakeYoutubeDL):
    def __init__(self, options=None, info=None, error=None,
                 payload=b"contoh-video", oversized=False):
        super().__init__(options=options, info=info, error=error)
        self.payload = payload
        self.oversized = oversized

    def extract_info(self, url, download=False):
        result = super().extract_info(url, download=download)

        if download:
            if self.oversized:
                for hook in self.options.get("progress_hooks", []):
                    hook({
                        "status": "downloading",
                        "downloaded_bytes": MAX_DOWNLOAD_BYTES + 1,
                    })

            template = self.options["outtmpl"]
            output = template.replace("%(id)s", "sample123")
            output = output.replace("%(ext)s", "mp4")
            Path(output).write_bytes(self.payload)

            for hook in self.options.get("progress_hooks", []):
                hook({
                    "status": "finished",
                    "downloaded_bytes": len(self.payload),
                    "total_bytes": len(self.payload),
                })

        return result


class DownloaderServiceDownloadTests(unittest.TestCase):

    def make_service(self, directory, fake):
        return DownloaderService(
            ydl_factory=lambda options: (
                setattr(fake, "options", options) or fake
            )
        )

    def test_downloads_one_progressive_video(self):
        fake = FakeDownloadYoutubeDL(
            info={"id": "sample123", "title": "Video Contoh"}
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)
            result = service.download(
                "https://youtu.be/sample123", directory
            )

            saved = Path(result["path"])
            self.assertTrue(result["success"])
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.read_bytes(), b"contoh-video")
            self.assertEqual(result["platform"], "YouTube")
            self.assertEqual(result["size"], len(b"contoh-video"))
            self.assertEqual(result["extension"], ".mp4")
            self.assertTrue(fake.options["noplaylist"])
            self.assertEqual(
                fake.options["format"],
                "bestvideo*+bestaudio/best",
            )
            self.assertTrue(fake.closed)

    def test_rejects_download_over_size_limit(self):
        fake = FakeDownloadYoutubeDL(
            info={"id": "sample123"},
            oversized=True,
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)

            with self.assertRaises(MediaDownloadError):
                service.download(
                    "https://youtu.be/sample123", directory
                )

            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertTrue(fake.closed)

    def test_rejects_playlist_download(self):
        fake = FakeDownloadYoutubeDL(
            info={"_type": "playlist", "entries": []}
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)

            with self.assertRaises(MediaDownloadError):
                service.download(
                    "https://youtu.be/sample123", directory
                )

            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_cleans_temporary_file_after_download_failure(self):
        fake = FakeDownloadYoutubeDL(
            error=RuntimeError("internal detail")
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)

            with self.assertRaises(MediaDownloadError) as context:
                service.download(
                    "https://youtu.be/sample123", directory
                )

            self.assertNotIn("internal detail", str(context.exception))
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertTrue(fake.closed)

    def test_converts_av1_opus_to_mp4_aac(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"original-webm")

            probe_results = [
                ({"video": "av1", "audio": "opus"}, "matroska,webm"),
                ({"video": "av1", "audio": "aac"}, "mov,mp4,m4a"),
            ]

            def fake_ffmpeg(args, **kwargs):
                Path(args[-1]).write_bytes(b"converted-mp4")
                return Mock(returncode=0)

            with (
                patch(
                    "services.downloader_service.shutil.which",
                    side_effect=lambda name: "C:/tools/" + name + ".exe",
                ),
                patch.object(
                    service, "_probe_media", side_effect=probe_results
                ),
                patch(
                    "services.downloader_service.subprocess.run",
                    side_effect=fake_ffmpeg,
                ) as run,
            ):
                result = service._convert_av1_opus_to_mp4(source, 100)

            self.assertIsNotNone(result)
            self.assertEqual(result.suffix, ".mp4")
            self.assertEqual(result.read_bytes(), b"converted-mp4")
            self.assertTrue(source.is_file())
            self.assertEqual(run.call_count, 1)
            self.assertIn("-c:v", run.call_args.args[0])
            self.assertIn("copy", run.call_args.args[0])
            self.assertIn("aac", run.call_args.args[0])

    def test_keeps_original_when_ffmpeg_fails(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"original-webm")

            with (
                patch(
                    "services.downloader_service.shutil.which",
                    side_effect=lambda name: "C:/tools/" + name + ".exe",
                ),
                patch.object(
                    service,
                    "_probe_media",
                    return_value=(
                        {"video": "av1", "audio": "opus"},
                        "matroska,webm",
                    ),
                ),
                patch(
                    "services.downloader_service.subprocess.run",
                    return_value=Mock(returncode=1),
                ),
            ):
                result = service._convert_av1_opus_to_mp4(source, 100)

            self.assertIsNone(result)
            self.assertTrue(source.is_file())
            self.assertEqual(source.read_bytes(), b"original-webm")
            self.assertFalse((Path(directory) / "source_niwan.mp4").exists())

    def test_rejects_converted_mp4_over_size_limit(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"original-webm")

            def oversized_ffmpeg(args, **kwargs):
                Path(args[-1]).write_bytes(b"x" * 11)
                return Mock(returncode=0)

            with (
                patch(
                    "services.downloader_service.shutil.which",
                    side_effect=lambda name: "C:/tools/" + name + ".exe",
                ),
                patch.object(
                    service,
                    "_probe_media",
                    return_value=(
                        {"video": "av1", "audio": "opus"},
                        "matroska,webm",
                    ),
                ),
                patch(
                    "services.downloader_service.subprocess.run",
                    side_effect=oversized_ffmpeg,
                ),
            ):
                result = service._convert_av1_opus_to_mp4(source, 10)

            self.assertIsNone(result)
            self.assertTrue(source.is_file())
            self.assertFalse((Path(directory) / "source_niwan.mp4").exists())

    def test_rejects_invalid_download_limit(self):
        fake = FakeDownloadYoutubeDL(
            info={"id": "sample123"}
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)

            for limit in (0, -1, MAX_DOWNLOAD_BYTES + 1, True):
                with self.subTest(limit=limit):
                    with self.assertRaises(MediaDownloadError):
                        service.download(
                            "https://youtu.be/sample123",
                            directory,
                            max_bytes=limit,
                        )

    def test_rejects_unsupported_output_extension(self):
        fake = FakeDownloadYoutubeDL(
            info={"id": "sample123"}
        )

        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)

            original = fake.extract_info

            def create_wrong_extension(url, download=False):
                result = original(url, download=False)
                if download:
                    output = fake.options["outtmpl"]
                    output = output.replace("%(id)s", "sample123")
                    output = output.replace("%(ext)s", "exe")
                    Path(output).write_bytes(b"not-a-video")
                return result

            fake.extract_info = create_wrong_extension

            with self.assertRaises(MediaDownloadError):
                service.download(
                    "https://youtu.be/sample123", directory
                )

            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_downloads_vertical_hd_video_720p_and_1080p(self):
        for req_q, dims in (("720", (720, 1280)), ("1080", (1080, 1920))):
            with self.subTest(quality=req_q):
                w, h = dims
                fake = FakeDownloadYoutubeDL(
                    info={
                        "id": "vert123",
                        "title": "Vertical HD",
                        "requested_formats": [
                            {"width": w, "height": h, "vcodec": "h264"},
                            {"vcodec": "none", "acodec": "aac"},
                        ],
                    }
                )
                with tempfile.TemporaryDirectory() as directory:
                    service = self.make_service(directory, fake)
                    result = service.download(
                        "https://vt.tiktok.com/vert123/",
                        directory,
                        output_format="video",
                        quality=req_q,
                    )
                    self.assertTrue(result["success"])
                    self.assertEqual(result["height"], int(req_q))
                    self.assertIn(f"width<={req_q}", fake.options["format"])
                    self.assertIn(f"height<={req_q}", fake.options["format"])
                    self.assertEqual(fake.options["merge_output_format"], "mp4")
                    self.assertIn("proto:https", fake.options["format_sort"])

    def test_ignores_early_hls_fragment_estimate_spike(self):
        class EarlySpikeYoutubeDL(FakeDownloadYoutubeDL):
            def extract_info(self, url, download=False):
                if download:
                    for hook in self.options.get("progress_hooks", []):
                        hook({
                            "status": "downloading",
                            "downloaded_bytes": 2 * 1024 * 1024,
                            "total_bytes_estimate": MAX_DOWNLOAD_BYTES + 10 * 1024 * 1024,
                            "fragment_index": 3,
                        })
                return super().extract_info(url, download=download)

        fake = EarlySpikeYoutubeDL(info={"id": "yt123", "title": "HLS Test"})
        with tempfile.TemporaryDirectory() as directory:
            service = self.make_service(directory, fake)
            result = service.download("https://youtu.be/yt123", directory)
            self.assertTrue(result["success"])


class Mp3ConversionTests(unittest.TestCase):
    def test_converts_audio_to_verified_mp3(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"audio-source")

            probe_results = [
                ({"audio": "opus"}, "matroska,webm"),
                ({"audio": "mp3"}, "mp3"),
            ]

            def fake_ffmpeg(args, **kwargs):
                Path(args[-1]).write_bytes(b"valid-mp3-content")
                return Mock(returncode=0)

            with (
                patch(
                    "services.downloader_service.shutil.which",
                    return_value="C:/tools/ffmpeg.exe",
                ),
                patch.object(
                    service, "_probe_media", side_effect=probe_results
                ),
                patch(
                    "services.downloader_service.subprocess.run",
                    side_effect=fake_ffmpeg,
                ) as run,
            ):
                result = service._convert_to_mp3(source, 100)

            self.assertEqual(result.suffix, ".mp3")
            self.assertEqual(result.read_bytes(), b"valid-mp3-content")
            self.assertIn("-map", run.call_args.args[0])
            self.assertIn("0:a:0", run.call_args.args[0])
            self.assertIn("libmp3lame", run.call_args.args[0])
            self.assertIn("192k", run.call_args.args[0])
            self.assertTrue(source.is_file())

    def test_mp3_conversion_requires_ffmpeg_and_ffprobe(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"audio-source")

            with patch(
                "services.downloader_service.shutil.which",
                return_value=None,
            ):
                with self.assertRaises(MediaDownloadError) as context:
                    service._convert_to_mp3(source, 100)

            self.assertIn("FFmpeg dan FFprobe", str(context.exception))

    def test_rejects_mp3_output_over_size_limit(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"audio-source")

            def oversized_ffmpeg(args, **kwargs):
                Path(args[-1]).write_bytes(b"x" * 11)
                return Mock(returncode=0)

            with (
                patch(
                    "services.downloader_service.shutil.which",
                    return_value="C:/tools/ffmpeg.exe",
                ),
                patch.object(
                    service,
                    "_probe_media",
                    return_value=({"audio": "opus"}, "matroska,webm"),
                ),
                patch(
                    "services.downloader_service.subprocess.run",
                    side_effect=oversized_ffmpeg,
                ),
            ):
                with self.assertRaises(MediaDownloadError):
                    service._convert_to_mp3(source, 10)

            self.assertTrue(source.is_file())
            self.assertFalse(
                (Path(directory) / "source_niwan.mp3").exists()
            )

    def test_download_mp3_selects_audio_only_and_returns_mp3(self):
        class FakeAudioYoutubeDL:
            def __init__(self, options):
                self.options = options
                self.closed = False

            def extract_info(self, url, download=False):
                output = self.options["outtmpl"]
                output = output.replace("%(id)s", "audio123")
                output = output.replace("%(ext)s", "webm")
                Path(output).write_bytes(b"audio-source")
                return {"id": "audio123", "title": "Audio Uji"}

            def close(self):
                self.closed = True

        fake = FakeAudioYoutubeDL({})

        def convert_to_mp3(source, max_bytes):
            output = source.with_name(source.stem + "_niwan.mp3")
            output.write_bytes(b"converted-mp3")
            return output

        service = DownloaderService(
            ydl_factory=lambda options: (
                setattr(fake, "options", options) or fake
            )
        )

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                service,
                "_convert_to_mp3",
                side_effect=convert_to_mp3,
            ):
                result = service.download(
                    "https://youtu.be/sample123",
                    directory,
                    output_format="mp3",
                )

            saved = Path(result["path"])
            self.assertTrue(result["success"])
            self.assertEqual(saved.suffix, ".mp3")
            self.assertEqual(saved.read_bytes(), b"converted-mp3")
            self.assertEqual(result["extension"], ".mp3")
            self.assertEqual(fake.options["format"], "bestaudio/best")
            self.assertTrue(fake.options["noplaylist"])
            self.assertTrue(fake.closed)

    def test_rejects_unknown_output_format(self):
        service = DownloaderService()

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(MediaDownloadError):
                service.download(
                    "https://youtu.be/sample123",
                    directory,
                    output_format="wav",
                )


if __name__ == "__main__":
    unittest.main()

