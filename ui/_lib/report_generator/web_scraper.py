"""Web scraping and article extraction with image discovery."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import re
import socket
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import trafilatura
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
_ALLOWED_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_IMAGE_BYTES = 5_000_000
_MAX_REDIRECTS = 5
_MARKDOWN_IMAGE_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)")
_LOGGER = logging.getLogger(__name__)


class ArticleScrapeError(ValueError):
    """Raised when a URL cannot be safely fetched or meaningfully extracted."""


def _validate_public_url(target_url: str) -> None:
    parsed = urlparse(target_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ArticleScrapeError("URL phải dùng giao thức http hoặc https hợp lệ")

    try:
        addresses = {
            item[4][0].split("%", 1)[0]
            for item in socket.getaddrinfo(
                parsed.hostname,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        }
    except OSError as error:
        raise ArticleScrapeError("Không thể phân giải máy chủ của URL") from error

    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ArticleScrapeError("URL trỏ tới địa chỉ mạng nội bộ hoặc không được phép")


def _fetch_html(target_url: str) -> tuple[str, str]:
    current_url = target_url
    for redirect_number in range(_MAX_REDIRECTS + 1):
        _validate_public_url(current_url)
        response = requests.get(
            current_url,
            headers=_HEADERS,
            timeout=25,
            stream=True,
            allow_redirects=False,
        )
        try:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location or redirect_number == _MAX_REDIRECTS:
                    raise ArticleScrapeError("URL chuyển hướng quá nhiều hoặc không hợp lệ")
                current_url = urljoin(current_url, location)
                continue

            response.raise_for_status()
            content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type and content_type not in _ALLOWED_CONTENT_TYPES:
                raise ArticleScrapeError("URL không trả về nội dung HTML")

            chunks: list[bytes] = []
            total_bytes = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total_bytes += len(chunk)
                if total_bytes > _MAX_RESPONSE_BYTES:
                    raise ArticleScrapeError("Nội dung URL vượt quá giới hạn cho phép")
                chunks.append(chunk)

            encoding = getattr(response, "encoding", None) or "utf-8"
            return current_url, b"".join(chunks).decode(encoding, errors="replace")
        finally:
            response.close()

    raise ArticleScrapeError("Không thể tải URL sau nhiều lần chuyển hướng")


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


def _read_capped_response(response: requests.Response, max_bytes: int) -> bytes | None:
    """Read a streamed response, returning None as soon as it exceeds the cap."""
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > max_bytes:
                return None
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            _LOGGER.info("Bỏ qua ảnh vượt quá giới hạn %d byte", max_bytes)
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _download_and_validate_image(
    full_img_url: str,
    cache_dir: Path,
) -> tuple[str, int, int] | None:
    try:
        _validate_public_url(full_img_url)
    except ArticleScrapeError:
        return None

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
            img_resp = requests.get(full_img_url, headers=_HEADERS, timeout=15, stream=True)
            try:
                img_resp.raise_for_status()
                content = _read_capped_response(img_resp, _MAX_IMAGE_BYTES)
            finally:
                img_resp.close()
            if content is None:
                return None
            local_img_path.write_bytes(content)

        with PillowImage.open(local_img_path) as im:
            w, h = im.size
            if w < 180 or h < 120:
                return None
            img_format = (im.format or "").upper()
            if img_format not in {"PNG", "JPEG", "JPG"} or local_img_path.suffix.lower() == ".webp":
                png_path = cache_dir / f"{img_hash}.png"
                converted = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
                converted.save(png_path, format="PNG")
                if png_path != local_img_path and local_img_path.exists():
                    local_img_path.unlink(missing_ok=True)
                local_img_path = png_path
        return str(local_img_path), w, h
    except Exception:
        return None


def _extract_image_context_from_markdown(markdown: str, match_start: int, alt_text: str) -> str:
    cleaned_alt = alt_text.strip()
    prefix = markdown[max(0, match_start - 400) : match_start].strip()
    lines = [
        re.sub(r"!\[[^\]]*\]\([^)]+\)", "", line).strip(" #*-_\t")
        for line in prefix.splitlines()
    ]
    lines = [line for line in lines if len(line) > 15]
    context_hint = lines[-1][:180] if lines else ""
    if cleaned_alt and context_hint and cleaned_alt.lower() not in context_hint.lower():
        return f"{cleaned_alt} — {context_hint}"
    return cleaned_alt or context_hint


def _cache_markdown_images(markdown: str, target_url: str, cache_dir: Path) -> list[ExtractedImage]:
    images: list[ExtractedImage] = []
    seen_urls: set[str] = set()
    for match in _MARKDOWN_IMAGE_PATTERN.finditer(markdown):
        alt_text, source = match.group(1), match.group(2)
        full_img_url = urljoin(target_url, source)
        if full_img_url in seen_urls:
            continue
        seen_urls.add(full_img_url)
        result = _download_and_validate_image(full_img_url, cache_dir)
        if result is None:
            continue
        local_path, width, height = result
        rich_alt = _extract_image_context_from_markdown(markdown, match.start(), alt_text)
        images.append(
            ExtractedImage(
                url=full_img_url,
                local_path=local_path,
                alt_text=rich_alt or f"Ảnh minh hoạ {len(images) + 1}",
                width=width,
                height=height,
            )
        )
    return images


def _pick_img_tag_source(img_tag: Tag) -> str:
    for attr in ("data-src", "data-lazy-src", "data-original", "data-actualsrc", "src"):
        val = img_tag.get(attr)
        if isinstance(val, str) and val.strip() and not val.strip().startswith("data:"):
            return val.strip()
    for srcset_attr in ("data-srcset", "srcset"):
        srcset = img_tag.get(srcset_attr)
        if isinstance(srcset, str) and srcset.strip():
            candidates = [part.strip().split()[0] for part in srcset.split(",") if part.strip()]
            if candidates:
                best = candidates[-1]
                if not best.startswith("data:"):
                    return best
    return ""


def _extract_img_tag_context(img_tag: Tag) -> str:
    parts: list[str] = []
    alt = img_tag.get("alt") or img_tag.get("title") or ""
    if isinstance(alt, str) and alt.strip():
        parts.append(alt.strip())
    figure = img_tag.find_parent("figure")
    if isinstance(figure, Tag):
        figcaption = figure.find("figcaption")
        if isinstance(figcaption, Tag):
            cap_text = figcaption.get_text(" ", strip=True)
            if cap_text and cap_text not in parts:
                parts.append(cap_text)
    prev_block = img_tag.find_previous(["p", "h2", "h3", "h4", "li"])
    if isinstance(prev_block, Tag):
        prev_text = prev_block.get_text(" ", strip=True)
        if len(prev_text) > 15:
            parts.append(prev_text[:180])
    return " — ".join(parts)


def _cache_dom_images(
    soup: BeautifulSoup,
    target_url: str,
    cache_dir: Path,
    existing_images: list[ExtractedImage],
) -> list[ExtractedImage]:
    images = list(existing_images)
    seen_urls = {img.url for img in images}
    seen_paths = {img.local_path for img in images if img.local_path}

    container: Tag | BeautifulSoup = soup
    for selector in (
        "article",
        "[itemprop='articleBody']",
        ".post-body",
        ".post-content",
        ".entry-content",
        ".article-content",
        "main",
    ):
        found = soup.select_one(selector)
        if found is not None and found.find("img") is not None:
            container = found
            break

    for img_tag in container.find_all("img"):
        raw_src = _pick_img_tag_source(img_tag)
        if not raw_src:
            continue
        full_img_url = urljoin(target_url, raw_src)
        if full_img_url in seen_urls:
            continue
        seen_urls.add(full_img_url)
        result = _download_and_validate_image(full_img_url, cache_dir)
        if result is None:
            continue
        local_path, width, height = result
        if local_path in seen_paths:
            continue
        seen_paths.add(local_path)
        context_text = _extract_img_tag_context(img_tag)
        images.append(
            ExtractedImage(
                url=full_img_url,
                local_path=local_path,
                alt_text=context_text or f"Ảnh minh hoạ {len(images) + 1}",
                width=width,
                height=height,
            )
        )
    return images


def _fallback_markdown(soup: BeautifulSoup) -> str:
    for selector in (".post-body", "[itemprop='articleBody']", "main", "body"):
        container = soup.select_one(selector)
        if container is not None:
            paragraphs = _extract_paragraphs(container)
            if paragraphs:
                return "\n\n".join(paragraphs)
    return ""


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
        final_url, html = _fetch_html(target_url)
    except Exception as err:
        _LOGGER.warning("Article fetch failed for %s: %s", target_url, err)
        return ScrapedArticle(
            url=target_url,
            title="Lỗi tải URL",
            raw_text="",
            paragraphs=[],
            images=[],
            error=str(err),
        )

    soup = BeautifulSoup(html, "html.parser")
    title = _extract_title(soup)

    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "aside"]):
        tag.decompose()

    raw_text = trafilatura.extract(
        str(soup),
        url=final_url,
        output_format="markdown",
        include_links=True,
        include_images=True,
        include_comments=False,
        favor_recall=True,
    ) or ""
    if not raw_text.strip():
        raw_text = _fallback_markdown(soup)
    if not raw_text.strip():
        return ScrapedArticle(
            url=final_url,
            title=title,
            raw_text="",
            paragraphs=[],
            images=[],
            error="Không trích xuất được nội dung bài viết từ URL",
        )

    paragraphs = [block.strip() for block in re.split(r"\n\s*\n", raw_text) if block.strip()]

    effective_cache_dir = cache_dir or (Path(tempfile.gettempdir()) / "mti-report-images")
    effective_cache_dir.mkdir(parents=True, exist_ok=True)
    images = _cache_markdown_images(raw_text, final_url, effective_cache_dir)
    images = _cache_dom_images(soup, final_url, effective_cache_dir, images)

    return ScrapedArticle(
        url=final_url,
        title=title,
        raw_text=raw_text,
        paragraphs=paragraphs,
        images=images,
    )
