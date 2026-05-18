from app.services.platform_service import detect_platform


def test_detect_platforms():
    assert detect_platform("https://www.facebook.com/reel/123") == "facebook"
    assert detect_platform("https://www.instagram.com/p/abc") == "instagram"
    assert detect_platform("https://www.tiktok.com/@u/video/1") == "tiktok"
    assert detect_platform("https://x.com/user/status/1") == "x"
