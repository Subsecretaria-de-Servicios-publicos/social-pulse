from urllib.parse import urlparse

def detect_platform(url: str) -> str:
    value = (url or "").lower().strip()

    if value.startswith("facebook:"):
        return "facebook"

    if "facebook.com" in value or "fb.watch" in value:
        return "facebook"

    if "instagram.com" in value:
        return "instagram"

    if "tiktok.com" in value:
        return "tiktok"

    if "x.com" in value or "twitter.com" in value:
        return "x"

    return "unknown"
