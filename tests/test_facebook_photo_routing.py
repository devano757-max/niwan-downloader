import unittest

from networking.facebook_photo_url import route_facebook_photo_to_album
from gallery_dl import extractor


class FacebookPhotoRoutingTests(unittest.TestCase):

    def test_single_photo_remains_single_photo(self):
        url = "https://www.facebook.com/photo/?fbid=111"
        result = route_facebook_photo_to_album(url)
        self.assertEqual(result, url)
        self.assertEqual(
            extractor.find(result).__class__.__name__,
            "FacebookPhotoExtractor",
        )

    def test_photo_with_set_is_routed_to_album(self):
        url = "https://www.facebook.com/photo/?fbid=111&set=222"
        result = route_facebook_photo_to_album(url)
        self.assertTrue(result.endswith("fbid=111&set=222&setextract"))
        self.assertEqual(
            extractor.find(result).__class__.__name__,
            "FacebookSetExtractor",
        )

    def test_other_query_parameters_are_preserved(self):
        url = "https://www.facebook.com/photo/?source=share&fbid=111&set=222"
        result = route_facebook_photo_to_album(url)
        self.assertIn("source=share", result)
        self.assertEqual(
            extractor.find(result).__class__.__name__,
            "FacebookSetExtractor",
        )

    def test_existing_setextract_is_not_duplicated(self):
        url = "https://www.facebook.com/photo/?fbid=111&set=222&setextract"
        self.assertEqual(route_facebook_photo_to_album(url), url)

    def test_duplicate_ids_are_not_rewritten(self):
        url = "https://www.facebook.com/photo/?fbid=111&fbid=333&set=222"
        self.assertEqual(route_facebook_photo_to_album(url), url)

    def test_non_photo_url_is_not_rewritten(self):
        url = "https://www.facebook.com/media/set/?set=222"
        self.assertEqual(route_facebook_photo_to_album(url), url)


if __name__ == "__main__":
    unittest.main()
