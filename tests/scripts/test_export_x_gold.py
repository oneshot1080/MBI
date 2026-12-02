"""Tests for the x-mti-news gold -> JSONL exporter."""

from __future__ import annotations

import json
import sys
from pathlib import Path

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.export_x_gold import main  # noqa: E402


def _item(sid: int, cluster: str, tweet: str, text: str) -> dict[str, object]:
    parent, idx = divmod(sid, 100)
    return {
        "synthetic_obs_id": sid,
        "item_key": f"x-mti-news:tg:{parent}:{idx}",
        "source_uid": f"x:tweet:{tweet}",
        "parent_msg_id": parent,
        "item_index": idx,
        "published_at": "2026-11-25T00:00:00+00:00",
        "x_url": f"https://x.com/handle/status/{tweet}",
        "x_handle": "handle",
        "tweet_id": tweet,
        "dedup_cluster_id": cluster,
        "source_tier": "general_x",
        "action_reason": "passed",
        "clean_text": text,
    }


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    work = tmp_path / "work"
    work.mkdir()
    items = [
        _item(3021600, "clu-a", "1", "Acme Corp bị rò rỉ 1,2 triệu bản ghi khách hàng."),
        _item(3021601, "clu-a", "2", "Tin cùng cụm với mục đầu để kiểm tra cluster split."),
        _item(3021700, "clu-b", "3", "Lỗ hổng CVE-2026-11111 trong Wazuh cho phép RCE."),
        _item(3021800, "clu-c", "4", "Rao bán dữ liệu trên diễn đàn, không nêu tổ chức bị hại."),
    ]
    labels = {
        "3021600": {
            "id": 3021600,
            "d": "M",
            "r": ["cyber-intrusion"],
            "s": "Acme Corp bị rò rỉ 1,2 triệu bản ghi khách hàng.",
            "v": ["Acme Corp"],
        },
        "3021601": {"id": 3021601, "d": "E"},
        "3021700": {
            "id": 3021700,
            "d": "M",
            "r": ["vulnerability"],
            "s": "Lỗ hổng CVE-2026-11111 trong Wazuh cho phép thực thi mã từ xa.",
            "c": ["CVE-2026-11111"],
            "p": ["Wazuh; Wazuh"],
            "g": ["rce"],
        },
        "3021800": {"id": 3021800, "d": "E"},
    }
    (work / "input_3000.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (work / "merged_valid.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")
    (work / "system_prompt.txt").write_text("SYSTEM", encoding="utf-8")
    return work, tmp_path / "out"


def _read(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_export_freezes_existing_test_split(tmp_path: Path) -> None:
    work, out = _fixture(tmp_path)
    out.mkdir()
    frozen = [
        {"messages": [], "meta": {"message_id": 3021700}},
        {"messages": [], "meta": {"message_id": 3021800}},
    ]
    (out / "test.jsonl").write_text(
        "\n".join(json.dumps(rec) for rec in frozen) + "\n", encoding="utf-8"
    )

    assert main(["--work-dir", str(work), "--out-dir", str(out)]) == 0

    test = _read(out / "test.jsonl")
    train = _read(out / "train.jsonl")
    assert {r["meta"]["message_id"] for r in test} == {3021700, 3021800}
    assert {r["meta"]["message_id"] for r in train} == {3021600, 3021601}
    summary = json.loads((work / "dataset_summary.json").read_text(encoding="utf-8"))
    assert summary["frozen_test"] is True
    assert summary["train"] == 2 and summary["test"] == 2


def test_export_writes_sparse_targets_and_upload_file(tmp_path: Path) -> None:
    work, out = _fixture(tmp_path)
    assert main(["--work-dir", str(work), "--out-dir", str(out)]) == 0

    full = {rec["meta"]["message_id"]: rec for rec in _read(out / "gold_3000_full.jsonl")}
    target = json.loads(full[3021700]["messages"][2]["content"])
    assert target["a"][0]["id"] == 3021700
    assert target["a"][0]["r"] == ["vulnerability"]
    assert full[3021800]["meta"]["gt_disposition"] == "excluded"
    assert full[3021800]["meta"]["gt_rules"] == []

    upload = _read(out / "train_upload.jsonl")
    assert all(set(rec) == {"messages"} for rec in upload)


def test_export_rejects_missing_label(tmp_path: Path) -> None:
    work, out = _fixture(tmp_path)
    labels = json.loads((work / "merged_valid.json").read_text(encoding="utf-8"))
    del labels["3021800"]
    (work / "merged_valid.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")

    try:
        main(["--work-dir", str(work), "--out-dir", str(out)])
    except SystemExit as exc:
        assert "missing" in str(exc)
    else:  # pragma: no cover - the exporter must fail loudly
        raise AssertionError("expected SystemExit for missing gold label")


def test_export_rejects_matched_without_rule(tmp_path: Path) -> None:
    work, out = _fixture(tmp_path)
    labels = json.loads((work / "merged_valid.json").read_text(encoding="utf-8"))
    labels["3021600"] = {"id": 3021600, "d": "M", "s": "Mục M thiếu rule phải bị chặn."}
    (work / "merged_valid.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")

    try:
        main(["--work-dir", str(work), "--out-dir", str(out)])
    except ValueError as exc:
        assert "without a valid rule" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError for matched label without rule")
