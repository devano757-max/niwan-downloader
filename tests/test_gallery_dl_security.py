import unittest

import requests

from networking.gallery_dl_security import secure_gallery_extractor
from networking.niwan_requests import NiwanRequestsAdapter


class FakeExtractor:
    def __init__(self, session=None):
        self.session = session
        self._proxies = {"http": "http://proxy-tidak-diizinkan"}

    def _init_options(self):
        self._proxies = {"http": "http://proxy-tidak-diizinkan"}

    def _init_session(self):
        self.session = requests.Session()


class GalleryDlSecurityTests(unittest.TestCase):

    def test_session_uses_niwan_adapter_for_http_and_https(self):
        session = requests.Session()
        extractor = FakeExtractor(session)

        try:
            secure_gallery_extractor(extractor)

            https_adapter = session.get_adapter("https://")
            http_adapter = session.get_adapter("http://")

            self.assertIsInstance(https_adapter, NiwanRequestsAdapter)
            self.assertIs(http_adapter, https_adapter)
            self.assertFalse(session.trust_env)
            self.assertEqual(session.proxies, {})
        finally:
            session.close()

    def test_child_extractor_reuses_shared_adapter(self):
        session = requests.Session()
        parent = FakeExtractor(session)
        child = FakeExtractor(session)

        try:
            secure_gallery_extractor(parent)
            original_adapter = session.get_adapter("https://")

            secure_gallery_extractor(child)

            self.assertIs(session.get_adapter("https://"), original_adapter)
            self.assertIs(session.get_adapter("http://"), original_adapter)
            self.assertIs(child._niwan_requests_adapter, original_adapter)
        finally:
            session.close()

    def test_repeated_installation_does_not_duplicate_adapter(self):
        session = requests.Session()
        extractor = FakeExtractor(session)

        try:
            secure_gallery_extractor(extractor)
            original_adapter = session.get_adapter("https://")

            secure_gallery_extractor(extractor)

            self.assertIs(session.get_adapter("https://"), original_adapter)
            self.assertIs(session.get_adapter("http://"), original_adapter)
        finally:
            session.close()

    def test_session_created_later_is_also_secured(self):
        extractor = FakeExtractor()

        secure_gallery_extractor(extractor)

        try:
            extractor._init_options()
            extractor._init_session()

            https_adapter = extractor.session.get_adapter("https://")

            self.assertIsInstance(https_adapter, NiwanRequestsAdapter)
            self.assertIs(
                extractor.session.get_adapter("http://"), https_adapter
            )
            self.assertFalse(extractor.session.trust_env)
            self.assertEqual(extractor.session.proxies, {})
            self.assertEqual(extractor._proxies, {})
        finally:
            if extractor.session is not None:
                extractor.session.close()


if __name__ == "__main__":
    unittest.main()
