import unittest
from unittest.mock import Mock

from networking.gallery_dl_job import NiwanDownloadJob
from networking.gallery_dl_security import secure_gallery_extractor


class FakeExtractor:
    def __init__(self, session=None):
        self.session = session
        self._proxies = {}

    def _init_options(self):
        self._proxies = {}

    def _init_session(self):
        self.session = Mock()
        self.session.mount = Mock()
        self.session.proxies = {}
        self.session.get_adapter.return_value = Mock()


class GalleryDlSessionRegistryTests(unittest.TestCase):

    def test_existing_session_is_registered(self):
        session = Mock()
        session.proxies = {}
        session.get_adapter.return_value = Mock()
        registry = {}

        secure_gallery_extractor(FakeExtractor(session), registry)

        self.assertIs(registry[id(session)], session)

    def test_session_created_later_is_registered(self):
        registry = {}
        extr = FakeExtractor()

        secure_gallery_extractor(extr, registry)
        extr._init_session()

        self.assertIs(registry[id(extr.session)], extr.session)

    def test_parent_and_child_shared_session_is_registered_once(self):
        session = Mock()
        session.proxies = {}
        session.get_adapter.return_value = Mock()
        registry = {}

        parent = FakeExtractor(session)
        child = FakeExtractor(session)

        secure_gallery_extractor(parent, registry)
        secure_gallery_extractor(child, registry)

        self.assertEqual(len(registry), 1)
        self.assertIs(registry[id(session)], session)


class GalleryDlCloseSessionsTests(unittest.TestCase):

    def make_job(self, sessions, current_session=None):
        job = object.__new__(NiwanDownloadJob)
        job._niwan_sessions = {id(item): item for item in sessions}
        job.extractor = Mock()
        job.extractor.session = current_session
        job._niwan_sessions_closed = False
        return job

    def test_closes_parent_and_child_sessions(self):
        parent_session = Mock()
        child_session = Mock()
        job = self.make_job(
            [parent_session, child_session],
            child_session,
        )

        job.close_sessions()

        parent_session.close.assert_called_once()
        child_session.close.assert_called_once()
        self.assertEqual(job._niwan_sessions, {})

    def test_shared_session_is_closed_only_once(self):
        shared_session = Mock()
        job = self.make_job([shared_session], shared_session)

        job.close_sessions()

        shared_session.close.assert_called_once()

    def test_repeated_close_does_not_close_session_twice(self):
        session = Mock()
        job = self.make_job([session], session)

        job.close_sessions()
        job.close_sessions()

        session.close.assert_called_once()

    def test_other_sessions_are_closed_even_if_one_fails(self):
        broken_session = Mock()
        working_session = Mock()
        broken_session.close.side_effect = OSError("Gagal menutup sesi")

        job = self.make_job([broken_session, working_session])

        with self.assertRaises(RuntimeError):
            job.close_sessions()

        broken_session.close.assert_called_once()
        working_session.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
