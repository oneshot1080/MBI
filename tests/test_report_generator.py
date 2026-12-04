"""Tests for Report Generator (sentence builder, IOC processor, renderer, adapters)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import docx
import pytest
from docx.oxml.ns import qn

from ui._lib.report_generator import web_scraper
from ui._lib.report_generator.ai_adapters import (
    ApiDraftingAdapter,
    BaseAiDraftingAdapter,
    BaseDraftingAdapter,
    DraftingAdapterRegistry,
    LocalRuleDraftingAdapter,
    _append_canonical_nvd_urls,
    _assign_images_to_paragraphs,
    _normalize_affected_version,
    _resolve_malware_iocs_and_packages,
    resolve_drafting_adapter,
)
from ui._lib.report_generator.contracts import (
    CveItem,
    ExtractedImage,
    MalwareReportData,
    ScrapedArticle,
    Severity,
    VersionGroup,
    VulnerabilityReportData,
)
from ui._lib.report_generator.docx_renderer import (
    ANDROID_PACKAGE_FALLBACK,
    render_malware_report,
    render_vulnerability_report,
    sanitize_filename,
)
from ui._lib.report_generator.iocs_processor import (
    clear_vt_cache,
    defang,
    enrich_iocs_with_virustotal,
    extract_android_packages,
    extract_iocs,
    find_package,
    is_public_ip,
    refang,
)
from ui._lib.report_generator.sentence_builder import (
    build_vulnerability_qualifier_sentence,
)
from ui._lib.report_generator.web_scraper import scrape_article

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates" / "reports"


def _numbering(paragraph: docx.text.paragraph.Paragraph) -> tuple[str, str] | None:
    num_pr = paragraph._p.pPr.numPr if paragraph._p.pPr is not None else None
    if num_pr is None:
        return None
    return (
        num_pr.numId.get(qn("w:val")),
        num_pr.ilvl.get(qn("w:val")),
    )


def test_sentence_builder_all_combinations() -> None:
    # 1. All three
    s_all = build_vulnerability_qualifier_sentence(
        actively_exploited=True, has_poc=True, no_patch=True
    )
    assert "chưa có bản vá từ nhà phát hành" in s_all
    assert "đã có mã khai thác được công bố" in s_all
    assert "đang được khai thác ngoài thực tế bởi tin tặc" in s_all

    # 2. PoC + Exploited
    s_poc_exp = build_vulnerability_qualifier_sentence(
        actively_exploited=True, has_poc=True, no_patch=False
    )
    assert "đã có mã khai thác được công bố" in s_poc_exp
    assert "đang được khai thác ngoài thực tế bởi tin tặc" in s_poc_exp
    assert "chưa có bản vá" not in s_poc_exp

    # 3. No patch + PoC
    s_np_poc = build_vulnerability_qualifier_sentence(
        actively_exploited=False, has_poc=True, no_patch=True
    )
    assert "chưa có bản vá từ nhà phát hành" in s_np_poc
    assert "đã có mã khai thác được công bố" in s_np_poc

    # 4. Exploited only
    s_exp = build_vulnerability_qualifier_sentence(actively_exploited=True)
    assert s_exp == "Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc."

    # 5. PoC only
    s_poc = build_vulnerability_qualifier_sentence(has_poc=True)
    assert s_poc == "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng."

    # 6. No patch only
    s_np = build_vulnerability_qualifier_sentence(no_patch=True)
    assert s_np == "Lỗ hổng hiện chưa có bản vá từ nhà phát hành."

    # 7. None
    assert build_vulnerability_qualifier_sentence() == ""


def test_iocs_processor_defanging() -> None:
    assert defang("192.168.1.1") == "192[.]168[.]1[.]1"
    assert defang("192[.]168[.]1[.]1") == "192[.]168[.]1[.]1"
    assert defang("evil.example.com") == "evil[.]example[.]com"
    assert refang("evil[.]example[.]com") == "evil.example.com"


def test_iocs_processor_extraction() -> None:
    text = """
    Found malware hash: d41d8cd98f00b204e9800998ecf8427e (MD5)
    SHA1: da39a3ee5e6b4b0d3255bfef95601890afd80709
    SHA256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
    C2 server: 45.131.66.106 and domain evil-tracker.top
    Ignored site: https://github.com/torvalds/linux
    """
    iocs = extract_iocs(text)
    assert "d41d8cd98f00b204e9800998ecf8427e" in iocs["md5"]
    assert "da39a3ee5e6b4b0d3255bfef95601890afd80709" in iocs["sha1"]
    assert "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" in iocs["sha256"]
    assert "45[.]131[.]66[.]106" in iocs["ips"]
    assert "evil-tracker[.]top" in iocs["domains"]
    # Verify ignored domains are not in IOCs
    assert not any("github" in d for d in iocs["domains"])


class _FakeHttpResponse:
    def __init__(self, html: str) -> None:
        self.status_code = 200
        self.headers = {"content-type": "text/html; charset=utf-8"}
        self.text = html
        self.content = html.encode("utf-8")

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 65536):
        yield self.content

    def close(self) -> None:
        return None


def test_scrape_article_uses_readable_content_not_first_unrelated_article() -> None:
    html = """
    <html><head><title>Fallback title</title></head><body>
      <article class="latest cf"><a href="/other">Related story</a></article>
      <article class="latest cf"><p>Another related story.</p></article>
      <main><div class="post-body">
        <h1>Actual security advisory</h1>
        <p>The vulnerable service accepts a crafted request from an unauthenticated network client.</p>
        <p>Read the <a href="/advisory">vendor advisory</a> for remediation details.</p>
      </div></main>
    </body></html>
    """
    with patch(
        "ui._lib.report_generator.web_scraper.requests.get",
        return_value=_FakeHttpResponse(html),
    ):
        article = scrape_article("https://example.com/advisory")

    assert article.error is None
    assert "crafted request" in article.raw_text
    assert "vendor advisory" in article.raw_text
    assert article.raw_text != ""


def test_image_download_rejects_oversized_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class OversizedImageResponse:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def iter_content(self, chunk_size: int = 65536):
            yield b"x" * 3_000_000
            yield b"x" * 3_000_000

        def close(self) -> None:
            return None

    monkeypatch.setattr(web_scraper, "_validate_public_url", lambda _url: None)
    monkeypatch.setattr(web_scraper.requests, "get", lambda *args, **kwargs: OversizedImageResponse())

    result = web_scraper._download_and_validate_image("https://example.com/photo.png", tmp_path)

    assert result is None
    assert list(tmp_path.iterdir()) == []


def test_scrape_article_rejects_private_url_before_fetching() -> None:
    with patch("ui._lib.report_generator.web_scraper.requests.get") as get:
        article = scrape_article("http://127.0.0.1:8501/")

    get.assert_not_called()
    assert article.error is not None
    assert article.raw_text == ""


def test_scrape_article_reports_empty_extraction() -> None:
    html = "<html><body><nav>Navigation only</nav></body></html>"
    with patch(
        "ui._lib.report_generator.web_scraper.requests.get",
        return_value=_FakeHttpResponse(html),
    ):
        article = scrape_article("https://example.com/empty")

    assert article.error is not None
    assert article.raw_text == ""


async def test_local_rule_drafting_adapter() -> None:
    adapter = LocalRuleDraftingAdapter()
    sample_text = """
    Critical RCE in Apache Tomcat CVE-2026-99999 with CVSS 9.8.
    An unauthenticated attacker can execute arbitrary code by sending crafted requests.
    """
    article = ScrapedArticle(
        url="https://example.com/advisory",
        title="Apache Tomcat Vulnerability",
        raw_text=sample_text,
        paragraphs=[sample_text.strip()],
    )

    vuln_data = await adapter.draft_vulnerability(
        article,
        severity=Severity.CRITICAL,
        qualifier_sentence="Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.",
        date_str="0509202601",
    )
    assert vuln_data.date_str == "0509202601"
    assert vuln_data.severity == Severity.CRITICAL
    assert len(vuln_data.cve_list) >= 1
    assert vuln_data.cve_list[0].cve_id == "CVE-2026-99999"
    assert vuln_data.cve_list[0].cvss == "9.8"

    mal_data = await adapter.draft_malware(
        article,
        severity=Severity.HIGH,
        date_str="0509202601",
    )
    assert mal_data.date_str == "0509202601"
    assert mal_data.severity == Severity.HIGH
    assert len(mal_data.analysis_paragraphs) >= 1


async def test_api_adapter_rejects_invalid_structured_output() -> None:
    adapter = ApiDraftingAdapter()
    article = ScrapedArticle(
        url="https://example.com/advisory",
        title="Advisory",
        raw_text="Non-empty Markdown source content.",
    )
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value={"title": "incomplete"})),
    ):
        with pytest.raises(RuntimeError, match="không đúng schema"):
            await adapter.draft_vulnerability(
                article,
                severity=Severity.CRITICAL,
                qualifier_sentence="",
                date_str="0709202601",
            )


async def test_api_adapter_uses_canonical_privilege_escalation_term() -> None:
    adapter = ApiDraftingAdapter()
    article = ScrapedArticle(
        url="https://example.com/advisory",
        title="Advisory",
        raw_text="Non-empty Markdown source content.",
    )
    payload = {
        "title": "Lỗ hổng nâng quyền trên sản phẩm",
        "products": "Sản phẩm",
        "summary": "Tin tặc nâng quyền thành công.",
        "cve_list": [
            {
                "cve_id": "CVE-2026-0001",
                "name": "nâng quyền",
                "product": "Sản phẩm",
                "cvss": "9.0",
                "detail_paragraphs": ["Chi tiết nâng quyền."],
                "attack_scenarios": ["Tin tặc nâng quyền."],
            }
        ],
        "conditions_list": [],
        "versions_list": [],
        "recommendations_list": [],
        "reference_urls": [],
    }
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=payload)),
    ):
        result = await adapter.draft_vulnerability(
            article,
            severity=Severity.CRITICAL,
            qualifier_sentence="",
            date_str="0709202601",
        )

    assert "nâng quyền" not in result.title
    assert "leo thang đặc quyền" in result.title
    assert "leo thang đặc quyền" in result.cve_list[0].name


async def test_api_adapter_composes_standard_vulnerability_summary() -> None:
    """Drafted reports always use the TT.ATTT summary sentence structure."""
    adapter = ApiDraftingAdapter()
    payload = {
        "title": "Lỗ hổng vượt qua xác thực",
        "products": "CheckPoint VPN",
        "summary": "Khai thác lỗ hổng thành công cho phép tin tặc không cần xác thực vượt qua cơ chế xác thực.",
        "cve_list": [],
        "conditions_list": [],
        "versions_list": [],
        "recommendations_list": [],
        "reference_urls": [],
    }
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=payload)),
    ):
        result = await adapter.draft_vulnerability(
            ScrapedArticle(url="https://example.com", title="CheckPoint", raw_text="Nguồn kỹ thuật."),
            severity=Severity.CRITICAL,
            qualifier_sentence="",
            date_str="0906202601",
        )

    assert result.summary == (
        "Khai thác lỗ hổng thành công, tin tặc không cần xác thực có thể "
        "vượt qua cơ chế xác thực trên hệ thống nạn nhân."
    )


async def test_api_adapter_keeps_later_source_in_multi_url_prompt() -> None:
    adapter = ApiDraftingAdapter()
    article = ScrapedArticle(
        url="https://vendor.example/CVE-2026-1001",
        title="September advisories",
        raw_text=("A" * 15_000) + "\n--- NGUỒN 2 ---\nCVE-2026-1002 detail",
    )
    payload = {
        "title": "September advisory",
        "products": "Product",
        "summary": "Summary",
        "cve_list": [],
        "conditions_list": [],
        "versions_list": [],
        "recommendations_list": [],
        "reference_urls": [],
    }
    captured: list[str] = []

    async def fake_run(prompt: str, profile_id: str = "mti") -> dict[str, object]:
        captured.append(prompt)
        return payload

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=fake_run),
    ):
        await adapter.draft_vulnerability(
            article,
            severity=Severity.CRITICAL,
            qualifier_sentence="",
            date_str="0709202601",
        )

    assert "CVE-2026-1002 detail" in captured[0]


def test_sanitize_filename() -> None:
    assert sanitize_filename('test/file:name*with?bad"chars|') == "test_file_name_with_bad_chars_"


def test_render_vulnerability_report() -> None:
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    assert template_path.is_file(), f"Template missing: {template_path}"

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_file = Path(tmp_dir) / "output_vuln.docx"
        data = VulnerabilityReportData(
            report_id="MTI-0509202601",
            date_str="ngày 05 tháng 09 năm 2026",
            title="lỗ hổng nâng quyền và thực thi mã từ xa trên Langflow",
            severity=Severity.CRITICAL,
            products="Langflow",
            summary="Khai thác lỗ hổng thành công cho phép tin tặc thực thi mã từ xa.",
            qualifier_sentence="Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.",
            cve_list=[
                CveItem(
                    cve_id="CVE-2026-33017",
                    name="nâng quyền và thực thi mã từ xa",
                    product="Langflow",
                    cvss="9.3",
                    detail_paragraphs=["Chi tiết kỹ thuật 1.", "Chi tiết kỹ thuật 2."],
                    attack_scenarios=["Bước 1: Khai thác.", "Bước 2: RCE."],
                )
            ],
            conditions_list=["Điều kiện 1: Có public flow."],
            versions_list=["Langflow từ 1.8.2 trở xuống."],
            recommendations_list=["Cập nhật lên 1.9.0 trở lên."],
            reference_urls=["https://nvd.nist.gov/vuln/detail/CVE-2026-33017"],
        )
        res = render_vulnerability_report(data, template_path, out_file)
        assert res.exists()
        assert res.stat().st_size > 10_000

        # Check that document contains expected texts
        doc = docx.Document(str(res))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "[MTI-0509202601]" in full_text
        assert "CVE-2026-33017" in full_text
        assert "Langflow" in full_text
        assert "Nghiêm trọng" in full_text
        assert "leo thang đặc quyền" in full_text
        assert "nâng quyền" not in full_text
        # Assert no leftover jinja tags
        assert "{{" not in full_text
        assert "{%" not in full_text

        rendered = {p.text: p for p in doc.paragraphs}
        assert _numbering(
            rendered["CVE-2026-33017: Lỗ hổng leo thang đặc quyền và thực thi mã từ xa trên Langflow"]
        ) == (
            "1",
            "0",
        )
        assert rendered["Chi tiết kỹ thuật 1."]._p.pPr.ind.get(qn("w:left")) == "924"

        empty_out = Path(tmp_dir) / "output_vuln_without_qualifier.docx"
        data.qualifier_sentence = ""
        render_vulnerability_report(data, template_path, empty_out)
        empty_doc = docx.Document(str(empty_out))
        assert "Lỗ hổng đã có mã khai thác được công bố trên không gian mạng." not in (
            "\n".join(p.text for p in empty_doc.paragraphs)
        )


def test_vulnerability_report_formats_cvss_and_version_groups() -> None:
    """A report preserves the red CVSS convention and nested version structure."""
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    with tempfile.TemporaryDirectory() as tmp_dir:
        output = Path(tmp_dir) / "versions.docx"
        render_vulnerability_report(
            VulnerabilityReportData(
                report_id="MTI-0906202601",
                date_str="ngày 09 tháng 06 năm 2026",
                title="lỗ hổng vượt qua xác thực trên CheckPoint VPN",
                severity=Severity.CRITICAL,
                products="CheckPoint VPN",
                summary=(
                    "Khai thác lỗ hổng thành công, tin tặc không cần xác thực có thể "
                    "vượt qua cơ chế xác thực trên hệ thống nạn nhân."
                ),
                qualifier_sentence="",
                cve_list=[CveItem(cve_id="CVE-2026-50751", name="vượt qua xác thực", product="CheckPoint VPN", cvss="9.3")],
                affected_versions=[
                    VersionGroup("Security Gateways", ["R82.10 Jumbo Hotfix Take 19 trở xuống", "R82 Jumbo Hotfix Take 103 trở xuống"]),
                    VersionGroup("Spark Firewalls", ["R80.20.X", "R81.10.X"]),
                ],
                fixed_versions=[VersionGroup("Security Gateways", ["Bản hotfix do Check Point công bố"])],
                conditions_list=[],
                versions_list=[],
                recommendations_list=[],
                reference_urls=[],
            ),
            template_path,
            output,
        )

        document = docx.Document(str(output))
        cvss = next(paragraph for paragraph in document.paragraphs if paragraph.text == "Điểm CVSS: 9.3")
        assert all(str(run.font.color.rgb) == "FF0000" for run in cvss.runs if run.text.strip())
        assert "Security Gateways:" in [paragraph.text for paragraph in document.paragraphs]
        assert "Bản hotfix do Check Point công bố" in [paragraph.text for paragraph in document.paragraphs]


def test_vulnerability_template_keeps_reference_list_format() -> None:
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    doc = docx.Document(str(template_path))

    paragraphs = {p.text: p for p in doc.paragraphs}
    summary = paragraphs[
        "TT.ATTT cảnh báo lỗ hổng mức {{ severity }} trên {{ products }}. {{ summary }}"
    ]
    assert summary.style.style_id == "NormalWeb"
    assert summary._p.pPr.ind.get(qn("w:firstLine")) == "567"
    assert paragraphs["{{ p }}"]._p.pPr.ind.get(qn("w:left")) == "924"
    cve = paragraphs["{{ cve.cve_id }}: Lỗ hổng {{ cve.name }} trên {{ cve.product }}"]
    assert _numbering(cve) == ("1", "0")
    cvss = paragraphs["Điểm CVSS: {{ cve.cvss }}"]
    assert _numbering(cvss) == ("1", "0")

    dynamic_lists = [
        p
        for p in doc.paragraphs
        if any(token in p.text for token in ("{{ c }}", "{{ v }}", "{{ r }}", "{{ s }}"))
    ]
    assert dynamic_lists
    assert all(_numbering(p) == ("1", "0") for p in dynamic_lists)
    assert all("•" not in p.text for p in dynamic_lists)


_PPR_SCHEMA_ORDER = (
    "pStyle",
    "keepNext",
    "keepLines",
    "pageBreakBefore",
    "framePr",
    "widowControl",
    "numPr",
    "suppressLineNumbers",
    "pBdr",
    "shd",
    "tabs",
    "suppressAutoHyphens",
    "kinsoku",
    "wordWrap",
    "overflowPunct",
    "topLinePunct",
    "autoSpaceDE",
    "autoSpaceDN",
    "bidi",
    "adjustRightInd",
    "snapToGrid",
    "spacing",
    "ind",
    "contextualSpacing",
    "mirrorIndents",
    "suppressOverlap",
    "jc",
    "textDirection",
    "textAlignment",
    "textboxTightWrap",
    "outlineLvl",
    "divId",
    "cnfStyle",
    "rPr",
    "sectPr",
    "pPrChange",
)
_PPR_TAG_RANK = {qn(f"w:{tag}"): idx for idx, tag in enumerate(_PPR_SCHEMA_ORDER)}


def _assert_ppr_schema_order(document: docx.document.Document) -> None:
    for paragraph in document.paragraphs:
        p_pr = paragraph._p.pPr
        if p_pr is None:
            continue
        ranks = [_PPR_TAG_RANK.get(child.tag, len(_PPR_SCHEMA_ORDER)) for child in p_pr]
        assert ranks == sorted(ranks), (
            f"Out-of-order <w:pPr> in {paragraph.text!r}: {[child.tag for child in p_pr]}"
        )


def test_vulnerability_template_xml_structure_consistency() -> None:
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    doc = docx.Document(str(template_path))

    _assert_ppr_schema_order(doc)
    for paragraph in doc.paragraphs:
        if paragraph.text.strip().startswith("{%p"):
            p_pr = paragraph._p.pPr
            assert p_pr is None or (p_pr.find(qn("w:numPr")) is None and p_pr.find(qn("w:pStyle")) is None)

    cvss = next(p for p in doc.paragraphs if p.text == "Điểm CVSS: {{ cve.cvss }}")
    assert all(run.bold and str(run.font.color.rgb) == "FF0000" for run in cvss.runs if run.text.strip())

    summary = next(p for p in doc.paragraphs if p.style.style_id == "NormalWeb")
    summary_sp = summary._p.pPr.find(qn("w:spacing"))
    assert summary_sp is not None
    assert summary_sp.get(qn("w:before")) == "0"
    assert summary_sp.get(qn("w:after")) == "0"
    assert summary_sp.get(qn("w:beforeAutospacing")) == "0"
    assert summary_sp.get(qn("w:afterAutospacing")) == "0"

    detail_hdr = next(p for p in doc.paragraphs if p.text == "Chi tiết lỗ hổng:")
    detail_sp = detail_hdr._p.pPr.find(qn("w:spacing"))
    assert detail_sp is not None
    assert detail_sp.get(qn("w:after")) == "0"

    lp_style_sp = doc.styles["List Paragraph"]._element.find(".//w:pPr/w:spacing", doc.styles._element.nsmap)
    assert lp_style_sp is not None
    assert lp_style_sp.get(qn("w:after")) == "0"


def test_rendered_vulnerability_report_matches_template_xml_structure() -> None:
    template_path = _TEMPLATES_DIR / "flaw_template.docx"
    with tempfile.TemporaryDirectory() as tmp_dir:
        full_out = Path(tmp_dir) / "full.docx"
        render_vulnerability_report(
            VulnerabilityReportData(
                report_id="MTI-3011202601",
                date_str="ngày 30 tháng 11 năm 2026",
                title="lỗ hổng thực thi mã từ xa trên Sản phẩm X",
                severity=Severity.CRITICAL,
                products="Sản phẩm X",
                summary="Khai thác lỗ hổng cho phép thực thi mã từ xa.",
                qualifier_sentence="Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.",
                cve_list=[
                    CveItem(
                        cve_id="CVE-2026-99999",
                        name="thực thi mã từ xa",
                        product="Sản phẩm X",
                        cvss="9.8",
                        detail_paragraphs=["Chi tiết 1."],
                        attack_scenarios=["Kịch bản 1."],
                    )
                ],
                conditions_list=["Điều kiện 1."],
                affected_versions=[VersionGroup("Sản phẩm X", ["<= 1.0"])],
                fixed_versions=[VersionGroup("Sản phẩm X", ["1.1"])],
                recommendations_list=["Cập nhật lên 1.1."],
                reference_urls=["https://example.com/advisory"],
            ),
            template_path,
            full_out,
        )
        full_doc = docx.Document(str(full_out))
        _assert_ppr_schema_order(full_doc)

        full_map = {p.text: p for p in full_doc.paragraphs}
        summary_p = full_map["TT.ATTT cảnh báo lỗ hổng mức Nghiêm trọng trên Sản phẩm X. Khai thác lỗ hổng cho phép thực thi mã từ xa."]
        assert summary_p.style.style_id == "NormalWeb"
        summary_sp = summary_p._p.pPr.find(qn("w:spacing"))
        assert summary_sp is not None
        assert summary_sp.get(qn("w:before")) == "0"
        assert summary_sp.get(qn("w:after")) == "0"
        assert summary_sp.get(qn("w:beforeAutospacing")) == "0"
        assert summary_sp.get(qn("w:afterAutospacing")) == "0"
        detail_sp = full_map["Chi tiết lỗ hổng:"]._p.pPr.find(qn("w:spacing"))
        assert detail_sp is not None
        assert detail_sp.get(qn("w:after")) == "0"

        assert "Phiên bản vá lỗi" not in full_map
        merged_lead = "Quản trị viên hệ thống thực hiện cập nhật Sản phẩm X lên phiên bản vá lỗi:"
        assert _numbering(full_map[merged_lead]) == ("1", "0")
        assert _numbering(full_map["1.1"]) == ("1", "1")

        ref_p = next(
            p for p in full_doc.paragraphs
            if any(el.text == "https://example.com/advisory" for el in p._p.findall(f".//{qn('w:t')}"))
        )
        assert _numbering(ref_p) == ("1", "1")
        hyperlink_el = ref_p._p.find(qn("w:hyperlink"))
        assert hyperlink_el is not None
        rid = hyperlink_el.get(qn("r:id"))
        assert rid is not None
        assert ref_p.part.rels[rid].target_ref == "https://example.com/advisory"
        rstyle = hyperlink_el.find(f".//{qn('w:rStyle')}")
        assert rstyle is not None and rstyle.get(qn("w:val")) == "Hyperlink"

        qual_p = full_map["Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc."]
        assert qual_p._p.pPr.ind.get(qn("w:firstLine")) == "567"
        assert all(str(run.font.color.rgb) == "FF0000" for run in qual_p.runs if run.text.strip())

        minimal_out = Path(tmp_dir) / "minimal.docx"
        render_vulnerability_report(
            VulnerabilityReportData(
                report_id="MTI-3011202602",
                date_str="ngày 30 tháng 11 năm 2026",
                title="lỗ hổng thực thi mã từ xa trên Sản phẩm X",
                severity=Severity.HIGH,
                products="Sản phẩm X",
                summary="Mô tả tóm tắt.",
                qualifier_sentence="",
                cve_list=[
                    CveItem(
                        cve_id="CVE-2026-99998",
                        name="thực thi mã từ xa",
                        product="Sản phẩm X",
                        cvss="7.5",
                        detail_paragraphs=["Chi tiết 1."],
                        attack_scenarios=[],
                    )
                ],
            ),
            template_path,
            minimal_out,
        )
        minimal_doc = docx.Document(str(minimal_out))
        _assert_ppr_schema_order(minimal_doc)
        minimal_texts = [p.text for p in minimal_doc.paragraphs]
        assert "Điều kiện khai thác" not in minimal_texts
        assert "Khuyến cáo thực hiện" not in minimal_texts
        assert "Tham khảo tại:" not in minimal_texts


def test_render_malware_report() -> None:
    template_path = _TEMPLATES_DIR / "malware_template.docx"
    assert template_path.is_file(), f"Template missing: {template_path}"

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_file = Path(tmp_dir) / "output_malware.docx"
        data = MalwareReportData(
            report_id="MTI-0509202601",
            date_str="ngày 05 tháng 09 năm 2026",
            name="chiến dịch phát tán mã độc JADEPUFFER",
            severity=Severity.HIGH,
            summary="Mã độc tấn công tống tiền tự động.",
            default_malware_sentence="Sau khi xâm nhập, mã độc thu thập dữ liệu nhạy cảm.",
            region="Toàn cầu",
            analysis_paragraphs=[
                "Đoạn văn phân tích thứ nhất.",
                "Đoạn văn phân tích thứ hai.",
            ],
            md5_list=["d41d8cd98f00b204e9800998ecf8427e"],
            sha1_list=["da39a3ee5e6b4b0d3255bfef95601890afd80709"],
            sha256_list=["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
            domains_list=["c2-malicious[.]org"],
            ips_list=["45[.]131[.]66[.]106"],
            recommendations="Khuyến cáo cách ly máy nhiễm.",
        )
        res = render_malware_report(data, template_path, out_file)
        assert res.exists()
        assert res.stat().st_size > 10_000

        doc = docx.Document(str(res))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "[MTI-0509202601]" in full_text
        assert "JADEPUFFER" in full_text
        assert "Cao" in full_text
        assert "45[.]131[.]66[.]106" in full_text
        assert "{{" not in full_text
        assert "{%" not in full_text



def test_drafting_adapter_registry() -> None:
    reg = DraftingAdapterRegistry()
    fake_adapter = LocalRuleDraftingAdapter()
    reg.register("custom", lambda: fake_adapter)

    assert "custom" in reg.available_names()
    assert reg.resolve("custom") is fake_adapter

    with pytest.raises(KeyError):
        reg.resolve("non_existent")


def test_resolve_drafting_adapter() -> None:
    # 1. Explicit adapter resolution
    local = resolve_drafting_adapter(profile_id="mti", adapter_name="local_rules")
    assert isinstance(local, LocalRuleDraftingAdapter)

    # 2. Configured resolution for mti profile (configured analyzer is api)
    mti_adapter = resolve_drafting_adapter(profile_id="mti")
    assert isinstance(mti_adapter, ApiDraftingAdapter)


@pytest.mark.asyncio
async def test_api_adapter_drafts_vulnerability() -> None:
    adapter = ApiDraftingAdapter()
    article = ScrapedArticle(
        url="https://example.com/cve-2026-33017",
        title="Flaw in Widget",
        raw_text="Tin tặc khai thác CVE-2026-33017 để thực thi mã từ xa. CVSS: 9.8.",
    )
    mock_payload = {
        "title": "lỗ hổng thực thi mã từ xa trên Widget",
        "products": "Widget Core",
        "summary": "Khai thác lỗ hổng thành công, tin tặc có thể thực thi mã tùy ý trên hệ thống nạn nhân.",
        "cve_list": [
            {
                "cve_id": "CVE-2026-33017",
                "name": "thực thi mã từ xa",
                "product": "Widget Core",
                "cvss": "9.8",
                "detail_paragraphs": ["Nguyên nhân gốc rễ là lỗi tràn bộ đệm heap."],
                "attack_scenarios": ["Bước 1: Gửi gói tin giả mạo đến cổng 8080."],
            }
        ],
        "conditions_list": ["Dịch vụ web đang mở."],
        "affected_versions": [{"product": "Widget Core", "versions": ["1.0", "1.1"]}],
        "fixed_versions": [{"product": "Widget Core", "versions": ["1.2"]}],
        "versions_list": [],
        "recommendations_list": ["Nâng cấp lên phiên bản 1.2."],
        "reference_urls": ["https://example.com/cve-2026-33017"],
    }

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=mock_payload)),
    ):
        result = await adapter.draft_vulnerability(
            article,
            severity=Severity.CRITICAL,
            qualifier_sentence="",
            date_str="0211202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert result.report_id == "MTI_0211202601"
    assert result.title == "lỗ hổng thực thi mã từ xa trên Widget"
    assert len(result.cve_list) == 1
    assert result.cve_list[0].cve_id == "CVE-2026-33017"
    assert result.cve_list[0].cvss == "9.8"
    assert "thực thi mã" in result.summary
    assert "https://nvd.nist.gov/vuln/detail/cve-2026-33017" in result.reference_urls


def test_normalize_affected_version_and_nvd_url_enrichment() -> None:
    assert _normalize_affected_version("< 13.29.0 (13.x)") == "Trước 13.29.0"
    assert _normalize_affected_version("<= 1.8.2 (1.x)") == "1.8.2 trở xuống"
    assert _normalize_affected_version("Từ 2.4.0 đến 2.4.2") == "Từ 2.4.0 đến 2.4.2"

    cves = [
        CveItem(cve_id="CVE-2026-114509", name="vượt qua xác thực", product="Laravel", cvss="9.2"),
        CveItem(cve_id="CVE-2026-XXXX", name="placeholder", product="Laravel", cvss="5.0"),
    ]
    enriched = _append_canonical_nvd_urls(["https://github.com/hakaioffsec/CVE-2026-114509-PoC"], cves)
    assert enriched == [
        "https://github.com/hakaioffsec/CVE-2026-114509-PoC",
        "https://nvd.nist.gov/vuln/detail/cve-2026-114509",
    ]
    no_dup = _append_canonical_nvd_urls(["https://nvd.nist.gov/vuln/detail/CVE-2026-114509"], cves)
    assert no_dup == ["https://nvd.nist.gov/vuln/detail/CVE-2026-114509"]


@pytest.mark.asyncio
async def test_api_adapter_drafts_malware() -> None:
    adapter = ApiDraftingAdapter()
    article = ScrapedArticle(
        url="https://example.com/malware-analysis",
        title="New Malware RedHook",
        raw_text="Phân tích mã độc RedHook liên quan đến C2 198.51.100.1 và MD5 44d88612fea8a8f36de82e1278abb02f.",
    )
    mock_payload = {
        "name": "chiến dịch mã độc RedHook",
        "summary": "Mã độc nhắm mục tiêu vào các tổ chức tài chính.",
        "region": "Việt Nam",
        "analysis_paragraphs": ["Mã độc lây nhiễm thông qua email lừa đảo chứa tệp đính kèm độc hại."],
        "recommendations": "Chặn IP C2 và cập nhật chữ ký EDR.",
    }

    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=mock_payload)),
    ):
        result = await adapter.draft_malware(
            article,
            severity=Severity.HIGH,
            date_str="0211202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert result.name == "chiến dịch mã độc RedHook"
    assert result.region == "Việt Nam"
    assert "44d88612fea8a8f36de82e1278abb02f" in result.md5_list


@pytest.mark.asyncio
async def test_api_run_api_invokes_correct_arguments() -> None:
    adapter = ApiDraftingAdapter(model="deepseek/deepseek-v4.1-flash")

    mock_resp = MagicMock()
    mock_resp.choices = [
        MagicMock(message=MagicMock(content='```json\n{"title": "Test Title", "products": "Test Product"}\n```'))
    ]

    with patch("openai.resources.chat.completions.AsyncCompletions.create", new=AsyncMock(return_value=mock_resp)) as mock_create:
        result = await adapter._run_api("Test Prompt", profile_id="mti")

    assert result == {"title": "Test Title", "products": "Test Product"}
    mock_create.assert_called_once()
    _args, kwargs = mock_create.call_args
    assert kwargs.get("model") == "deepseek/deepseek-v4.1-flash"
    assert kwargs.get("messages", [])[0]["content"] == "Test Prompt"


@pytest.mark.asyncio
async def test_api_run_api_fails_over_to_next_candidate() -> None:
    adapter = ApiDraftingAdapter()

    mock_success_resp = MagicMock()
    mock_success_resp.choices = [
        MagicMock(message=MagicMock(content='{"title": "Fallback Model Output"}'))
    ]

    calls: list[int] = []

    async def fake_create(*args: Any, **kwargs: Any) -> Any:
        if len(calls) == 0:
            calls.append(1)
            raise RuntimeError("Model 1 Server Error")
        return mock_success_resp

    with patch(
        "openai.resources.chat.completions.AsyncCompletions.create",
        new=fake_create,
    ):
        result = await adapter._run_api("Prompt for failover", profile_id="mti")

    assert result == {"title": "Fallback Model Output"}
    assert len(calls) == 1



def test_is_public_ip_filtering() -> None:
    # Valid public IPs
    assert is_public_ip("45.131.66.106") is True
    assert is_public_ip("185.220.101.5") is True

    # Test-Net documentation IPs (RFC 5737) are reserved
    assert is_public_ip("198.51.100.1") is False

    # Private RFC 1918 IPs
    assert is_public_ip("10.0.0.1") is False
    assert is_public_ip("172.16.0.1") is False
    assert is_public_ip("172.31.255.254") is False
    assert is_public_ip("192.168.1.1") is False

    # Special / Loopback / Invalid
    assert is_public_ip("127.0.0.1") is False
    assert is_public_ip("0.0.0.0") is False
    assert is_public_ip("224.0.0.1") is False
    assert is_public_ip("169.254.1.1") is False
    assert is_public_ip("invalid_ip") is False

    # Common resolvers
    assert is_public_ip("8.8.8.8") is False
    assert is_public_ip("1.1.1.1") is False
    assert is_public_ip("9.9.9.9") is False


def test_find_package_recursive() -> None:
    attrs = {
        "androguard": {
            "Package": "com.target.banking.fake",
            "activities": ["MainActivity"]
        },
        "names": ["sample.apk"]
    }
    assert find_package(attrs) == "com.target.banking.fake"

    nested_list = [{"info": {"packagename": "org.evil.dropper"}}]
    assert find_package(nested_list) == "org.evil.dropper"

    no_pkg = {"info": "clean"}
    assert find_package(no_pkg) is None


def test_enrich_iocs_with_virustotal_completes_hashes_and_finds_package() -> None:
    clear_vt_cache()
    raw_iocs = {
        "sha256": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
        "sha1": [],
        "md5": [],
        "domains": [],
        "ips": ["45.131.66.106"],
    }

    mock_file_response = {
        "data": {
            "attributes": {
                "md5": "d41d8cd98f00b204e9800998ecf8427e",
                "sha1": "da39a3ee5e6b4b0d3255bfef95601890afd80709",
                "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                "last_analysis_stats": {"malicious": 42},
                "androguard": {"PackageName": "com.fraud.bankapp"},
            }
        }
    }
    mock_ip_response = {
        "data": {
            "attributes": {
                "last_analysis_stats": {"malicious": 12}
            }
        }
    }

    class MockResp:
        def __init__(self, data, status_code=200):
            self._data = data
            self.status_code = status_code

        def json(self):
            return self._data

    def mock_get(url, *args, **kwargs):
        if "files" in url:
            return MockResp(mock_file_response)
        if "ip_addresses" in url:
            return MockResp(mock_ip_response)
        return MockResp({}, status_code=404)

    with patch("requests.Session.get", side_effect=mock_get):
        enriched, meta = enrich_iocs_with_virustotal(raw_iocs, api_key="test_api_key")

    assert "d41d8cd98f00b204e9800998ecf8427e" in enriched["md5"]
    assert "da39a3ee5e6b4b0d3255bfef95601890afd80709" in enriched["sha1"]
    assert "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" in enriched["sha256"]
    assert meta["vt_verified"] is True
    assert "com.fraud.bankapp" in meta["android_packages"]
    assert meta["vt_stats"]["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"]["malicious"] == 42
    assert meta["vt_stats"]["45.131.66.106"]["malicious"] == 12


def test_enrich_iocs_without_api_key_returns_gracefully() -> None:
    clear_vt_cache()
    raw_iocs = {
        "sha256": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
        "sha1": [],
        "md5": [],
        "domains": [],
        "ips": [],
    }
    with patch("ui._lib.report_generator.iocs_processor.get_vt_api_key", return_value=None):
        enriched, meta = enrich_iocs_with_virustotal(raw_iocs, api_key=None)

    assert enriched == raw_iocs
    assert meta["vt_verified"] is False


@pytest.mark.asyncio
async def test_local_adapter_draft_malware_enriches_android_package() -> None:
    clear_vt_cache()
    adapter = LocalRuleDraftingAdapter()
    article = ScrapedArticle(
        url="https://example.com/android-rat",
        title="Chiến dịch phát tán mã độc FakeToken trên hệ điều hành Android",
        raw_text="Phát hiện mã độc tấn công ngân hàng với mã băm e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.",
    )

    mock_enriched = {
        "sha256": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
        "sha1": ["da39a3ee5e6b4b0d3255bfef95601890afd80709"],
        "md5": ["d41d8cd98f00b204e9800998ecf8427e"],
        "domains": [],
        "ips": [],
    }
    mock_meta = {
        "vt_verified": True,
        "android_packages": ["com.faketoken.bankbot"],
        "vt_stats": {},
    }

    with patch(
        "ui._lib.report_generator.ai_adapters.enrich_iocs_with_virustotal",
        return_value=(mock_enriched, mock_meta),
    ):
        result = await adapter.draft_malware(
            article,
            severity=Severity.CRITICAL,
            date_str="0411202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert "d41d8cd98f00b204e9800998ecf8427e" in result.md5_list
    assert "da39a3ee5e6b4b0d3255bfef95601890afd80709" in result.sha1_list
    assert "com.faketoken.bankbot" in result.package_names_list
    assert result.is_android_malware is True
    assert all("Qua tra soát dữ liệu trên hệ thống VirusTotal" not in p for p in result.analysis_paragraphs)


def test_drafting_adapter_inheritance_and_protocol_conformance() -> None:
    assert issubclass(LocalRuleDraftingAdapter, BaseDraftingAdapter)
    assert issubclass(BaseAiDraftingAdapter, BaseDraftingAdapter)
    assert issubclass(ApiDraftingAdapter, BaseAiDraftingAdapter)

    for cls in (
        LocalRuleDraftingAdapter,
        ApiDraftingAdapter,
    ):
        inst = cls()
        assert isinstance(inst, BaseDraftingAdapter)
        assert hasattr(inst, "is_available")
        assert hasattr(inst, "draft_vulnerability")
        assert hasattr(inst, "draft_malware")


@pytest.mark.asyncio
async def test_malware_auto_image_assignment_and_no_bullet_rendering(tmp_path: Path) -> None:
    from PIL import Image as PillowImage

    img1_path = tmp_path / "attack_chain.png"
    img2_path = tmp_path / "adaptix_c2.png"
    PillowImage.new("RGB", (400, 240), color=(20, 40, 80)).save(img1_path)
    PillowImage.new("RGB", (400, 240), color=(80, 20, 40)).save(img2_path)

    article = ScrapedArticle(
        url="https://example.com/k0t-campaign",
        title="k0t campaign",
        raw_text="Chiến dịch khai thác thiết bị biên mạng và triển khai khung chỉ huy AdaptixC2.",
        images=[
            ExtractedImage(
                url="https://example.com/attack_chain.png",
                local_path=str(img1_path),
                alt_text="Attack chain overview Fortinet FortiGate FOFA",
                width=400,
                height=240,
            ),
            ExtractedImage(
                url="https://example.com/adaptix_c2.png",
                local_path=str(img2_path),
                alt_text="AdaptixC2 framework beacon MeshCentral",
                width=400,
                height=240,
            ),
        ],
    )

    adapter = ApiDraftingAdapter()
    mock_payload = {
        "name": "chiến dịch khai thác lỗ hổng trên các thiết bị mạng của nhóm tin tặc k0t",
        "summary": "Sau khi chiếm quyền truy cập ban đầu, nhóm tin tặc chiếm quyền kiểm soát miền Active Directory.",
        "region": "Toàn cầu",
        "analysis_paragraphs": [
            "Nhóm tin tặc sử dụng FOFA để dò quét các thiết bị biên mạng Fortinet FortiGate tồn tại lỗ hổng.",
            "Sau khi xâm nhập, tin tặc thu thập thông tin xác thực từ LSASS và SAM.",
            "Nhóm tin tặc triển khai khung chỉ huy và điều khiển (C2) AdaptixC2 cùng tác tử MeshCentral để duy trì kết nối.",
        ],
        "recommendations": "",
    }
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=mock_payload)),
    ):
        drafted = await adapter.draft_malware(
            article,
            severity=Severity.CRITICAL,
            date_str="1310202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert drafted.image_assignments == {0: str(img1_path), 2: str(img2_path)}
    assert "(C2)" not in drafted.analysis_paragraphs[2]

    out_docx = tmp_path / "k0t_out.docx"
    render_malware_report(drafted, _TEMPLATES_DIR / "malware_template.docx", out_docx)
    rendered = docx.Document(str(out_docx))

    drawing_paras = [p for p in rendered.paragraphs if p._p.xpath(".//*[local-name()='drawing']")]
    assert len(drawing_paras) == 2
    for dp in drawing_paras:
        assert _numbering(dp) is None
        assert dp._p.pPr.ind.get(qn("w:left")) == "927"

    summary_para_text = rendered.paragraphs[2].text
    assert summary_para_text.count("Sau khi") == 1
    full_text = "\n".join(p.text for p in rendered.paragraphs)
    assert "MD5:" not in full_text



# --- Nguồn dự phòng đọc-trang (r.jina.ai) cho bước extract URL -----------------

_READER_MARKDOWN = (
    "An Android fraud toolkit designed to impersonate 182 banks across 56 countries "
    "and 38 crypto platforms has been uncovered, revealing a commercial malware "
    "ecosystem with remote phone takeover and AI-assisted financial fraud.\n\n"
    "## What the RAT can do\n\n"
    "The builder renames, repacks and signs each customer build, so package names "
    "differ from one buyer to the next while the Flying Eagle class names survive.\n"
)


def _reader_payload(title: str, url: str, body: str) -> str:
    return f"```\nTitle: {title}\n\nURL Source: {url}\n\nPublished Time: 2026-11-26T15:01:16Z\n\nMarkdown Content:\n{body}```"


class _FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.status_code = status_code
        self.headers = {"content-type": "text/html; charset=utf-8"}
        self.text = text
        self.content = text.encode("utf-8")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise web_scraper.requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 65536):
        yield self.content

    def close(self) -> None:
        return None


def test_scrape_article_falls_back_to_reader_when_site_blocks_bots(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://www.cloudsek.com/blog/example"
    challenge = (
        "<html><head><title>Just a moment...</title></head><body>"
        "<h1>Performing security verification</h1></body></html>"
    )
    calls: list[str] = []

    def fake_get(target: str, **_kwargs: object) -> _FakeResponse:
        calls.append(target)
        if target == url:
            return _FakeResponse(challenge, status_code=403)
        assert target.startswith("https://r.jina.ai/https://www.cloudsek.com/blog/example")
        return _FakeResponse(_reader_payload("Godfather Tech", url, _READER_MARKDOWN))

    monkeypatch.setattr(web_scraper, "_validate_public_url", lambda _url: None)
    monkeypatch.setattr(web_scraper.requests, "get", fake_get)
    monkeypatch.delenv(web_scraper.READER_FALLBACK_ENV, raising=False)

    article = scrape_article(url, cache_dir=tmp_path)

    assert article.error is None
    assert article.fetched_via == "reader"
    assert article.title == "Godfather Tech"
    assert "182 banks" in article.raw_text
    assert article.url == url
    assert len(calls) == 2, calls


def test_scrape_article_falls_back_when_extraction_is_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://example.com/empty"
    html = "<html><body><nav>Navigation only</nav></body></html>"
    responses = iter([_FakeResponse(html), _FakeResponse(_reader_payload("", url, _READER_MARKDOWN))])
    monkeypatch.setattr(web_scraper, "_validate_public_url", lambda _url: None)
    monkeypatch.setattr(web_scraper.requests, "get", lambda *_a, **_k: next(responses))

    article = scrape_article(url, cache_dir=tmp_path)

    assert article.error is None
    assert article.fetched_via == "reader"
    # không có header Title: -> lấy heading đầu tiên của markdown
    assert article.title == "What the RAT can do" or article.title.startswith("An Android fraud toolkit")


def test_scrape_article_reader_fallback_can_be_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://example.com/blocked"
    monkeypatch.setenv(web_scraper.READER_FALLBACK_ENV, "0")
    monkeypatch.setattr(web_scraper, "_validate_public_url", lambda _url: None)
    monkeypatch.setattr(
        web_scraper.requests, "get", lambda *_a, **_k: _FakeResponse("Forbidden", status_code=403)
    )

    article = scrape_article(url, cache_dir=tmp_path)

    assert article.error is not None
    assert article.raw_text == ""
    assert article.fetched_via == "direct"


def test_scrape_article_reader_failure_keeps_both_reasons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://example.com/blocked"

    def fake_get(target: str, **_kwargs: object) -> _FakeResponse:
        if target == url:
            return _FakeResponse("Forbidden", status_code=403)
        return _FakeResponse(
            _reader_payload("Error", url, "Warning: Target URL returned error 403: Forbidden")
        )

    monkeypatch.setattr(web_scraper, "_validate_public_url", lambda _url: None)
    monkeypatch.setattr(web_scraper.requests, "get", fake_get)

    article = scrape_article(url, cache_dir=tmp_path)

    assert article.error is not None
    assert "nguồn dự phòng" in article.error
    assert article.raw_text == ""


def test_reader_fallback_still_rejects_private_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(web_scraper.READER_FALLBACK_ENV, raising=False)
    with patch("ui._lib.report_generator.web_scraper.requests.get") as get:
        article = scrape_article("http://127.0.0.1:8501/?tab=reports")

    get.assert_not_called()
    assert article.error is not None


def test_parse_reader_payload_handles_header_and_fences() -> None:
    payload = (
        "```\nTitle: Báo cáo thử\n\nURL Source: https://example.com/post\n\n"
        "Published Time: 2026-11-26T15:01:16Z\n\nMarkdown Content:\n# Tiêu đề\n\nNội dung bài.\n```"
    )

    title, url, body = web_scraper.parse_reader_payload(payload, "https://fallback.example")

    assert title == "Báo cáo thử"
    assert url == "https://example.com/post"
    assert body.startswith("# Tiêu đề")
    assert "```" not in body


def test_reader_endpoint_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(web_scraper.READER_BASE_ENV, "https://reader.internal/{url}")
    assert (
        web_scraper._reader_endpoint("https://example.com/a") == "https://reader.internal/https://example.com/a"
    )

    monkeypatch.delenv(web_scraper.READER_BASE_ENV)
    assert web_scraper._reader_endpoint("https://example.com/a") == "https://r.jina.ai/https://example.com/a"


def test_assign_images_supports_up_to_10_without_forcing_unmatched(tmp_path: Path) -> None:
    from PIL import Image as PillowImage

    images: list[ExtractedImage] = []
    for idx in range(12):
        img_path = tmp_path / f"tech_{idx}.png"
        PillowImage.new("RGB", (400, 240), color=(15 * idx, 70, 130)).save(img_path, format="PNG")
        alt = f"Overlay screen flow {idx}" if idx < 8 else f"Decorative spacer {idx}"
        images.append(
            ExtractedImage(
                url=f"https://example.com/tech_{idx}.png",
                local_path=str(img_path),
                alt_text=alt,
                width=400,
                height=240,
            )
        )

    paragraphs = [f"Đoạn phân tích kỹ thuật số {i} về cơ chế vận hành mã độc." for i in range(12)]
    raw_hints = {str(i): i for i in range(8)}

    assigned = _assign_images_to_paragraphs(images, paragraphs, raw_assignments=raw_hints)
    assert len(assigned) == 8
    for i in range(8):
        assert assigned[i] == str(tmp_path / f"tech_{i}.png")


@pytest.mark.asyncio
async def test_draft_malware_keeps_45k_text_and_25_images(tmp_path: Path) -> None:
    from PIL import Image as PillowImage

    images: list[ExtractedImage] = []
    for idx in range(15):
        img_path = tmp_path / f"cap_{idx}.png"
        PillowImage.new("RGB", (300, 200), color=(10 + idx, 50, 100)).save(img_path, format="PNG")
        images.append(
            ExtractedImage(
                url=f"https://example.com/cap_{idx}.png",
                local_path=str(img_path),
                alt_text=f"Overlay OTP flow {idx}",
                width=300,
                height=200,
            )
        )

    long_text = ("A" * 26000) + "\n\nLATE_OVERLAY_OTP_SECTION_MARKER\n\n" + ("B" * 2000)
    article = ScrapedArticle(
        url="https://example.com/godfather",
        title="Godfather Tech Analysis",
        raw_text=long_text,
        paragraphs=[long_text],
        images=images,
    )

    captured_prompts: list[str] = []

    async def fake_execute(prompt_input: str, *, profile_id: str = "mti") -> dict[str, Any]:
        captured_prompts.append(prompt_input)
        return {
            "name": "chiến dịch phát tán mã độc Godfather Tech",
            "summary": "Sau khi xâm nhập vào hệ thống nạn nhân, mã độc giả mạo giao diện đánh cắp OTP.",
            "region": "Toàn cầu",
            "analysis_paragraphs": [f"Đoạn {i} mô tả kỹ thuật overlay và đánh cắp OTP." for i in range(12)],
            "image_assignments": {str(i): i for i in range(10)},
            "recommendations": "",
        }

    adapter = ApiDraftingAdapter()
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", side_effect=fake_execute),
    ):
        drafted = await adapter.draft_malware(
            article,
            severity=Severity.CRITICAL,
            date_str="0212202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert len(captured_prompts) == 1
    assert "LATE_OVERLAY_OTP_SECTION_MARKER" in captured_prompts[0]
    assert "[Ảnh 14]: Overlay OTP flow 14" in captured_prompts[0]
    assert len(drafted.image_assignments) == 10


@pytest.mark.asyncio
async def test_api_run_api_skips_sparse_extract_model_for_report_drafting() -> None:
    from types import SimpleNamespace

    sparse_model = SimpleNamespace(
        id="qwen35-2b-xmti-v3-ft",
        enabled=True,
        temperature=0.0,
        max_tokens=512,
        reasoning_effort=None,
        prompt_profile="mbi_finetuned_sparse",
        stages=("extract",),
    )
    report_model = SimpleNamespace(
        id="mistral/mistral-medium-latest",
        enabled=True,
        temperature=0.1,
        max_tokens=8192,
        reasoning_effort=None,
        prompt_profile="",
        stages=(),
    )
    fake_cfg = SimpleNamespace(
        base_url="https://api.example.com/v1",
        api_key="test-key",
        models=[sparse_model, report_model],
    )

    called_models: list[tuple[str, int]] = []

    class FakeWrapper:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def chat_completion(self, *, model: str, max_tokens: int, **_kwargs: object) -> tuple[str, dict]:
            called_models.append((model, max_tokens))
            return '{"name": "test"}', {}

    adapter = ApiDraftingAdapter()
    with (
        patch("mbi.adapters.analysis.openai_client.load_openai_config", return_value=fake_cfg),
        patch("mbi.adapters.analysis.openai_client._resolve_base_url", return_value=fake_cfg.base_url),
        patch("mbi.adapters.analysis.openai_client.OpenAIClientWrapper", FakeWrapper),
    ):
        result = await adapter._run_api("draft prompt", profile_id="x-mti-news")

    assert result == {"name": "test"}
    assert called_models == [("mistral/mistral-medium-latest", 8192)]


def test_extract_android_packages_excludes_packages_from_domains() -> None:
    text = (
        "Android.MagicAd spreads via malicious APK apps on Google Play and GetApps.\n"
        "Package name: com.onetower.defense.idle\n"
        "Also spotted com.power.cleanup.pro communicating with c2.badactor[.]xyz and 45.131.66.106.\n"
        "Ignore android.permission.SYSTEM_ALERT_WINDOW and androidx.core.app."
    )
    pkgs = extract_android_packages(text)
    iocs = extract_iocs(text)

    assert "com.onetower.defense.idle" in pkgs
    assert "com.power.cleanup.pro" in pkgs
    assert all(not p.startswith(("android.", "androidx.")) for p in pkgs)
    assert "c2[.]badactor[.]xyz" in iocs["domains"]
    assert "com[.]power[.]cleanup[.]pro" not in iocs["domains"]
    assert "45[.]131[.]66[.]106" in iocs["ips"]


def test_vt_deduplicates_hashes_and_discovers_communicating_android_packages() -> None:
    clear_vt_cache()
    sha256_known = "a" * 64
    md5_known = "b" * 32
    sha1_known = "c" * 40
    comm_apk_sha256 = "d" * 64
    comm_clean_sha256 = "e" * 64
    called_urls: list[str] = []

    class MockResp:
        def __init__(self, data: dict[str, Any], status_code: int = 200) -> None:
            self._data = data
            self.status_code = status_code

        def json(self) -> dict[str, Any]:
            return self._data

    def mock_get(url: str, *_args: object, **_kwargs: object) -> MockResp:
        called_urls.append(url)
        if url.endswith(f"/files/{sha256_known}"):
            return MockResp({
                "data": {
                    "id": sha256_known,
                    "attributes": {
                        "md5": md5_known,
                        "sha1": sha1_known,
                        "sha256": sha256_known,
                        "last_analysis_stats": {"malicious": 18},
                        "androguard": {"Package": "com.seed.banker"},
                    },
                }
            })
        if "/ip_addresses/45.131.66.106/communicating_files" in url:
            return MockResp({"data": [{"id": comm_apk_sha256}, {"id": comm_clean_sha256}]})
        if "/ip_addresses/45.131.66.106" in url:
            return MockResp({"data": {"attributes": {"last_analysis_stats": {"malicious": 5}}}})
        if url.endswith(f"/files/{comm_apk_sha256}"):
            return MockResp({
                "data": {
                    "id": comm_apk_sha256,
                    "attributes": {
                        "md5": "f" * 32,
                        "sha1": "1" * 40,
                        "sha256": comm_apk_sha256,
                        "type_description": "Android",
                        "last_analysis_stats": {"malicious": 9},
                        "apk": {"package_name": "com.comm.spyware"},
                    },
                }
            })
        if url.endswith(f"/files/{comm_clean_sha256}"):
            return MockResp({
                "data": {
                    "id": comm_clean_sha256,
                    "attributes": {
                        "md5": "2" * 32,
                        "sha1": "3" * 40,
                        "sha256": comm_clean_sha256,
                        "last_analysis_stats": {"malicious": 0},
                        "apk": {"package_name": "com.benign.sdk"},
                    },
                }
            })
        return MockResp({}, status_code=404)

    raw_iocs = {
        "sha256": [sha256_known],
        "sha1": [],
        "md5": [md5_known],
        "domains": [],
        "ips": ["45[.]131[.]66[.]106"],
    }
    with patch("requests.Session.get", side_effect=mock_get):
        enriched, meta = enrich_iocs_with_virustotal(raw_iocs, api_key="test-key", is_android=True)

    file_lookups_for_known = [u for u in called_urls if u.endswith((f"/files/{sha256_known}", f"/files/{md5_known}"))]
    assert len(file_lookups_for_known) == 1
    assert "com.seed.banker" in meta["android_packages"]
    assert "com.comm.spyware" in meta["android_packages"]
    assert "com.benign.sdk" in meta["clean_android_packages"]
    assert "com.benign.sdk" not in meta["android_packages"]
    assert comm_apk_sha256 in enriched["sha256"]
    assert "f" * 32 in enriched["md5"]


def test_render_malware_report_enforces_android_package_name_field(tmp_path: Path) -> None:
    template_path = _TEMPLATES_DIR / "malware_template.docx"

    android_with_pkgs = MalwareReportData(
        report_id="MTI-0212202601",
        date_str="02/12/2026",
        name="mã độc Android.MagicAd",
        severity=Severity.HIGH,
        summary="Mã độc nhắm vào thiết bị Android.",
        analysis_paragraphs=["Phân tích kỹ thuật."],
        package_names_list=["com.onetower.defense.idle", "com.funbees.pighub"],
        is_android_malware=True,
    )
    out_with_pkgs = tmp_path / "android_with_pkgs.docx"
    render_malware_report(android_with_pkgs, template_path, out_with_pkgs)
    texts_with = [p.text.strip() for p in docx.Document(str(out_with_pkgs)).paragraphs if p.text.strip()]
    assert "Package name:" in texts_with
    assert "com.onetower.defense.idle" in texts_with
    assert "com.funbees.pighub" in texts_with

    android_missing_pkgs = MalwareReportData(
        report_id="MTI-0212202602",
        date_str="02/12/2026",
        name="mã độc Android.NoPkg",
        severity=Severity.HIGH,
        summary="Mẫu APK tấn công người dùng Android.",
        analysis_paragraphs=["Phân tích Android accessibility service."],
        package_names_list=[],
        is_android_malware=True,
    )
    out_missing_pkgs = tmp_path / "android_missing_pkgs.docx"
    render_malware_report(android_missing_pkgs, template_path, out_missing_pkgs)
    texts_missing = [p.text.strip() for p in docx.Document(str(out_missing_pkgs)).paragraphs if p.text.strip()]
    assert "Package name:" in texts_missing
    assert ANDROID_PACKAGE_FALLBACK in texts_missing

    windows_malware = MalwareReportData(
        report_id="MTI-0212202603",
        date_str="02/12/2026",
        name="mã độc tống tiền LockBit Windows",
        severity=Severity.CRITICAL,
        summary="Mã độc nhắm vào máy chủ Windows Enterprise.",
        analysis_paragraphs=["Phân tích hành vi mã hóa SMB share."],
        md5_list=["d41d8cd98f00b204e9800998ecf8427e"],
    )
    out_windows = tmp_path / "windows_malware.docx"
    render_malware_report(windows_malware, template_path, out_windows)
    texts_windows = [p.text.strip() for p in docx.Document(str(out_windows)).paragraphs if p.text.strip()]
    assert "Package name:" not in texts_windows


def test_api_vt_lookup_endpoint_returns_enriched_hashes_and_packages() -> None:
    from starlette.testclient import TestClient

    from api.app import app

    clear_vt_cache()
    mocked = {
        "md5_list": ["d41d8cd98f00b204e9800998ecf8427e"],
        "sha1_list": ["da39a3ee5e6b4b0d3255bfef95601890afd80709"],
        "sha256_list": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
        "domains_list": [],
        "ips_list": ["45[.]131[.]66[.]106"],
        "package_names_list": ["com.example.androidbot"],
        "clean_package_names": [],
        "is_android_malware": True,
        "vt_meta": {"vt_verified": True},
    }
    client = TestClient(app)
    with patch("api.routes.reports.lookup_iocs_virustotal", return_value=mocked):
        resp = client.post(
            "/api/reports/vt-lookup",
            json={
                "sha256_list": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
                "ips_list": ["45.131.66.106"],
                "is_android": True,
            },
        )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["package_names_list"] == ["com.example.androidbot"]
    assert payload["is_android_malware"] is True
    assert "d41d8cd98f00b204e9800998ecf8427e" in payload["md5_list"]


def test_advisory_resolver_drops_wildcard_versions_and_none_mitigations() -> None:
    from ui._lib.report_generator.advisory_resolver import (
        HydratedCve,
        ResolvedAdvisoryBundle,
        _extract_versions_from_cna,
        build_vendor_patch_spec,
    )

    vendor, aff_groups, fix_groups = _extract_versions_from_cna([
        {
            "vendor": "F5",
            "product": "BIG-IP",
            "versions": [
                {"version": "21.1.0", "lessThan": "*", "status": "affected"},
                {"version": "17.5.0", "lessThan": "17.5.1.9", "status": "affected"},
            ],
        }
    ])
    assert vendor == "F5"
    assert any("17.5.1.9" in v for v in aff_groups[0]["versions"])
    assert not any("đến trước *" in v for v in aff_groups[0]["versions"])
    assert fix_groups[0]["versions"] == ["17.5.1.9 trở lên"]

    bundle = ResolvedAdvisoryBundle(
        vendor="F5",
        advisory_name="bản vá bảo mật BIG-IP",
        publish_date_iso="2026-11-18",
        publish_date_vi="18/11/2026",
        cves=[
            HydratedCve(
                cve_id="CVE-2026-123637",
                title_en="BIG-IP APM flaw",
                cvss_version="CVSSv4.0",
                cvss_score=9.3,
                severity_en="CRITICAL",
                severity_vi="Nghiêm trọng",
                vendor="F5",
                products=["BIG-IP"],
                affected_products=aff_groups,
                fixed_products=[{"product": "BIG-IP", "versions": ["* trở lên"]}],
                mitigations_en=["None", "N/A"],
            )
        ],
        selected_detailed_ids=["CVE-2026-123637"],
    )
    spec = build_vendor_patch_spec(bundle, report_code="MTI-TEST", drafted={"advisory_name": "bản vá bảo mật BIG-IP"})
    assert spec["advisory_name"].startswith("B")
    rec = spec["detailed_cves"][0]["recommendations"]
    assert rec["fixed_products"] == []
    assert rec["mitigations"] == []


def test_vendor_patch_docx_sets_table_cant_split_and_header_repeat(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET
    import zipfile

    from ui._lib.report_generator.vendor_patch_docx import render_vendor_patch_report

    out = tmp_path / "f5_patch.docx"
    spec = {
        "title": "[MTI-TEST] Thông tin về các bản vá lỗi bảo mật F5 tháng 11/2026",
        "advisory_name": "Bản vá bảo mật BIG-IP",
        "vendor": "F5",
        "publish_date": "18/11/2026",
        "total_cves": 1,
        "summary_categories": ["1 lỗ hổng Remote Code Execution"],
        "summary_callouts": [],
        "detailed_cves": [
            {
                "cve_id": "CVE-2026-123637",
                "title": "Lỗ hổng thực thi mã từ xa trên BIG-IP APM",
                "cvss_version": "CVSSv4.0",
                "cvss_score": "9.3",
                "impact": "Tin tặc có thể thực thi mã từ xa.",
                "description_paragraphs": ["Chi tiết lỗi."],
                "conditions": ["Hệ thống dùng BIG-IP bị ảnh hưởng."],
                "affected_products": [{"product": "BIG-IP", "versions": ["Từ 21.1.0 đến trước 21.1.0.2"]}],
                "recommendations": {
                    "lead_line": "Cập nhật phiên bản vá:",
                    "fixed_products": [{"product": "BIG-IP", "versions": ["21.1.0.2 trở lên"]}],
                    "extra_actions": [],
                    "mitigations": [],
                },
                "references": ["https://my.f5.com/manage/s/article/K000163937"],
            }
        ],
        "table_heading": "Danh sách tổng hợp 1 lỗ hổng của F5:",
        "table_rows": [["BIG-IP", {"text": "CVE-2026-123637", "url": "https://cve.org"}, "RCE", "Nghiêm trọng (9.3)"]],
    }
    render_vendor_patch_report(spec, _TEMPLATES_DIR / "mti_patch_template.docx", out)
    with zipfile.ZipFile(out, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    rows = root.findall(".//w:tbl/w:tr", ns)
    assert len(rows) == 2
    assert rows[0].find("./w:trPr/w:tblHeader", ns) is not None
    assert rows[0].find("./w:trPr/w:cantSplit", ns) is not None
    assert rows[1].find("./w:trPr/w:cantSplit", ns) is not None


def test_extract_iocs_ignores_reference_vendor_and_cdn_domains() -> None:
    text = (
        "Reference: https://www.lookout.com/threat-intelligence/article/gravityrat-spyware\n"
        "See https://en.wikipedia.org/wiki/Meterpreter and images.contentstack.io/banner.png\n"
        "Also CDN https://cdn.prod.website-files.com/abc.png\n"
        "Actual C2: web[.]dropdeckx[.]com and dc.cathaypacifice.com"
    )
    iocs = extract_iocs(text)
    assert iocs["domains"] == ["dc[.]cathaypacifice[.]com", "web[.]dropdeckx[.]com"]


@pytest.mark.asyncio
async def test_api_adapter_malware_iocs_are_independent_of_llm_output() -> None:
    clear_vt_cache()
    article = ScrapedArticle(
        url="https://example.com/android-sample",
        title="Chiến dịch mã độc Android mới",
        raw_text=(
            "Ứng dụng giả mạo Android APK sử dụng Package name: com.real.malwareapp "
            "và kết nối tới c2.evilactor[.]net."
        ),
    )
    adapter = ApiDraftingAdapter()
    mock_payload = {
        "name": "mã độc Android giả mạo",
        "summary": "Mã độc đánh cắp dữ liệu.",
        "region": "Toàn cầu",
        "analysis_paragraphs": ["Tin tặc lừa người dùng cài APK độc hại."],
        "recommendations": "",
        "is_android_malware": False,
        "package_names": ["com.hallucinated.fake"],
    }
    mock_enriched = {
        "sha256": [],
        "sha1": [],
        "md5": [],
        "domains": ["c2[.]evilactor[.]net"],
        "ips": [],
    }
    mock_meta = {
        "vt_verified": True,
        "android_packages": ["com.vt.resolvedapp"],
        "clean_android_packages": [],
        "is_android_detected": True,
        "vt_stats": {},
    }
    with (
        patch.object(adapter, "is_available", return_value=True),
        patch.object(adapter, "_execute_prompt", new=AsyncMock(return_value=mock_payload)),
        patch(
            "ui._lib.report_generator.ai_adapters.enrich_iocs_with_virustotal",
            return_value=(mock_enriched, mock_meta),
        ),
    ):
        result = await adapter.draft_malware(
            article,
            severity=Severity.HIGH,
            date_str="0212202601",
            report_prefix="MTI",
            profile_id="mti",
        )

    assert "com.hallucinated.fake" not in result.package_names_list
    assert result.package_names_list == ["com.real.malwareapp", "com.vt.resolvedapp"]
    assert result.is_android_malware is True
    assert all("Qua tra soát dữ liệu trên hệ thống VirusTotal" not in p for p in result.analysis_paragraphs)


def test_scraper_prunes_non_content_and_low_variance_images(tmp_path: Path) -> None:
    import io

    from PIL import Image as PillowImage

    solid_buf = io.BytesIO()
    PillowImage.new("RGB", (300, 200), color=(240, 244, 248)).save(solid_buf, format="PNG")
    solid_bytes = solid_buf.getvalue()

    tech_buf = io.BytesIO()
    tech_im = PillowImage.new("RGB", (300, 200), color=(255, 255, 255))
    for x in range(0, 150):
        for y in range(0, 100):
            tech_im.putpixel((x, y), (10, 20, 40))
    tech_im.save(tech_buf, format="PNG")
    tech_bytes = tech_buf.getvalue()

    class _StreamResp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload
            self.status_code = 200
            self.headers = {"content-length": str(len(payload))}

        def raise_for_status(self) -> None:
            return None

        def iter_content(self, chunk_size: int = 65536):
            yield self._payload

        def close(self) -> None:
            return None

    html = """
    <html><body>
      <main>
        <section class="threats_hero-post_section">
          <img class="threats_home_gradient" src="https://cdn.example.com/gradient.png" />
          <img src="https://cdn.example.com/hero-cover.png" alt="Cover" />
        </section>
        <div class="text-rich-text w-richtext">
          <p>Technical analysis of Android GravityRAT payload behavior and C2 protocol.</p>
          <figure><img src="https://cdn.example.com/tech-screenshot.png" alt="Portal screenshot" /></figure>
          <figure><img src="https://cdn.example.com/solid-bg.png" alt="Plain canvas" /></figure>
        </div>
        <div class="hero_blog_author_list">
          <img class="hero_blog_author_image" src="https://cdn.example.com/author-face.png" />
        </div>
        <div class="cta_high-value_layout">
          <img src="https://cdn.example.com/banner-cta.png" alt="Download report" />
        </div>
      </main>
    </body></html>
    """
    downloaded_urls: list[str] = []

    def mock_get(url: str, *_args: object, **_kwargs: object) -> _StreamResp:
        downloaded_urls.append(url)
        if "solid-bg" in url:
            return _StreamResp(solid_bytes)
        return _StreamResp(tech_bytes)

    cache_dir = tmp_path / "img_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    with (
        patch("ui._lib.report_generator.web_scraper._validate_public_url", return_value=None),
        patch("ui._lib.report_generator.web_scraper.requests.get", side_effect=mock_get),
    ):
        article = web_scraper._article_from_html(
            "https://vendor.example.com/post",
            html,
            cache_dir,
        )

    assert len(article.images) == 1
    assert article.images[0].url == "https://cdn.example.com/tech-screenshot.png"
    assert "https://cdn.example.com/author-face.png" not in downloaded_urls
    assert "https://cdn.example.com/hero-cover.png" not in downloaded_urls
    assert "https://cdn.example.com/banner-cta.png" not in downloaded_urls


def test_visible_text_drops_link_targets_and_keeps_author_iocs() -> None:
    """IOC chỉ lấy từ chữ tác giả viết; nav/related/CDN nằm ở đích link nên biến mất."""
    markdown = "\n".join(
        [
            "[Threat Research](https://www.vendor.example/research) | [Careers](https://careers.vendor.example/jobs)",
            "![logo](https://cdn.vendor.example/wp-content/logo.png)",
            "",
            "The implant beacons to hxxps://update[.]evil-cdn[.]top/gate.php and resolves",
            "evil-c2[.]xyz as fallback. Sample SHA256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "",
            "Related: [BleepingComputer](https://www.bleepingcomputer.com/news/x/)",
            "Sources: https://www.virustotal.com/gui/file/abc",
        ]
    )
    visible = web_scraper._visible_text(markdown)
    assert "vendor.example/research" not in visible
    assert "careers.vendor.example" not in visible
    assert "cdn.vendor.example" not in visible
    assert "bleepingcomputer.com" not in visible
    iocs = extract_iocs(visible)
    assert "evil-c2[.]xyz" in iocs["domains"]
    assert "update[.]evil-cdn[.]top" in iocs["domains"]
    assert "careers[.]vendor[.]example" not in iocs["domains"]
    assert "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" in iocs["sha256"]


def test_article_from_html_keeps_source_url_and_no_navigation_domains(tmp_path: Path) -> None:
    html = """
    <html><body>
      <nav><a href="https://www.vendor.example/products">Products</a>
           <a href="https://careers.vendor.example/jobs">Careers</a></nav>
      <article>
        <h1>Implant analysis</h1>
        <p>The implant beacons to hxxps://update[.]evil-cdn[.]top/gate.php every five minutes,
           and falls back to evil-c2[.]xyz when the primary host is sinkholed.</p>
        <p>Operators published the sample as
           <a href="https://www.vendor.example/report.pdf">technical report</a>; the loader
           drops a second stage from 45[.]131[.]66[.]106.</p>
      </article>
      <footer><a href="https://www.vendor.example/legal">Legal</a></footer>
    </body></html>
    """
    url = "https://www.vendor.example/post/implant"
    article = web_scraper._article_from_html(url, html, tmp_path)
    assert article.source_url == url
    assert "careers.vendor.example" not in article.raw_text
    assert "vendor.example/legal" not in article.raw_text
    iocs = extract_iocs(article.raw_text)
    assert "evil-c2[.]xyz" in iocs["domains"]
    assert "45[.]131[.]66[.]106" in iocs["ips"]


def test_malware_iocs_drop_reader_wrapped_source_site() -> None:
    """Khi bài đọc qua reader, `url` là địa chỉ reader; phải so cùng-site bằng source_url."""
    article = ScrapedArticle(
        url="https://r.jina.ai/https://www.vendor.example/post",
        source_url="https://www.vendor.example/post",
        title="t",
        raw_text="Beacon to www.vendor.example and evil-c2[.]xyz.",
    )
    iocs, _packages, _android, _vt = _resolve_malware_iocs_and_packages(article)
    assert "evil-c2[.]xyz" in iocs["domains"]
    assert "www[.]vendor[.]example" not in iocs["domains"]


def test_extract_iocs_skips_url_query_hex_cidr_and_groupib_portal() -> None:
    sample = (
        "Group-IB attributes this to CyberSuperMan "
        "(https://tap.group-ib.com/ta/last-threats?section=common&is_published=1"
        "&threat=a2173cfbbed0326213fe15a8c8308efed1fc19dc&ta=f33266ded982363220a0359109361fa4f85e48f2). "
        "Subnet 182[.]16[.]82[.]0/24 hosted attacker console 182[.]16[.]82[.]158 "
        "and payload sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 "
        "(see https://www.virustotal.com/gui/file/0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef)."
    )
    iocs = extract_iocs(sample)
    assert iocs["sha1"] == []
    assert iocs["domains"] == []
    assert iocs["ips"] == ["182[.]16[.]82[.]158"]
    assert "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" in iocs["sha256"]
    assert "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef" in iocs["sha256"]
