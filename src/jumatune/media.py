"""Small media-identity helpers shared by playback and the library."""

from urllib.parse import urlparse


def is_temporary_googlevideo_url(url: str) -> bool:
    """Return whether a URL points directly to YouTube's temporary media CDN."""

    try:
        hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return hostname == "googlevideo.com" or hostname.endswith(".googlevideo.com")
