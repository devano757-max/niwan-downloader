from networking.niwan_requests import NiwanRequestsAdapter


def _secure_session(extractor):
    """Memasang adapter NIWAN pada sesi Requests milik gallery-dl."""
    session = getattr(extractor, "session", None)

    if session is None:
        return

    if not hasattr(session, "mount") or not hasattr(session, "proxies"):
        raise TypeError("Sesi extractor bukan Requests Session yang valid.")

    session.trust_env = False
    session.proxies.clear()

    original_adapter = session.get_adapter("https://")

    if isinstance(original_adapter, NiwanRequestsAdapter):
        niwan_adapter = original_adapter
    else:
        ssl_context = getattr(original_adapter, "ssl_context", None)
        source_address = getattr(original_adapter, "source_address", None)

        niwan_adapter = NiwanRequestsAdapter(
            ssl_context=ssl_context,
            source_address=source_address,
        )
        session.mount("https://", niwan_adapter)

    http_adapter = session.get_adapter("http://")

    if http_adapter is not niwan_adapter:
        session.mount("http://", niwan_adapter)

    extractor._niwan_requests_adapter = niwan_adapter

    registry = getattr(extractor, "_niwan_session_registry", None)
    if registry is not None:
        registry[id(session)] = session


def secure_gallery_extractor(extractor, session_registry=None):
    """Memasang pengamanan NIWAN dan mencatat sesi extractor."""
    if session_registry is not None:
        extractor._niwan_session_registry = session_registry

    if getattr(extractor, "_niwan_security_installed", False):
        _secure_session(extractor)
        return extractor

    original_init_options = extractor._init_options
    original_init_session = extractor._init_session

    def secure_init_options():
        original_init_options()
        extractor._proxies = {}

    def secure_init_session():
        original_init_session()
        _secure_session(extractor)

    extractor._init_options = secure_init_options
    extractor._init_session = secure_init_session
    extractor._proxies = {}

    if getattr(extractor, "session", None) is not None:
        _secure_session(extractor)

    extractor._init_options = secure_init_options
    extractor._init_session = secure_init_session
    extractor._proxies = {}

    extractor._niwan_security_installed = True
    return extractor


__all__ = ["secure_gallery_extractor"]
