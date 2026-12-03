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
from PIL import ImageStat

from ui._lib.report_generator.contracts import ExtractedImage, ScrapedArticle

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_EXCLUDED_IMG_PATTERNS = re.compile(
    r"(?i)(?:avatar|logo|icon|badge|button|pixel|banner|sponsor|ad-|social|gravatar|footer|"
    r"gradient|bottom-cta|(?:^|[/_-])cta(?:[._/-]|$)|author|headshot|portrait|"
    r"transparent_small|promo|newsletter|subscribe|background|(?:^|[/_-])bg(?:[._/-]|$)|"
    r"wavy|thumbnail)"
)
_EXCLUDED_IMG_CLASS_RE = re.compile(
    r"(?i)(?:author|bio|cta|gradient|promo|newsletter|related|sidebar|share|social|"
    r"comment|w-condition-invisible|navbar|footer|header|hero_blog_author|hero-post)"
)
_DECORATIVE_ALT_RE = re.compile(
    r"(?i)(?:abstract.*wavy|smooth flowing pattern|woman using her phone|stock photo|gradient background)"
)
_RICH_BODY_SELECTORS = (
    ".w-richtext",
    ".rich-text",
    ".text-rich-text",
    ".article-body",
    "[itemprop='articleBody']",
    ".post-body",
    ".post-content",
    ".entry-content",
    ".article-content",
)
_DOM_CONTAINER_SELECTORS = (*_RICH_BODY_SELECTORS, "article", "main")
_ALLOWED_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_IMAGE_BYTES = 5_000_000
_MAX_REDIRECTS = 5
_MARKDOWN_IMAGE_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)")
_LOGGER = logging.getLogger(__name__)

# --- Nguồn dự phòng đọc-trang (reader fallback) ------------------------------
# Nhiều site threat-intel nằm sau Cloudflare/DataDome: request thường nhận 403/429
# hoặc chỉ là trang "kiểm tra bot". Khi đó thử lại qua một dịch vụ đọc-trang đã
# render sẵn (mặc định https://r.jina.ai/<url>), trả về Markdown.
READER_FALLBACK_ENV = "MBI_REPORT_READER_FALLBACK"
READER_BASE_ENV = "MBI_REPORT_READER_BASE"
READER_TIMEOUT_ENV = "MBI_REPORT_READER_TIMEOUT"
DEFAULT_READER_BASE = "https://r.jina.ai/"

# IOC chỉ được lấy từ chữ mà tác giả viết, không phải đích của link. Nav/sidebar/
# related/footer/CDN luôn nằm ở đích link hoặc thuộc tính HTML, nên bỏ đích link là
# chúng biến mất theo cấu trúc — không cần danh sách từ khoá hay phân tầng tin cậy.
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_BARE_LINK_LINE_RE = re.compile(r"^[ \t]*(?:[-*+>][ \t]*)?<?https?://\S+>?[ \t]*$")


def _visible_text(markdown: str) -> str:
    """Markdown -> chữ hiển thị: bỏ ảnh, bỏ đích link, bỏ dòng chỉ có link sống.

    Dòng chỉ chứa URL bị bỏ **chỉ khi** URL là link sống (http/https); URL đã defang
    (`hxxp://`, `[.]`) được giữ vì tác giả defang đúng để công bố IOC.
    """
    kept: list[str] = []
    for raw_line in markdown.splitlines():
        line = _MD_IMAGE_RE.sub(" ", raw_line)
        line = _MD_LINK_RE.sub(r"\1", line)
        if _BARE_LINK_LINE_RE.match(line):
            continue
        kept.append(" ".join(line.split()))
    # Giữ cấu trúc đoạn: gộp dòng trống liên tiếp, không nuốt toàn bộ newline.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()

DEFAULT_READER_TIMEOUT = 60.0
_READER_HEADERS = {
    "User-Agent": _HEADERS["User-Agent"],
    "Accept": "text/markdown, text/plain;q=0.9, */*;q=0.1",
}
# Dưới ngưỡng này thì coi như không lấy được bài (trang lỗi/challenge/tóm tắt rỗng).
_MIN_ARTICLE_CHARS = 400
_BOT_CHALLENGE_MARKERS = (
    "performing security verification",
    "just a moment",
    "checking your browser",
    "cf-browser-verification",
    "enable javascript and cookies to continue",
    "attention required",
    "verify you are human",
)
# Marker cho biết chính dịch vụ đọc-trang báo lỗi khi lấy URL gốc.
_READER_ERROR_MARKERS = (
    "warning: target url returned error",
    "abusealleviationerror",
    "anonymous access to domain",
)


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


def reader_fallback_enabled() -> bool:
    """Allow tests/ops to disable the reader fallback with an env switch."""
    raw = os.environ.get(READER_FALLBACK_ENV, "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "disabled"}


def _reader_endpoint(target_url: str) -> str:
    base = os.environ.get(READER_BASE_ENV, "").strip() or DEFAULT_READER_BASE
    if "{url}" in base:
        return base.replace("{url}", target_url)
    return f"{base.rstrip('/')}/{target_url}"


def _reader_timeout() -> float:
    raw = os.environ.get(READER_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_READER_TIMEOUT
    try:
        return max(5.0, float(raw))
    except ValueError:
        return DEFAULT_READER_TIMEOUT


def looks_like_bot_challenge(text: str) -> bool:
    """True when the body is a bot-check interstitial rather than the article."""
    lowered = text.lower()
    return any(marker in lowered for marker in _BOT_CHALLENGE_MARKERS)


def parse_reader_payload(payload: str, fallback_url: str) -> tuple[str, str, str]:
    """Split a reader response into (title, source_url, markdown body).

    Reader services return an optional header block (``Title:``, ``URL Source:``,
    ``Published Time:``) followed by ``Markdown Content:`` and then the article,
    sometimes wrapped in a ``` fence.
    """
    text = payload.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    title = ""
    source_url = fallback_url
    body = text
    marker = "Markdown Content:"
    if marker in text:
        header, _, rest = text.partition(marker)
        body = rest
        for line in header.splitlines():
            key, sep, value = line.partition(":")
            if not sep:
                continue
            lowered = key.strip().lower()
            if lowered == "title":
                title = value.strip()
            elif lowered == "url source" and value.strip():
                source_url = value.strip()
    return title, source_url, body.strip()


def _fetch_via_reader(target_url: str) -> tuple[str, str, str]:
    """Fetch an article through the reader fallback; return (title, url, markdown)."""
    # Vẫn chặn URL nội bộ: không để dịch vụ bên ngoài truy cập hộ vào mạng của ta.
    _validate_public_url(target_url)
    endpoint = _reader_endpoint(target_url)
    _LOGGER.info("Tải lại qua nguồn dự phòng đọc-trang: %s", endpoint)
    response = requests.get(endpoint, headers=_READER_HEADERS, timeout=_reader_timeout())
    try:
        response.raise_for_status()
        payload = response.text
    finally:
        response.close()

    title, source_url, body = parse_reader_payload(payload, target_url)
    if looks_like_bot_challenge(body):
        raise ArticleScrapeError("Nguồn dự phòng chỉ trả về trang kiểm tra bot")
    lowered = body.lower()
    for marker in _READER_ERROR_MARKERS:
        if marker in lowered:
            raise ArticleScrapeError("Nguồn dự phòng báo lỗi khi tải URL gốc")
    if len(body) < _MIN_ARTICLE_CHARS:
        raise ArticleScrapeError("Nguồn dự phòng không trả về đủ nội dung bài viết")
    return title, source_url, body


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
            gray_stddev = ImageStat.Stat(im.convert("L")).stddev[0]
            if gray_stddev < 14.0:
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
    for selector in _DOM_CONTAINER_SELECTORS:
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


def _html_is_bot_challenge(html: str) -> bool:
    """True when the fetched HTML is a bot-check interstitial, not the article."""
    if len(html) > 250_000:  # trang challenge luôn rất nhỏ; trang thật thì không
        return False
    return looks_like_bot_challenge(html[:20_000])


def _should_prune_img_tag(img_tag: Tag) -> bool:
    alt = img_tag.get("alt") or img_tag.get("title") or ""
    if isinstance(alt, str) and _DECORATIVE_ALT_RE.search(alt):
        return True
    node: Tag | None = img_tag
    for _ in range(5):
        if node is None or node.name in {"body", "main", "article"}:
            break
        if node.has_attr("hidden") or str(node.get("aria-hidden", "")).lower() == "true":
            return True
        cls = " ".join(str(c) for c in (node.get("class") or []))
        node_id = str(node.get("id") or "")
        if _EXCLUDED_IMG_CLASS_RE.search(f"{cls} {node_id}"):
            return True
        node = node.parent if isinstance(node.parent, Tag) else None
    return False


def _prune_non_content_images(soup: BeautifulSoup) -> None:
    for img_tag in list(soup.find_all("img")):
        if _should_prune_img_tag(img_tag):
            img_tag.decompose()

    rich_containers: list[Tag] = []
    for selector in _RICH_BODY_SELECTORS:
        for node in soup.select(selector):
            if node.find("img") is not None:
                rich_containers.append(node)
    if rich_containers:
        inside_ids = {id(img) for rc in rich_containers for img in rc.find_all("img")}
        for img_tag in list(soup.find_all("img")):
            if id(img_tag) not in inside_ids:
                img_tag.decompose()


def _article_from_html(final_url: str, html: str, cache_dir: Path) -> ScrapedArticle:
    """Extract a readable article from fetched HTML (the primary path)."""
    soup = BeautifulSoup(html, "html.parser")
    title = _extract_title(soup)

    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "aside"]):
        tag.decompose()
    _prune_non_content_images(soup)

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

    images = _cache_markdown_images(raw_text, final_url, cache_dir)
    images = _cache_dom_images(soup, final_url, cache_dir, images)
    raw_text = _visible_text(raw_text)
    paragraphs = [block.strip() for block in re.split(r"\n\s*\n", raw_text) if block.strip()]

    return ScrapedArticle(
        url=final_url,
        source_url=final_url,
        title=title,
        raw_text=raw_text,
        paragraphs=paragraphs,
        images=images,
    )


def _readable_title(title: str, markdown: str) -> str:
    if title.strip():
        return title.strip()
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip()
            if heading:
                return heading
        elif len(stripped) > 15:
            return stripped[:120]
    return "Bài viết kỹ thuật"


def scrape_article(
    url_or_text: str,
    *,
    is_url: bool = True,
    cache_dir: Path | None = None,
) -> ScrapedArticle:
    """Extract readable technical content and images from a URL or raw text.

    Thứ tự thử khi `is_url=True`:
      1. tải HTML gốc + `trafilatura` (đường chuẩn);
      2. nếu trang chặn bot (403/429/challenge) hoặc không trích xuất được nội dung,
         thử lại qua nguồn dự phòng đọc-trang (`MBI_REPORT_READER_BASE`, mặc định
         `https://r.jina.ai/<url>`), nhận Markdown. Tắt bằng
         `MBI_REPORT_READER_FALLBACK=0`.
    """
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
    effective_cache_dir = cache_dir or (Path(tempfile.gettempdir()) / "mti-report-images")
    effective_cache_dir.mkdir(parents=True, exist_ok=True)

    final_url = target_url
    direct_error: str | None = None
    html = ""
    try:
        final_url, html = _fetch_html(target_url)
    except Exception as err:
        direct_error = str(err)
    if html and _html_is_bot_challenge(html):
        direct_error = "Trang gốc trả về lớp kiểm tra bot (Cloudflare/DataDome)"
        html = ""
    if html:
        primary = _article_from_html(final_url, html, effective_cache_dir)
        if primary.error is None:
            return primary
        direct_error = primary.error

    if not reader_fallback_enabled():
        _LOGGER.warning("Article fetch failed for %s: %s", target_url, direct_error)
        return ScrapedArticle(
            url=target_url,
            title="Lỗi tải URL",
            raw_text="",
            paragraphs=[],
            images=[],
            error=direct_error or "Không tải được URL",
        )

    try:
        reader_title, reader_url, markdown = _fetch_via_reader(target_url)
    except Exception as err:
        _LOGGER.warning(
            "Article fetch failed for %s (primary: %s; reader: %s)", target_url, direct_error, err
        )
        combined = f"{direct_error or 'Không tải được URL gốc'}; nguồn dự phòng: {err}"
        return ScrapedArticle(
            url=target_url,
            title="Lỗi tải URL",
            raw_text="",
            paragraphs=[],
            images=[],
            error=combined,
        )

    images = _cache_markdown_images(markdown, reader_url, effective_cache_dir)
    cleaned = _visible_text(markdown)
    paragraphs = [block.strip() for block in re.split(r"\n\s*\n", cleaned) if block.strip()]
    _LOGGER.info("Đã lấy %s qua nguồn dự phòng đọc-trang (%d ký tự)", target_url, len(cleaned))
    return ScrapedArticle(
        url=reader_url,
        source_url=target_url,
        title=_readable_title(reader_title, markdown),
        raw_text=cleaned,
        paragraphs=paragraphs,
        images=images,
        fetched_via="reader",
    )
