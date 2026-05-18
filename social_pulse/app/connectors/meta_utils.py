import re
from urllib.parse import parse_qs, urlparse


def extract_facebook_object_id(url: str) -> str | None:
    """
    Extrae un ID usable por Meta Graph API.

    Soporta:
    - facebook:1133121026542103_122099618834354785
    - https://www.facebook.com/photo/?fbid=122099618720354785
    - https://www.facebook.com/watch/?v=1880545989271025
    - https://www.facebook.com/reel/968534429102162
    - https://www.facebook.com/{page}/posts/{id}

    Recomendado para pruebas reales:
    - facebook:PAGE_ID_POST_ID
    """
    if not url:
        return None

    raw = url.strip()

    if raw.startswith("facebook:"):
        value = raw.replace("facebook:", "", 1).strip()
        if value:
            return value

    parsed = urlparse(raw)
    path = parsed.path.strip("/")
    query = parse_qs(parsed.query or "")

    if path.startswith("share/r/") or path.startswith("share/v/") or path.startswith("share/p/"):
        return None

    for key in ("fbid", "story_fbid", "v"):
        values = query.get(key)
        if values and values[0].isdigit():
            return values[0]

    patterns = [
        r"(?:^|/)reel/(\d+)",
        r"(?:^|/)videos/(\d+)",
        r"(?:^|/)posts/(\d+)",
        r"(?:^|/)photos/(\d+)",
        r"(?:^|/)permalink/(\d+)",
    ]

    for pattern in patterns:
        match = re.search(pattern, path)
        if match:
            return match.group(1)

    numeric_ids = re.findall(r"\d{8,}", path)
    if numeric_ids:
        return numeric_ids[-1]

    return None


def extract_instagram_shortcode(url: str) -> str | None:
    """
    Extrae shortcode de Instagram:
    - /p/{shortcode}/
    - /reel/{shortcode}/
    - /tv/{shortcode}/
    """
    if not url:
        return None

    parsed = urlparse(url)
    path = parsed.path.strip("/")

    match = re.search(r"^(p|reel|tv)/([^/]+)", path)
    if match:
        return match.group(2)

    return None