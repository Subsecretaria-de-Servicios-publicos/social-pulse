from __future__ import annotations

import re
import time
from dataclasses import dataclass
from html import unescape
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from sqlalchemy.orm import Session

from app.models.media import MediaOutlet, MediaWebsiteSnapshot

USER_AGENT = "Mozilla/5.0 (compatible; SocialPulseAI/1.0; +https://social-pulse.local)"
MAX_READ_BYTES = 1_500_000


@dataclass
class WebsiteAnalysisResult:
    ok: bool
    data: dict[str, Any]
    error: str | None = None


def normalize_website_url(value: str | None) -> str:
    url = " ".join(str(value or "").split()).strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, flags=re.I):
        url = "https://" + url
    return url


def _clean_text(value: str | None, max_len: int | None = None) -> str | None:
    if not value:
        return None
    text = unescape(re.sub(r"\s+", " ", value)).strip()
    if not text:
        return None
    return text[:max_len] if max_len else text


def _extract_first(pattern: str, html: str, flags: int = re.I | re.S) -> str | None:
    match = re.search(pattern, html, flags)
    if not match:
        return None
    return _clean_text(match.group(1))


def _extract_title(html: str) -> str | None:
    return _clean_text(_extract_first(r"<title[^>]*>(.*?)</title>", html), 500)


def _extract_meta_description(html: str) -> str | None:
    patterns = [
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\'][^>]*>',
        r'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\'][^>]*>',
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\'][^>]*>',
    ]
    for pattern in patterns:
        value = _extract_first(pattern, html)
        if value:
            return _clean_text(value, 1000)
    return None


def _extract_canonical(base_url: str, html: str) -> str | None:
    value = _extract_first(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\'](.*?)["\'][^>]*>', html)
    if not value:
        value = _extract_first(r'<link[^>]+href=["\'](.*?)["\'][^>]+rel=["\']canonical["\'][^>]*>', html)
    return urljoin(base_url, value) if value else None


def _extract_rss(base_url: str, html: str) -> list[str]:
    urls: list[str] = []
    for match in re.finditer(r'<link[^>]+(?:type=["\']application/(?:rss|atom)\+xml["\']|rel=["\']alternate["\'])[^>]*>', html, re.I | re.S):
        tag = match.group(0)
        href = _extract_first(r'href=["\'](.*?)["\']', tag)
        if href:
            full = urljoin(base_url, href)
            if full not in urls:
                urls.append(full)
    # Fallbacks habituales.
    parsed = urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    for candidate in (urljoin(root, "/feed"), urljoin(root, "/rss"), urljoin(root, "/rss.xml")):
        if candidate not in urls:
            urls.append(candidate)
    return urls[:8]


def _extract_social_links(base_url: str, html: str) -> dict[str, list[str]]:
    links = {"facebook": [], "instagram": [], "tiktok": [], "youtube": [], "x": []}
    for href in re.findall(r'href=["\'](.*?)["\']', html, re.I | re.S):
        full = urljoin(base_url, unescape(href))
        low = full.lower()
        target = None
        if "facebook.com" in low:
            target = "facebook"
        elif "instagram.com" in low:
            target = "instagram"
        elif "tiktok.com" in low:
            target = "tiktok"
        elif "youtube.com" in low or "youtu.be" in low:
            target = "youtube"
        elif "twitter.com" in low or "x.com" in low:
            target = "x"
        if target and full not in links[target]:
            links[target].append(full)
    return {k: v[:5] for k, v in links.items() if v}


def _calculate_scores(data: dict[str, Any]) -> tuple[float, float]:
    technical = 0.0
    if data.get("is_online"):
        technical += 30
    if data.get("has_https"):
        technical += 20
    status = data.get("http_status") or 0
    if 200 <= status < 400:
        technical += 20
    response = data.get("response_time_ms") or 0
    if response and response <= 1500:
        technical += 15
    elif response and response <= 3000:
        technical += 8
    if data.get("has_rss"):
        technical += 15

    content = 0.0
    if data.get("page_title"):
        content += 25
    if data.get("meta_description"):
        content += 25
    if data.get("canonical_url"):
        content += 15
    if (data.get("h1_count") or 0) >= 1:
        content += 15
    if data.get("social_links"):
        content += 20

    return round(min(technical, 100), 2), round(min(content, 100), 2)


def analyze_website_url(url: str, timeout: int = 10) -> WebsiteAnalysisResult:
    clean_url = normalize_website_url(url)
    if not clean_url:
        return WebsiteAnalysisResult(ok=False, data={}, error="El medio no tiene sitio web cargado.")

    started = time.perf_counter()
    request = Request(clean_url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_READ_BYTES)
            final_url = response.geturl()
            status = int(getattr(response, "status", 200) or 200)
            headers = dict(response.headers.items())
    except HTTPError as exc:
        body = exc.read(MAX_READ_BYTES) if exc.fp else b""
        final_url = exc.geturl() or clean_url
        status = int(exc.code or 0)
        headers = dict(exc.headers.items()) if exc.headers else {}
    except URLError as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return WebsiteAnalysisResult(
            ok=False,
            data={
                "url": clean_url,
                "final_url": clean_url,
                "http_status": None,
                "is_online": False,
                "has_https": clean_url.lower().startswith("https://"),
                "response_time_ms": elapsed_ms,
            },
            error=f"No se pudo acceder al sitio: {exc.reason}",
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return WebsiteAnalysisResult(
            ok=False,
            data={
                "url": clean_url,
                "final_url": clean_url,
                "http_status": None,
                "is_online": False,
                "has_https": clean_url.lower().startswith("https://"),
                "response_time_ms": elapsed_ms,
            },
            error=f"Error al analizar el sitio: {exc}",
        )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    content_type = headers.get("Content-Type") or headers.get("content-type") or ""
    html_text = body.decode("utf-8", errors="ignore")

    title = _extract_title(html_text)
    description = _extract_meta_description(html_text)
    canonical = _extract_canonical(final_url, html_text)
    rss_urls = _extract_rss(final_url, html_text)
    social_links = _extract_social_links(final_url, html_text)
    h1_count = len(re.findall(r"<h1\b", html_text, re.I))

    data = {
        "url": clean_url,
        "final_url": final_url,
        "http_status": status,
        "is_online": 200 <= status < 500,
        "has_https": final_url.lower().startswith("https://"),
        "response_time_ms": elapsed_ms,
        "content_type": content_type[:255],
        "page_size_bytes": len(body),
        "page_title": title,
        "meta_description": description,
        "canonical_url": canonical,
        "has_rss": bool(rss_urls),
        "rss_urls": rss_urls,
        "h1_count": h1_count,
        "social_links": social_links,
    }
    technical_score, content_score = _calculate_scores(data)
    data["technical_score"] = technical_score
    data["content_score"] = content_score
    return WebsiteAnalysisResult(ok=True, data=data, error=None)


def analyze_and_store_website(db: Session, outlet_id: int) -> MediaWebsiteSnapshot:
    outlet = db.get(MediaOutlet, outlet_id)
    if not outlet:
        raise ValueError("Medio no encontrado.")
    result = analyze_website_url(outlet.website_url)
    data = result.data
    snapshot = MediaWebsiteSnapshot(
        media_outlet_id=outlet.id,
        url=data.get("url") or normalize_website_url(outlet.website_url),
        final_url=data.get("final_url"),
        http_status=data.get("http_status"),
        is_online=bool(data.get("is_online")),
        has_https=bool(data.get("has_https")),
        response_time_ms=int(data.get("response_time_ms") or 0),
        content_type=data.get("content_type"),
        page_size_bytes=int(data.get("page_size_bytes") or 0),
        page_title=data.get("page_title"),
        meta_description=data.get("meta_description"),
        canonical_url=data.get("canonical_url"),
        has_rss=bool(data.get("has_rss")),
        rss_urls=data.get("rss_urls") or [],
        h1_count=int(data.get("h1_count") or 0),
        social_links=data.get("social_links") or {},
        technical_score=float(data.get("technical_score") or 0),
        content_score=float(data.get("content_score") or 0),
        notes=result.error,
        raw_data=data,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot
