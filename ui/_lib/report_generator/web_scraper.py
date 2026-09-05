"""Web scraping and article extraction with image discovery."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag
from PIL import Image as PillowImage

from ui._lib.report_generator.contracts import ExtractedImage, ScrapedArticle

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_EXCLUDED_IMG_PATTERNS = re.compile(
    r"(?i)(?:avatar|logo|icon|badge|button|pixel|banner|sponsor|ad-|social|gravatar|footer)"
)


def _extract_title(soup: BeautifulSoup) -> str:
    h1 = soup.find("h1")
    if h1 and h1.text.strip():
        return h1.text.strip()
    if soup.title and soup.title.text.strip():
        return soup.title.text.strip()
    return "Bài viết kỹ thuật"


def _extract_paragraphs(container: Tag | BeautifulSoup) -> list[str]:
    paragraphs: list[str] = []
    for p in container.find_all(["p", "h2", "h3", "h4", "li"]):
        txt = p.get_text(separator=" ", strip=True)
        if len(txt) > 25 and not any(
            skip in txt.lower() for skip in ["cookie", "subscribe", "newsletter"]
        ):
            paragraphs.append(txt)
    return paragraphs


def _download_and_validate_image(
    full_img_url: str,
    cache_dir: Path,
) -> tuple[str, int, int] | None:
    parsed_img = urlparse(full_img_url)
    path_lower = parsed_img.path.lower()
    if path_lower.endswith((".svg", ".ico", ".gif")) or _EXCLUDED_IMG_PATTERNS.search(full_img_url):
        return None

    img_hash = hashlib.sha256(full_img_url.encode("utf-8")).hexdigest()[:16]
    ext = os.path.splitext(path_lower)[1]
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".png"
    local_img_path = cache_dir / f"{img_hash}{ext}"

    try:
        if not local_img_path.exists():
            img_resp = requests.get(full_img_url, headers=_HEADERS, timeout=15)
            img_resp.raise_for_status()
            local_img_path.write_bytes(img_resp.content)

        with PillowImage.open(local_img_path) as im:
            w, h = im.size
            if w < 180 or h < 120:
                return None
        return str(local_img_path), w, h
    except Exception:
        return None


def _discover_and_cache_images(
    container: Tag | BeautifulSoup,
    target_url: str,
    cache_dir: Path,
) -> list[ExtractedImage]:
    images: list[ExtractedImage] = []
    seen_urls: set[str] = set()

    for img in container.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-original")
        if not src or not isinstance(src, str):
            continue
        full_img_url = urljoin(target_url, src.strip())
        if full_img_url in seen_urls:
            continue
        seen_urls.add(full_img_url)

        raw_alt = img.get("alt")
        alt_str = raw_alt.strip() if isinstance(raw_alt, str) else ""

        result = _download_and_validate_image(full_img_url, cache_dir)
        if result is None:
            continue
        local_path, w, h = result

        images.append(
            ExtractedImage(
                url=full_img_url,
                local_path=local_path,
                alt_text=alt_str or f"Ảnh minh hoạ {len(images) + 1}",
                width=w,
                height=h,
            )
        )
    return images


def scrape_article(
    url_or_text: str,
    *,
    is_url: bool = True,
    cache_dir: Path | None = None,
) -> ScrapedArticle:
    """Extract readable technical content and images from a URL or raw text."""
    if not is_url:
        cleaned_text = url_or_text.strip()
        paras = [p.strip() for p in cleaned_text.split("\n\n") if p.strip()]
        title = paras[0][:100] if paras else "Văn bản phân tích kỹ thuật"
        return ScrapedArticle(
            url="",
            title=title,
            raw_text=cleaned_text,
            paragraphs=paras,
            images=[],
        )

    target_url = url_or_text.strip()
    try:
        response = requests.get(target_url, headers=_HEADERS, timeout=25)
        response.raise_for_status()
        html = response.text
    except Exception as err:
        return ScrapedArticle(
            url=target_url,
            title="Lỗi tải URL",
            raw_text=f"Không thể tải nội dung từ URL {target_url}: {err}",
            paragraphs=[],
            images=[],
        )

    soup = BeautifulSoup(html, "html.parser")
    title = _extract_title(soup)

    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "aside"]):
        tag.decompose()

    main_elem = (
        soup.find("article")
        or soup.find("main")
        or soup.find("div", class_=re.compile(r"content|post|article|body"))
        or soup.body
        or soup
    )

    paragraphs = _extract_paragraphs(main_elem)
    raw_text = "\n\n".join(paragraphs)

    effective_cache_dir = cache_dir or Path("/tmp/mti-report-images")
    effective_cache_dir.mkdir(parents=True, exist_ok=True)
    images = _discover_and_cache_images(main_elem, target_url, effective_cache_dir)

    return ScrapedArticle(
        url=target_url,
        title=title,
        raw_text=raw_text,
        paragraphs=paragraphs,
        images=images,
    )
