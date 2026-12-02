"""Tests for the fine-tuning dataset pre-flight contract check."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

MBI_ROOT = Path(__file__).resolve().parents[2]
if str(MBI_ROOT) not in sys.path:
    sys.path.insert(0, str(MBI_ROOT))

from tools.local_finetune.check_ft_dataset import check, main  # noqa: E402

SYSTEM = "Bạn là chuyên gia phân tích tình báo an ninh mạng."
SOURCE = "Message ID: 3022700 Lỗ hổng CVE-2026-25769 trong Wazuh cho phép RCE."
ANSWER_M = (
    '{"a":[{"id":3022700,"d":"M","r":["vulnerability"],'
    '"s":"Lỗ hổng CVE-2026-25769 trong Wazuh cho phép thực thi mã từ xa.","g":["rce"],'
    '"c":["CVE-2026-25769"],"p":["Wazuh; Wazuh"]}]}'
)
ANSWER_E = '{"a":[{"id":3022701,"d":"E"}]}'


def _row(message_id: int, answer: str, *, cluster: str = "clu-a", tweet: str = "1") -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": SOURCE.replace("3022700", str(message_id))},
            {"role": "assistant", "content": answer},
        ],
        "meta": {"message_id": message_id, "dedup_cluster_id": cluster, "tweet_id": tweet},
    }


def _write(path: Path, rows: list[dict]) -> Path:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    return path


class TestFallbackValidatorWithoutMbi:
    """Colab receives only tools/, so the checker must work without the MBI package."""

    def test_fallback_accepts_clean_row(self, tmp_path: Path, monkeypatch) -> None:
        import tools.local_finetune.check_ft_dataset as checker

        monkeypatch.setattr(checker, "_expand_sparse_extraction", None)
        path = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M)])

        report, _test, _summary = checker.check(path)

        assert report.ok

    @pytest.mark.parametrize(
        "answer",
        [
            '{"a":[]}',
            '{"a":[{"id":"abc","d":"E"}]}',
            '{"a":[{"id":3022700,"d":"X"}]}',
            '{"a":[{"id":3022700,"d":"M","r":[],"s":"có tóm tắt"}]}',
            '{"a":[{"id":3022700,"d":"M","r":["vulnerability"]}]}',
            '{"a":[{"id":3022700,"d":"M","r":["vulnerability"],"s":"tóm tắt","c":"CVE-2026-25769"}]}',
        ],
    )
    def test_fallback_rejects_broken_rows(self, tmp_path: Path, monkeypatch, answer: str) -> None:
        import tools.local_finetune.check_ft_dataset as checker

        monkeypatch.setattr(checker, "_expand_sparse_extraction", None)
        path = _write(tmp_path / "train.jsonl", [_row(3022700, answer)])

        report, _test, _summary = checker.check(path)

        assert not report.ok
        assert any("sparse codec rejects" in issue.problem for issue in report.issues)


class TestCleanDataset:
    def test_clean_split_passes(self, tmp_path: Path) -> None:
        train = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M)])
        test = _write(
            tmp_path / "test.jsonl",
            [_row(3022701, ANSWER_E, cluster="clu-b", tweet="2")],
        )

        report, test_report, summary = check(train, test_file=test)

        assert report.ok and test_report is not None and test_report.ok
        assert summary["rows"] == 1
        assert summary["disposition"] == {"matched": 1}
        assert summary["rules"] == {"vulnerability": 1}
        assert summary["tokens"]["measured"] is False


class TestFaults:
    def test_duplicate_message_id(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M), _row(3022700, ANSWER_M)])

        report, _, _ = check(path)

        assert not report.ok
        assert any("duplicate message_id" in i.problem for i in report.issues)

    def test_wrong_role_shape(self, tmp_path: Path) -> None:
        bad = _row(3022700, ANSWER_M)
        bad["messages"] = bad["messages"][:2]
        path = _write(tmp_path / "train.jsonl", [bad])

        report, _, _ = check(path)

        assert not report.ok
        assert any("3 messages" in i.problem for i in report.issues)

    def test_system_prompt_mismatch_with_file(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M)])
        prompt = tmp_path / "system_prompt.txt"
        prompt.write_text("prompt khác\n", encoding="utf-8")

        report, _, _ = check(path, system_prompt_file=prompt)

        assert not report.ok
        assert any("system prompt !=" in i.problem for i in report.issues)

    def test_hallucinated_identifier_in_answer(self, tmp_path: Path) -> None:
        answer = ANSWER_M.replace("CVE-2026-25769", "CVE-2026-99999")
        path = _write(tmp_path / "train.jsonl", [_row(3022700, answer)])

        report, _, _ = check(path)

        assert not report.ok
        assert any("identifier not present" in i.problem for i in report.issues)

    def test_excluded_row_must_not_carry_summary(self, tmp_path: Path) -> None:
        answer = '{"a":[{"id":3022701,"d":"E","s":"câu tóm tắt thừa"}]}'
        path = _write(tmp_path / "train.jsonl", [_row(3022701, answer)])

        report, _, _ = check(path)

        assert not report.ok
        assert any("must not carry a summary" in i.problem for i in report.issues)

    def test_matched_row_needs_summary(self, tmp_path: Path) -> None:
        answer = '{"a":[{"id":3022700,"d":"M","r":["vulnerability"],"c":["CVE-2026-25769"]}]}'
        path = _write(tmp_path / "train.jsonl", [_row(3022700, answer)])

        report, _, _ = check(path)

        assert not report.ok
        assert any("needs a summary" in i.problem for i in report.issues)

    def test_unknown_rule_and_tag(self, tmp_path: Path) -> None:
        answer = (
            '{"a":[{"id":3022700,"d":"M","r":["not-a-rule"],'
            '"s":"Lỗ hổng CVE-2026-25769 trong Wazuh cho phép thực thi mã từ xa.","g":["not-a-tag"]}]}'
        )
        path = _write(tmp_path / "train.jsonl", [_row(3022700, answer)])

        report, _, _ = check(path)

        assert not report.ok
        problems = " ".join(i.problem for i in report.issues)
        assert "unknown rule id" in problems
        assert "unknown tag" in problems

    def test_cluster_leakage_between_train_and_test(self, tmp_path: Path) -> None:
        train = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M, cluster="clu-x")])
        test = _write(
            tmp_path / "test.jsonl",
            [_row(3022701, ANSWER_E, cluster="clu-x", tweet="2")],
        )

        report, _, _ = check(train, test_file=test)

        assert not report.ok
        assert any("cluster leakage" in i.problem for i in report.issues)

    def test_identifier_with_unicode_dash_is_accepted(self, tmp_path: Path) -> None:
        row = _row(3022700, ANSWER_M)
        row["messages"][1]["content"] = "Message ID: 3022700 CVE\u20112026\u201125769 trong Wazuh."
        path = _write(tmp_path / "train.jsonl", [row])

        report, _, _ = check(path)

        assert report.ok


class TestMain:
    def test_main_clean_exit_zero(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        path = _write(tmp_path / "train.jsonl", [_row(3022700, ANSWER_M)])

        assert main(["--file", str(path)]) == 0
        assert json.loads(capsys.readouterr().out)["train"]["issues"] == 0

    def test_main_dirty_exit_one(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        path = _write(tmp_path / "train.jsonl", [_row(3022700, '{"a":[{"id":3022700,"d":"M"}]}')])

        assert main(["--file", str(path)]) == 1
        capsys.readouterr()

    def test_main_missing_file_errors(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(FileNotFoundError):
            main(["--file", str(tmp_path / "nope.jsonl")])
        capsys.readouterr()
