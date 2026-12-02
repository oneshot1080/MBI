"""Renderer .docx cho báo cáo bản vá lỗ hổng đa hãng theo chuẩn Patch Tuesday MTI."""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
HYPERLINK_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"

W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"

_NS_MAP = {
    "w": W_NS,
    "r": R_NS,
    "wpc": "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
    "cx": "http://schemas.microsoft.com/office/drawing/2014/chartex",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "o": "urn:schemas-microsoft-com:office:office",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "v": "urn:schemas-microsoft-com:vml",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "w10": "urn:schemas-microsoft-com:office:word",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "w15": "http://schemas.microsoft.com/office/word/2012/wordml",
    "wpg": "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
    "wpi": "http://schemas.microsoft.com/office/word/2010/wordprocessingInk",
    "wne": "http://schemas.microsoft.com/office/word/2006/wordml",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
}
for _prefix, _uri in _NS_MAP.items():
    ET.register_namespace(_prefix, _uri)


def sanitize_patch_style_text(text: str) -> str:
    """Chuẩn hóa dấu câu theo quy tắc báo cáo Patch Tuesday: bỏ ';', '—', '–'."""
    cleaned = str(text or "")
    cleaned = cleaned.replace("—", " - ").replace("–", " - ")
    cleaned = cleaned.replace(";", ",")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def _sanitize_list_of_strings(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [sanitize_patch_style_text(str(item)) for item in values if str(item or "").strip()]


def _sanitize_product_groups(groups: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if not isinstance(groups, list):
        return result
    for group in groups:
        if not isinstance(group, dict):
            continue
        result.append(
            {
                "product": sanitize_patch_style_text(str(group.get("product") or "")),
                "versions": _sanitize_list_of_strings(group.get("versions")),
            }
        )
    return result


def _sanitize_detailed_cve(cve: dict[str, Any]) -> dict[str, Any]:
    rec = cve.get("recommendations") if isinstance(cve.get("recommendations"), dict) else {}
    raw_refs = cve.get("references") if isinstance(cve.get("references"), list) else []
    return {
        "cve_id": str(cve.get("cve_id") or "").strip(),
        "title": sanitize_patch_style_text(str(cve.get("title") or "")),
        "cvss_version": sanitize_patch_style_text(str(cve.get("cvss_version") or "CVSSv3.1")),
        "cvss_score": sanitize_patch_style_text(str(cve.get("cvss_score") or "N/A")),
        "impact": sanitize_patch_style_text(str(cve.get("impact") or "")),
        "description_paragraphs": _sanitize_list_of_strings(cve.get("description_paragraphs")),
        "conditions": _sanitize_list_of_strings(cve.get("conditions")),
        "affected_products": _sanitize_product_groups(cve.get("affected_products")),
        "recommendations": {
            "lead_line": sanitize_patch_style_text(
                str(rec.get("lead_line") or "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:")
            ),
            "fixed_products": _sanitize_product_groups(rec.get("fixed_products")),
            "extra_actions": _sanitize_list_of_strings(rec.get("extra_actions")),
            "mitigations": _sanitize_list_of_strings(rec.get("mitigations")),
        },
        # Giữ nguyên URL để không làm hỏng các link chứa '--' hoặc ';'
        "references": [str(u).strip() for u in raw_refs if isinstance(u, str) and u.strip()],
    }


def _sanitize_table_row(row: Any) -> list[Any]:
    if not isinstance(row, (list, tuple)):
        return []
    out: list[Any] = []
    for cell in row:
        if isinstance(cell, dict):
            out.append(
                {
                    "text": sanitize_patch_style_text(str(cell.get("text") or "")),
                    "url": str(cell.get("url") or "").strip(),
                }
            )
        else:
            out.append(sanitize_patch_style_text(str(cell or "")))
    return out


def sanitize_patch_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Chuẩn hóa toàn bộ trường văn bản trong spec mà vẫn giữ nguyên vẹn URL."""
    detailed = [
        _sanitize_detailed_cve(item)
        for item in (spec.get("detailed_cves") or [])
        if isinstance(item, dict)
    ]
    rows = [_sanitize_table_row(r) for r in (spec.get("table_rows") or [])]
    out = dict(spec)
    out.update(
        {
            "title": sanitize_patch_style_text(str(spec.get("title") or "")),
            "advisory_name": sanitize_patch_style_text(str(spec.get("advisory_name") or "")),
            "vendor": sanitize_patch_style_text(str(spec.get("vendor") or "")),
            "publish_date": sanitize_patch_style_text(str(spec.get("publish_date") or "")),
            "total_cves": int(spec.get("total_cves") or len(rows) or len(detailed)),
            "categories": _sanitize_list_of_strings(spec.get("categories")),
            "callouts": _sanitize_list_of_strings(spec.get("callouts")),
            "detailed_cves": detailed,
            "table_heading": sanitize_patch_style_text(str(spec.get("table_heading") or "")),
            "table_headers": _sanitize_list_of_strings(
                spec.get("table_headers") or ["Sản phẩm", "CVE ID", "Lỗ hổng", "Mức độ"]
            ),
            "table_rows": rows,
        }
    )
    return out


def _ensure_keep_next(p: ET.Element) -> ET.Element:
    ppr = p.find(f"{W}pPr")
    if ppr is None:
        ppr = ET.Element(f"{W}pPr")
        p.insert(0, ppr)
    if ppr.find(f"{W}keepNext") is None:
        ET.SubElement(ppr, f"{W}keepNext")
    return p


def _set_para_single_text(p_proto: ET.Element, text: str) -> ET.Element:
    p = copy.deepcopy(p_proto)
    first_r = p.find(f"{W}r")
    rpr = (
        copy.deepcopy(first_r.find(f"{W}rPr"))
        if first_r is not None and first_r.find(f"{W}rPr") is not None
        else None
    )
    for child in list(p):
        if child.tag != f"{W}pPr":
            p.remove(child)
    r = ET.SubElement(p, f"{W}r")
    if rpr is not None:
        r.append(rpr)
    t = ET.SubElement(r, f"{W}t")
    t.set(f"{{{XML_NS}}}space", "preserve")
    t.text = text
    return p


def _set_bullet_indent(
    p: ET.Element,
    num_id: int,
    left_twips: int,
    hanging_twips: int = 360,
) -> ET.Element:
    ppr = p.find(f"{W}pPr")
    if ppr is None:
        ppr = ET.Element(f"{W}pPr")
        p.insert(0, ppr)
    numpr = ppr.find(f"{W}numPr")
    if numpr is None:
        numpr = ET.SubElement(ppr, f"{W}numPr")
    ilvl = numpr.find(f"{W}ilvl")
    if ilvl is None:
        ilvl = ET.SubElement(numpr, f"{W}ilvl")
    ilvl.set(f"{W}val", "0")
    nid = numpr.find(f"{W}numId")
    if nid is None:
        nid = ET.SubElement(numpr, f"{W}numId")
    nid.set(f"{W}val", str(num_id))

    ind = ppr.find(f"{W}ind")
    if ind is None:
        ind = ET.SubElement(ppr, f"{W}ind")
    ind.attrib.clear()
    ind.set(f"{W}left", str(left_twips))
    ind.set(f"{W}hanging", str(hanging_twips))
    return p


def _make_run(
    text: str,
    *,
    bold: bool = False,
    color: str | None = None,
    size_half_pt: int = 24,
    font: str = "Times New Roman",
    underline: bool = False,
) -> ET.Element:
    r = ET.Element(f"{W}r")
    rpr = ET.SubElement(r, f"{W}rPr")
    rfonts = ET.SubElement(rpr, f"{W}rFonts")
    rfonts.set(f"{W}ascii", font)
    rfonts.set(f"{W}hAnsi", font)
    rfonts.set(f"{W}cs", font)
    if bold:
        ET.SubElement(rpr, f"{W}b")
        ET.SubElement(rpr, f"{W}bCs")
    if color:
        c = ET.SubElement(rpr, f"{W}color")
        c.set(f"{W}val", color)
    if underline:
        u = ET.SubElement(rpr, f"{W}u")
        u.set(f"{W}val", "single")
    sz = ET.SubElement(rpr, f"{W}sz")
    sz.set(f"{W}val", str(size_half_pt))
    szcs = ET.SubElement(rpr, f"{W}szCs")
    szcs.set(f"{W}val", str(size_half_pt))
    t = ET.SubElement(r, f"{W}t")
    t.set(f"{{{XML_NS}}}space", "preserve")
    t.text = text
    return r


def _build_intro_paragraph(p_proto: ET.Element, spec: dict[str, Any]) -> ET.Element:
    p = copy.deepcopy(p_proto)
    for child in list(p):
        if child.tag != f"{W}pPr":
            p.remove(child)

    advisory_name = spec["advisory_name"]
    vendor = spec["vendor"]
    pub_date = spec["publish_date"]
    total_cves = str(spec["total_cves"])

    p.append(_make_run("TT.ATTT", color="00B0F0"))
    p.append(_make_run(" thông tin về các bản vá lỗi - "))
    p.append(_make_run(advisory_name, bold=True))
    p.append(_make_run(f" từ hãng {vendor} công bố {pub_date}, "))
    p.append(_make_run(total_cves, bold=True, color="FF0000"))
    p.append(_make_run(f" lỗ hổng của {vendor} được liệt kê trong danh sách này. Số lượng lỗ hổng của các nhóm như sau:"))
    return p


def _build_cvss_paragraph(p_proto: ET.Element, label: str, score: str) -> ET.Element:
    p = copy.deepcopy(p_proto)
    for child in list(p):
        if child.tag != f"{W}pPr":
            p.remove(child)
    p.append(_make_run(f"Điểm {label}: ", bold=True))
    p.append(_make_run(str(score), bold=True, color="FF0000"))
    return p


def _build_hyperlink_paragraph(p_proto: ET.Element, url: str, rel_id: str) -> ET.Element:
    p = copy.deepcopy(p_proto)
    for child in list(p):
        if child.tag != f"{W}pPr":
            p.remove(child)
    hl = ET.SubElement(p, f"{W}hyperlink")
    hl.set(f"{R}id", rel_id)
    hl.append(_make_run(url, color="0563C1", underline=True))
    return p


def _severity_color(text: str) -> str | None:
    low = text.strip().lower()
    if low.startswith(("nghiêm trọng", "critical")):
        return "C00000"
    if low.startswith(("cao", "high", "important")):
        return "FF0000"
    if low.startswith(("trung bình", "thấp", "medium", "moderate", "low")):
        return "00B0F0"
    return None


def _set_cell_text(
    tc: ET.Element,
    val: Any,
    add_hyperlink_rel: Callable[[str], str] | None = None,
    is_severity_col: bool = False,
) -> None:
    p = tc.find(f"{W}p")
    if p is None:
        p = ET.SubElement(tc, f"{W}p")
    first_r = p.find(f"{W}r")
    rpr = (
        copy.deepcopy(first_r.find(f"{W}rPr"))
        if first_r is not None and first_r.find(f"{W}rPr") is not None
        else None
    )
    for child in list(p):
        if child.tag != f"{W}pPr":
            p.remove(child)
    if isinstance(val, dict) and val.get("url") and add_hyperlink_rel is not None:
        rid = add_hyperlink_rel(str(val["url"]))
        hl = ET.SubElement(p, f"{W}hyperlink")
        hl.set(f"{R}id", rid)
        hl.append(_make_run(str(val["text"]), color="0563C1", underline=True))
        return

    text = str(val["text"] if isinstance(val, dict) else val)
    sev_color = _severity_color(text) if is_severity_col else None
    if sev_color is not None:
        p.append(_make_run(text, bold=True, color=sev_color))
        return

    r = ET.SubElement(p, f"{W}r")
    if rpr is not None:
        r.append(rpr)
    t = ET.SubElement(r, f"{W}t")
    t.set(f"{{{XML_NS}}}space", "preserve")
    t.text = text


def _build_proto_map(body: ET.Element) -> dict[str, ET.Element]:
    children = list(body)
    sect_pr = body.find(f"{W}sectPr")
    return {
        "title": children[0],
        "h_summary": children[1],
        "intro": children[2],
        "cat_bullet": children[3],
        "callout": children[4],
        "h_desc": children[5],
        "cve_title": children[6],
        "h_analysis": children[7],
        "cvss": children[8],
        "impact": children[9],
        "tech_desc": children[10],
        "h_cond": children[11],
        "cond_item": children[12],
        "h_affected": children[13],
        "affected_item": children[14],
        "h_rec": children[15],
        "rec_item": children[16],
        "h_ref": children[17],
        "ref_item": children[18],
        "blank": children[19],
        "table_heading": children[20],
        "table": children[21],
        "sectPr": sect_pr if sect_pr is not None else children[-1],
    }


def _append_summary_section(out_elements: list[ET.Element], proto: dict[str, ET.Element], spec: dict[str, Any]) -> None:
    out_elements.append(_set_para_single_text(proto["title"], spec["title"]))
    out_elements.append(copy.deepcopy(proto["h_summary"]))
    out_elements.append(_build_intro_paragraph(proto["intro"], spec))
    for cat in spec.get("categories", []):
        out_elements.append(_set_para_single_text(proto["cat_bullet"], cat))
    for note in spec.get("callouts", []):
        out_elements.append(_set_para_single_text(proto["callout"], note))
    out_elements.append(copy.deepcopy(proto["h_desc"]))


def _append_recommendations_block(
    out_elements: list[ET.Element],
    proto: dict[str, ET.Element],
    rec: dict[str, Any],
) -> None:
    out_elements.append(copy.deepcopy(proto["h_rec"]))
    fixed_products = rec.get("fixed_products", [])
    if fixed_products:
        lead = rec.get("lead_line", "Quản trị viên hệ thống thực hiện cập nhật lên các phiên bản khắc phục sau:")
        p_lead = _set_para_single_text(proto["rec_item"], lead)
        _set_bullet_indent(p_lead, num_id=2, left_twips=1080, hanging_twips=360)
        out_elements.append(p_lead)
        for prod in fixed_products:
            p_prod = _set_para_single_text(proto["rec_item"], f"{prod['product']}:")
            _set_bullet_indent(p_prod, num_id=5, left_twips=1440, hanging_twips=360)
            out_elements.append(p_prod)
            for ver in prod.get("versions", []):
                p_ver = _set_para_single_text(proto["rec_item"], ver)
                _set_bullet_indent(p_ver, num_id=15, left_twips=1843, hanging_twips=360)
                out_elements.append(p_ver)
    for extra in rec.get("extra_actions", []):
        p_ext = _set_para_single_text(proto["rec_item"], extra)
        _set_bullet_indent(p_ext, num_id=2, left_twips=1080, hanging_twips=360)
        out_elements.append(p_ext)
    mitigations = rec.get("mitigations", [])
    if mitigations:
        p_mh = _set_para_single_text(proto["rec_item"], "Biện pháp giảm thiểu tạm thời:")
        _set_bullet_indent(p_mh, num_id=2, left_twips=1080, hanging_twips=360)
        out_elements.append(p_mh)
        for mit in mitigations:
            p_m = _set_para_single_text(proto["rec_item"], mit)
            _set_bullet_indent(p_m, num_id=5, left_twips=1440, hanging_twips=360)
            out_elements.append(p_m)


def _append_detailed_cve(
    out_elements: list[ET.Element],
    proto: dict[str, ET.Element],
    cve: dict[str, Any],
    add_hyperlink_rel: Callable[[str], str],
) -> None:
    out_elements.append(_set_para_single_text(proto["cve_title"], f"{cve['cve_id']}: {cve['title']}"))
    out_elements.append(copy.deepcopy(proto["h_analysis"]))
    out_elements.append(
        _build_cvss_paragraph(proto["cvss"], cve.get("cvss_version", "CVSSv3.1"), cve["cvss_score"])
    )
    out_elements.append(_set_para_single_text(proto["impact"], f"Khai thác lỗ hổng thành công: {cve['impact']}"))
    for para_text in cve.get("description_paragraphs", []):
        out_elements.append(_set_para_single_text(proto["tech_desc"], para_text))

    conditions = cve.get("conditions", [])
    if conditions:
        out_elements.append(copy.deepcopy(proto["h_cond"]))
        for cond in conditions:
            out_elements.append(_set_para_single_text(proto["cond_item"], cond))

    out_elements.append(copy.deepcopy(proto["h_affected"]))
    for prod in cve.get("affected_products", []):
        p_prod = _set_para_single_text(proto["affected_item"], f"{prod['product']} các phiên bản:")
        _set_bullet_indent(p_prod, num_id=2, left_twips=1080, hanging_twips=360)
        out_elements.append(p_prod)
        for ver in prod.get("versions", []):
            p_ver = _set_para_single_text(proto["affected_item"], ver)
            _set_bullet_indent(p_ver, num_id=4, left_twips=1440, hanging_twips=360)
            out_elements.append(p_ver)

    _append_recommendations_block(out_elements, proto, cve.get("recommendations", {}))

    refs = cve.get("references", [])
    if refs:
        out_elements.append(_ensure_keep_next(copy.deepcopy(proto["h_ref"])))
        for url in refs:
            rid = add_hyperlink_rel(url)
            out_elements.append(_build_hyperlink_paragraph(proto["ref_item"], url, rid))

    out_elements.append(copy.deepcopy(proto["blank"]))


def _ensure_tr_pr_flag(tr: ET.Element, tag: str) -> None:
    tr_pr = tr.find(f"{W}trPr")
    if tr_pr is None:
        tr_pr = ET.Element(f"{W}trPr")
        tr.insert(0, tr_pr)
    if tr_pr.find(tag) is None:
        tr_pr.append(ET.Element(tag))


def _append_summary_table(
    out_elements: list[ET.Element],
    proto: dict[str, ET.Element],
    spec: dict[str, Any],
    add_hyperlink_rel: Callable[[str], str],
) -> None:
    out_elements.append(_ensure_keep_next(_set_para_single_text(proto["table_heading"], spec["table_heading"])))

    tbl = copy.deepcopy(proto["table"])
    rows = tbl.findall(f"{W}tr")
    header_row = rows[0]
    data_row_proto = rows[1]

    _ensure_tr_pr_flag(header_row, f"{W}tblHeader")
    _ensure_tr_pr_flag(header_row, f"{W}cantSplit")

    headers = spec.get("table_headers", ["Sản phẩm", "CVE ID", "Lỗ hổng", "Mức độ"])
    for tc, h_text in zip(header_row.findall(f"{W}tc"), headers):
        _set_cell_text(tc, h_text)

    sev_col_idx = len(headers) - 1
    tbl.remove(data_row_proto)
    for row_vals in spec.get("table_rows", []):
        tr = copy.deepcopy(data_row_proto)
        _ensure_tr_pr_flag(tr, f"{W}cantSplit")
        for col_idx, (tc, val) in enumerate(zip(tr.findall(f"{W}tc"), row_vals)):
            _set_cell_text(tc, val, add_hyperlink_rel=add_hyperlink_rel, is_severity_col=(col_idx == sev_col_idx))
        tbl.append(tr)

    out_elements.append(tbl)


def render_vendor_patch_report(
    spec: dict[str, Any],
    template_path: Path,
    output_path: Path,
) -> Path:
    """Render báo cáo bản vá đa hãng theo chuẩn Patch Tuesday từ mti_patch_template.docx."""
    clean_spec = sanitize_patch_spec(spec)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(template_path, "r") as zin:
        doc_root = ET.fromstring(zin.read("word/document.xml"))
        rels_root = ET.fromstring(zin.read("word/_rels/document.xml.rels"))

        max_rid = 0
        for rel in rels_root:
            rid = rel.attrib.get("Id", "")
            m = re.match(r"rId(\d+)$", rid)
            if m:
                max_rid = max(max_rid, int(m.group(1)))

        def add_hyperlink_rel(url: str) -> str:
            nonlocal max_rid
            max_rid += 1
            rid = f"rId{max_rid}"
            el = ET.SubElement(rels_root, f"{{{REL_NS}}}Relationship")
            el.set("Id", rid)
            el.set("Type", HYPERLINK_TYPE)
            el.set("Target", url)
            el.set("TargetMode", "External")
            return rid

        body = doc_root.find(f"{W}body")
        if body is None:
            raise ValueError("Template DOCX thiếu phần tử w:body")

        proto = _build_proto_map(body)
        out_elements: list[ET.Element] = []
        _append_summary_section(out_elements, proto, clean_spec)

        for cve in clean_spec.get("detailed_cves", []):
            _append_detailed_cve(out_elements, proto, cve, add_hyperlink_rel)

        _append_summary_table(out_elements, proto, clean_spec, add_hyperlink_rel)
        out_elements.append(proto["sectPr"])

        for ch in list(body):
            body.remove(ch)
        for el in out_elements:
            body.append(el)

        new_doc_bytes = ET.tostring(doc_root, encoding="utf-8", xml_declaration=True)
        ET.register_namespace("", REL_NS)
        new_rels_bytes = ET.tostring(rels_root, encoding="utf-8", xml_declaration=True)

        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == "word/document.xml":
                    zout.writestr(item, new_doc_bytes)
                elif item.filename == "word/_rels/document.xml.rels":
                    zout.writestr(item, new_rels_bytes)
                else:
                    zout.writestr(item, zin.read(item.filename))

    return output_path
