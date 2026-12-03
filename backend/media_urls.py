import ipaddress
from urllib.parse import urlsplit


YOUTUBE_DOMAINS = ("youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com")


def is_public_ip(address):
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def media_url(value):
    error = "Gunakan URL HTTPS publik yang mengarah langsung ke file MP4."
    if not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value:
        raise ValueError(error)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError(error) from None
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment or port == 0:
        raise ValueError(error)
    host = parts.hostname.rstrip(".")
    if any(host == domain or host.endswith(f".{domain}") for domain in YOUTUBE_DOMAINS):
        raise ValueError("Gunakan tab YouTube untuk link momen. Impor MP4 memerlukan URL file langsung dari penyedia sumber.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".localhost", ".local")):
            raise ValueError(error) from None
    else:
        if not is_public_ip(address):
            raise ValueError(error)
    return parts
