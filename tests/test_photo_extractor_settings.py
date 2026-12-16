import unittest

from networking.gallery_dl_job import photo_extractor_settings


class PhotoExtractorSettingsTests(unittest.TestCase):

    def test_instagram_only_extracts_photos(self):
        settings = photo_extractor_settings("instagram", "post")
        self.assertEqual(settings, {
            "videos": False,
            "audio": False,
            "previews": False,
        })

    def test_tiktok_only_extracts_photos(self):
        settings = photo_extractor_settings("tiktok", "post")
        self.assertEqual(settings, {
            "photos": True,
            "videos": False,
            "audio": False,
            "covers": False,
            "subtitles": False,
        })

    def test_facebook_photo_disables_video_and_followups(self):
        settings = photo_extractor_settings("facebook", "photo")
        self.assertEqual(settings, {
            "videos": False,
            "author-followups": False,
        })

    def test_facebook_album_disables_video_and_followups(self):
        settings = photo_extractor_settings("facebook", "set")
        self.assertEqual(settings, {
            "videos": False,
            "author-followups": False,
        })

    def test_unknown_extractor_has_no_override(self):
        self.assertEqual(
            photo_extractor_settings("unknown", "post"), {}
        )

    def test_returned_settings_are_independent(self):
        first = photo_extractor_settings("tiktok", "post")
        first["photos"] = False

        second = photo_extractor_settings("tiktok", "post")
        self.assertTrue(second["photos"])


if __name__ == "__main__":
    unittest.main()
