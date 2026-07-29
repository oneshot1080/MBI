# Quy trình phát triển

Mục tiêu của quy trình là giữ thay đổi nhỏ, giải thích được từ kiến trúc, và rollback được. Không sửa production để thử ý tưởng; mọi thay đổi bắt đầu trong branch/worktree, đi qua config/test/artefact rồi mới tới deploy.

## Chu trình chuẩn

1. **Đọc đúng ngữ cảnh.** Bắt đầu ở [bản đồ codebase](../reference/codebase-map.md), truy vấn GitNexus cho execution flow/symbol và chạy impact analysis trước khi sửa public symbol.
2. **Viết hợp đồng trước.** Chọn test ở layer gần nhất: domain/unit, application/contract, adapter contract, runtime, CLI/deployment hoặc acceptance. Với bug, test phải tái hiện lỗi trước khi sửa.
3. **Thay đổi ở extension point.** Thêm implementation/builder/config thay vì thêm `if provider == …` vào `RunDigest`.
4. **Kiểm tra cục bộ.** Chạy focused test, Ruff/mypy cho phần chạm, sau đó full suite và quality gate.
5. **Kiểm tra deployment.** Nếu config/runtime/systemd/script đổi, chạy validate + compile deployment và xem generated units. Không sửa `/etc/systemd/system` thủ công.
6. **Review và commit.** Dùng `git diff --check`, GitNexus `detect_changes`, ghi rõ config/secret/migration/deploy impact trong commit hoặc PR.

## Cổng chất lượng

| Tầng | Mục tiêu | Lệnh chuẩn |
| --- | --- | --- |
| Unit/domain | value object, parser, validation thuần | `uv run pytest tests/domain tests/test_configuration.py -q` |
| Application | thứ tự RunDigest, accounting, pipeline | `uv run pytest tests/application tests/contracts -q` |
| Adapter | Telegram/Codex/filesystem tuân port | `uv run pytest tests/contracts tests/test_source.py tests/test_codex.py -q` |
| Runtime/deployment/CLI | realtime, dispatch, systemd, command/exit code | `uv run pytest tests/runtime tests/deployment tests/test_cli.py tests/test_operations.py -q` |
| Acceptance | delivery trước checkpoint, replay/recovery | `uv run pytest tests/test_acceptance.py -q` |
| Tài liệu | link, coverage package/config/script/unit, recipe | `uv run pytest tests/docs/test_traceability.py -q` |
| Full gate | hồi quy toàn hệ thống | `uv run pytest -q` và `uv run python scripts/validate_quality.py` |

`validate_quality.py` là gate fail-closed cho Ruff check, format check và mypy strict. Không thêm ignore/baseline để làm xanh kết quả nếu chưa có quyết định kiến trúc và test cho ngoại lệ.

## Test pyramid và naming

- Tạo nhiều test thuần ở `domain/`, `configuration/`, `application/stages`; chúng nhanh và chỉ kiểm tra một invariant.
- Mỗi port mới cần một contract test có thể tái dùng cho adapter hiện tại và adapter mới.
- Adapter test fake transport/file system, nhưng không mock `RunDigest` để chứng minh thứ tự core.
- Runtime test clock/listener/dispatch deterministically; acceptance test chứng minh delivery-before-checkpoint và replay.
- Test docs là contract cho entrypoint, section, links và catalog; cập nhật khi thêm package/script/config/unit.

## Quy tắc commit và rollback

Một commit nên có một lý do vận hành: `refactor`, `feat`, `fix`, `docs` hoặc `test`. Commit thay đổi config/artefact phải nói rõ “cần deploy hay không”, secret mới, migration state và rollback.

Rollback code/deployment dùng commit/runtime trước đó, không vá file live. `deploy.sh sync` chỉ activate runtime sau khi stage validate và `systemd-analyze verify` thành công; nếu stage fail, runtime/timer đang hoạt động không bị thay. Sau deploy lỗi, xem [runbook](../operations/runbook.md#rollback), restore runtime/package hoặc config commit trước, rồi verify lại.

## Quy tắc artefact sinh tự động

- `systemd/*.service` và `systemd/*.timer` là output checked-in của `SystemdCompiler`; sửa source compiler/config và regenerate, không sửa output như nguồn chân lý.
- `AGENTS.md` là context generated của GitNexus, commit cùng thay đổi cấu trúc sau khi index cập nhật; không dùng nó thay handbook.
- `reports/`, `.runs/`, session Telegram, state, `.env`, auth/cache Codex là runtime data/secret; không commit.
- `docs/superpowers/` là quyết định lịch sử. Chỉ plan/spec mới được tạo khi thật sự cần thiết; handbook active mới là hướng dẫn cho người tiếp quản.
