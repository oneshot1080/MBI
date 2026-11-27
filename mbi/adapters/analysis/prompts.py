"""Dynamic prompt resolution and rendering for analysis stages."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

CRITERIA_LABELS: dict[str, str] = {
    "catalogs": "Danh mục áp dụng",
    "custom_terms": "Từ khóa bổ sung",
    "vendor": "Nhà cung cấp cụ thể",
    "cvss_min": "Điểm CVSS tối thiểu",
}


def _get_attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def format_rule_entry(rule: Any, catalogs: Mapping[str, Any] | None = None) -> str:
    """Format a single rule into clear, structured markdown for LLM prompt context."""
    rule_id = _get_attr(rule, "id")
    if not rule_id:
        return ""
    priority = _get_attr(rule, "priority", "standard")
    description = _get_attr(rule, "description", "")
    criteria = _get_attr(rule, "criteria", {}) or {}
    admission = _get_attr(rule, "admission", {}) or {}
    dedup = _get_attr(rule, "dedup", {}) or {}
    attention = _get_attr(rule, "attention", "standard")
    exclusive = _get_attr(rule, "exclusive", False)

    tags = [f"Mức độ: `{priority}`"]
    if attention and attention != "standard":
        tags.append(f"Attention: `{attention}`")
    if exclusive:
        tags.append("Exclusive: True")

    lines = [f"- **`{rule_id}`** ({', '.join(tags)}):"]
    if description:
        lines.append(f"  - **Mô tả**: {description}")

    if admission and isinstance(admission, Mapping):
        adm_parts = []
        for key, vals in admission.items():
            if isinstance(vals, (list, tuple)):
                formatted_vals = ", ".join(repr(v) for v in vals)
                adm_parts.append(f"`{key}` phải thuộc [{formatted_vals}]")
            else:
                adm_parts.append(f"`{key}` = {vals!r}")
        if adm_parts:
            lines.append(f"  - **Điều kiện tiếp nhận (admission)**: {'; '.join(adm_parts)}")

    if criteria and isinstance(criteria, Mapping):
        for crit_key, crit_val in criteria.items():
            if not crit_val or crit_key == "requires_explicit_source_evidence":
                continue
            label = CRITERIA_LABELS.get(crit_key, crit_key.replace("_", " ").capitalize())
            if isinstance(crit_val, (list, tuple)):
                rendered_val = ", ".join(str(v) for v in crit_val)
            else:
                rendered_val = str(crit_val)
            lines.append(f"  - **{label}**: {rendered_val}")

        if criteria.get("requires_explicit_source_evidence"):
            lines.append("  - **Yêu cầu bằng chứng**: Phải có bằng chứng trực tiếp nêu rõ trong tin nhắn nguồn, tuyệt đối không suy đoán.")

    if dedup:
        ident_fields = _get_attr(dedup, "identity_fields", []) or []
        key_groups = _get_attr(dedup, "identity_key_groups", []) or []
        if key_groups and len(key_groups) > 1:
            groups_str = " HOẶC ".join(
                f"[{' + '.join(f'`{f}`' for f in grp)}]" for grp in key_groups
            )
            lines.append(
                f"  - **Trường định danh (identity_by_rule)**: Chỉ cần đủ 1 trong các nhóm định danh theo thứ tự ưu tiên: "
                f"{groups_str} vào `identity_by_rule['{rule_id}']`."
            )
            flat_fields = {f for grp in key_groups for f in grp}
            if "advisory_id" in flat_fields:
                lines.append(
                    f"    + `advisory_id`: CHỈ điền mã advisory/bulletin hãng tường minh (ví dụ `APSB26-10`, `FG-IR-26-01`, `PAN-SA-2026-001`, `cisco-sa-...`, `VMSA-...`), "
                    f"KHÔNG dùng mã `CVE-*` thuần để kích hoạt quy tắc advisory."
                )
            if "release_cycle" in flat_fields:
                lines.append(
                    "    + `release_cycle`: Điền theo định dạng `<vendor>:<cycle-name>:YYYY-MM` cho bản vá định kỳ (ví dụ `microsoft:patch-tuesday:2026-11`, `google:chrome:2026-11`) "
                    "HOẶC `<product>:<version>` cho đợt phát hành bảo mật gộp nhiều lỗ hổng theo phiên bản (ví dụ `wordpress:7.1.5`, `ruby:4.0.10`, `php:8.5.13`; nếu phát hành cùng lúc nhiều nhánh, chọn phiên bản chính/cao nhất)."
                )
        elif ident_fields:
            if "release_cycle" in ident_fields:
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Bắt buộc trích xuất "
                    f"`identity_by_rule['{rule_id}'].release_cycle` theo định dạng `<vendor>:<cycle-name>:YYYY-MM` "
                    f"(ví dụ: `microsoft:patch-tuesday:2026-09`) HOẶC `<product>:<version>` cho bản phát hành bảo mật gộp nhiều lỗ hổng (ví dụ: `wordpress:7.1.5`, `ruby:4.0.10`)."
                )
            elif "advisory_id" in ident_fields:
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Bắt buộc trích xuất "
                    f"`identity_by_rule['{rule_id}'].advisory_id` CHỈ khi nguồn nêu mã advisory ID hãng tường minh "
                    f"(như `APSB`, `FG-IR`, `PAN-SA`, `cisco-sa`, `VMSA`, `CPU`); KHÔNG gán mã CVE thuần làm advisory ID."
                )
            elif "malware" in ident_fields and "actors" not in ident_fields:
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Bắt buộc trích xuất chính xác tên dòng mã độc/chủng virus "
                    f"vào `identity_by_rule['{rule_id}'].malware` (ví dụ: `MovieReaper`, `Lumma`, `RedLine`). "
                    f"Chỉ chứa tên mã độc, tuyệt đối không đưa tên nhóm tin tặc (actors), hãng bảo mật hay phần mềm của nạn nhân."
                )
            elif "identifiers" in ident_fields and len(ident_fields) == 1:
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Trích xuất mã định danh kỹ thuật chuẩn mực (như mã CVE) "
                    f"thuộc `identifiers` vào `identity_by_rule['{rule_id}'].identifiers`."
                )
            elif "vendors_products" in ident_fields and len(ident_fields) == 1:
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Trích xuất cặp nhà cung cấp và sản phẩm bị ảnh hưởng "
                    f"theo định dạng `<Vendor>; <Product>` vào `identity_by_rule['{rule_id}'].vendors_products`."
                )
            else:
                formatted_fields = ", ".join(f"`{f}`" for f in ident_fields)
                lines.append(
                    f"  - **Trường định danh (identity_by_rule)**: Trích xuất các trường định danh "
                    f"[{formatted_fields}] vào `identity_by_rule['{rule_id}']`."
                )

    return "\n".join(lines)


def format_dynamic_rules(
    rules: Iterable[Any],
    catalogs: Mapping[str, Any] | None = None,
    *,
    compact: bool = False,
) -> str:
    """Build the active rules section dynamically from policy rules.

    ``compact`` keeps only the valid rule IDs and the mandatory matching
    principles; full rule descriptions stay in ``rules.json`` to keep the
    per-chunk prompt small.
    """
    rule_list = list(rules)
    active_ids = [
        rule_id
        for rule in rule_list
        if (rule_id := (_get_attr(rule, "id")))
    ]
    if not active_ids:
        return (
            "### QUY TẮC ĐANG KÍCH HOẠT (ACTIVE RULES)\n"
            "Hiện tại không có quy tắc nào đang được kích hoạt. Mọi tin nhắn phải phân loại là `excluded` với `matched_rule_ids: []`."
        )

    ids_csv = ", ".join(f"`{rid}`" for rid in active_ids)
    if compact:
        return (
            "### QUY TẮC ĐANG KÍCH HOẠT (ACTIVE RULES)\n"
            f"Danh sách các mã quy tắc (Rule IDs) hợp lệ đang kích hoạt:\n[{ids_csv}]\n\n"
            "Chi tiết mô tả, tiêu chí và điều kiện admission của từng quy tắc nằm trong tệp "
            "`rules.json` (trường `rules`); hãy đọc tệp đó trước khi phân loại.\n"
            "1. CHỈ ĐƯỢC PHÉP gán các Rule ID nằm trong danh sách kích hoạt ở trên vào `matched_rule_ids`.\n"
            "2. Nếu tin nhắn không khớp bất kỳ quy tắc nào trong danh sách trên, BẮT BUỘC phân loại tin là `excluded` và để `matched_rule_ids: []`.\n"
            "3. Đối với mỗi tin `matched`, chỉ gán Rule ID khi nội dung tin nhắn thỏa mãn đầy đủ mô tả, tiêu chí và điều kiện admission của quy tắc đó.\n"
            "4. Đối với mỗi Rule ID trong `matched_rule_ids`, trích xuất đầy đủ `identity_by_rule[rule_id]` tương ứng (ví dụ: `identifiers` và `vendors_products` cho các quy tắc lỗ hổng/chuỗi cung ứng/sản phẩm; `malware` cho các quy tắc mã độc; `release_cycle` hoặc `advisory_id` khi có)."
        )
    formatted_entries = [
        format_rule_entry(r, catalogs)
        for r in rule_list
        if _get_attr(r, "id")
    ]

    header = (
        "### QUY TẮC ĐANG KÍCH HOẠT (ACTIVE RULES)\n"
        f"Danh sách các mã quy tắc (Rule IDs) hợp lệ đang kích hoạt:\n[{ids_csv}]\n\n"
        "CÁC NGUYÊN TẮC KHỚP QUY TẮC BẮT BUỘC:\n"
        "1. CHỈ ĐƯỢC PHÉP gán các Rule ID nằm trong danh sách kích hoạt ở trên vào `matched_rule_ids`. Tuyệt đối KHÔNG gán bất kỳ Rule ID nào khác ngoài danh sách này.\n"
        "2. Nếu tin nhắn không khớp bất kỳ quy tắc nào trong danh sách trên, BẮT BUỘC phân loại tin là `excluded` và để `matched_rule_ids: []`.\n"
        "3. Đối với mỗi tin `matched`, chỉ gán Rule ID khi nội dung tin nhắn thỏa mãn đầy đủ mô tả, tiêu chí và điều kiện admission của quy tắc đó.\n\n"
        "Chi tiết từng quy tắc đang kích hoạt:\n"
    )
    rendered = header + "\n\n".join(formatted_entries)

    if isinstance(catalogs, Mapping) and catalogs:
        referenced: set[str] = set()
        for rule in rule_list:
            criteria = _get_attr(rule, "criteria", {}) or {}
            if isinstance(criteria, Mapping):
                rule_cats = criteria.get("catalogs")
                if isinstance(rule_cats, (list, tuple)):
                    referenced.update(str(c).strip() for c in rule_cats if str(c).strip())
        catalog_lines: list[str] = []
        for name in sorted(referenced):
            items = catalogs.get(name)
            if isinstance(items, (list, tuple)) and items:
                joined = ", ".join(str(item) for item in items if str(item).strip())
                if joined:
                    catalog_lines.append(f"- `{name}`: {joined}")
        if catalog_lines:
            rendered += "\n\n### DANH MỤC THEO DÕI (CATALOGS)\n" + "\n".join(catalog_lines)

    return rendered


def resolve_prompt_file(
    stage: str,
    default_prompts_dir: Path,
    policy: Mapping[str, object] | None = None,
) -> Path:
    """Locate the appropriate prompt markdown file for the given stage and policy."""
    prompt_file = default_prompts_dir / f"{stage}.md"
    if isinstance(policy, Mapping):
        prompts = policy.get("prompts")
        if isinstance(prompts, Mapping) and stage in prompts:
            target_str = str(prompts[stage]).strip()
            if target_str:
                candidate = Path(target_str)
                if not candidate.is_absolute():
                    repo_root = Path(__file__).resolve().parents[3]
                    root_candidate = repo_root / candidate
                    if root_candidate.is_file():
                        prompt_file = root_candidate
                    elif (default_prompts_dir / candidate.name).is_file():
                        prompt_file = default_prompts_dir / candidate.name
                elif candidate.is_file():
                    prompt_file = candidate
    return prompt_file


def render_stage_prompt(
    stage: str,
    prompt_template: str,
    policy: Mapping[str, object] | None = None,
    *,
    compact_rules: bool = False,
) -> str:
    """Render the stage prompt, injecting dynamic rules for the extraction stage."""
    text = prompt_template.strip()
    if stage != "extract" or not policy:
        return text

    rules = policy.get("rules") if isinstance(policy, Mapping) else getattr(policy, "rules", None)
    if rules is None:
        rules = ()
    catalogs = policy.get("catalogs") if isinstance(policy, Mapping) else getattr(policy, "catalogs", None)

    dynamic_section = format_dynamic_rules(rules, catalogs, compact=compact_rules)

    placeholders = (
        "{{ dynamic_rules }}",
        "{{dynamic_rules}}",
        "{{ rules }}",
        "{{rules}}",
        "<!-- DYNAMIC_RULES -->",
    )
    for placeholder in placeholders:
        if placeholder in text:
            return text.replace(placeholder, dynamic_section).strip()

    return f"{text}\n\n{dynamic_section}".strip()


def load_and_render_prompt(
    stage: str,
    default_prompts_dir: Path,
    policy: Mapping[str, object] | None = None,
    *,
    compact_rules: bool = False,
) -> str:
    """Resolve, read, and dynamically render the prompt for an analysis stage."""
    prompt_file = resolve_prompt_file(stage, default_prompts_dir, policy)
    prompt_text = prompt_file.read_text(encoding="utf-8").strip()
    return render_stage_prompt(stage, prompt_text, policy, compact_rules=compact_rules)


def format_hybrid_local_rules(
    rules: Iterable[Any],
    catalogs: Mapping[str, Any] | None = None,
) -> str:
    """Render active rules into a compact 1-line-per-rule summary for fine-tuned local models."""
    del catalogs  # Compact local prompt omits large catalog enumerations already learned during fine-tuning.
    rule_list = [r for r in rules if _get_attr(r, "id")]
    if not rule_list:
        return "[QUY TẮC ĐANG KÍCH HOẠT]\nKhông có quy tắc nào đang kích hoạt; mọi tin nhắn phải trả về `d: \"E\"`."

    lines: list[str] = [
        f"[{len(rule_list)} CORE RULES (`\"r\"`, chỉ dùng khi `\"d\": \"M\"`, phần lớn tin chỉ khớp 1 rule cốt lõi nhất)]"
    ]
    for idx, rule in enumerate(rule_list, 1):
        rid = str(_get_attr(rule, "id"))
        desc = " ".join(str(_get_attr(rule, "description", "") or "").split())
        lines.append(f"{idx}. `{rid}`: {desc}")
    return "\n".join(lines)


def load_and_render_local_ft_prompt(
    default_prompts_dir: Path,
    policy: Mapping[str, object] | None = None,
) -> str:
    """Load and render the compact hybrid prompt for locally fine-tuned extract models."""
    prompt_file = resolve_prompt_file("extract_local_ft", default_prompts_dir, policy)
    if not prompt_file.is_file():
        prompt_file = default_prompts_dir / "extract_local_ft.md"
    template = prompt_file.read_text(encoding="utf-8").strip()

    rules: Any = ()
    catalogs: Any = None
    if isinstance(policy, Mapping):
        rules = policy.get("rules") or ()
        catalogs = policy.get("catalogs")
    hybrid_section = format_hybrid_local_rules(rules, catalogs)

    for placeholder in ("{{ hybrid_rules }}", "{{hybrid_rules}}"):
        if placeholder in template:
            return template.replace(placeholder, hybrid_section).strip()
    return f"{template}\n\n{hybrid_section}".strip()
