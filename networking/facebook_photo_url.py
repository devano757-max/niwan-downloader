from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def route_facebook_photo_to_album(url):
    """Arahkan tautan foto Facebook ke extractor set jika memiliki ID album."""
    parts = urlsplit(url)

    if parts.path.rstrip("/") != "/photo":
        return url

    if "setextract" in parts.query.split("&"):
        return url

    pairs = parse_qsl(parts.query, keep_blank_values=True)

    fbid_values = [value for key, value in pairs if key == "fbid"]
    set_values = [value for key, value in pairs if key == "set"]

    if len(fbid_values) != 1 or len(set_values) != 1:
        return url

    if not fbid_values[0] or not set_values[0]:
        return url

    other_pairs = [
        (key, value)
        for key, value in pairs
        if key not in ("fbid", "set")
    ]

    query = urlencode(
        other_pairs + [
            ("fbid", fbid_values[0]),
            ("set", set_values[0]),
        ]
    ) + "&setextract"

    return urlunsplit((
        parts.scheme,
        parts.netloc,
        parts.path,
        query,
        parts.fragment,
    ))
