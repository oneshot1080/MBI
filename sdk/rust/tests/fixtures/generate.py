"""Generate JSON fixtures from the Python SDK so the Rust SDK can be tested for parity.

Run from the repo root with the project venv:

    .venv/bin/python sdk/rust/tests/fixtures/generate.py

The Rust side (`tests/parity.rs`) rebuilds the same objects with the Rust API and
asserts `serde_json::Value` equality, so any drift in either SDK fails `cargo test`.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

import httpx  # noqa: E402
from mbi_plugin_sdk import MBIPlugin, PluginResult, RowAction  # noqa: E402
from mbi_plugin_sdk.plugin import Field  # noqa: E402

FIXTURES = Path(__file__).resolve().parent
TIMEOUT = httpx.Timeout(5.0)


def dump(name: str, payload: object) -> None:
    (FIXTURES / f"{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def build_plugin(**overrides: object) -> MBIPlugin:
    """A deterministic plugin: no auto-register, credentials in a throwaway file."""
    creds_dir = Path(tempfile.mkdtemp(prefix="mbi-parity-"))
    options: dict[str, object] = {
        "plugin_id": "demo-plugin",
        "name": "Demo Plugin",
        "version": "1.2.3",
        "description": "Parity fixture",
        "base_url": "https://plugins.example.com",
        "local_path": "",
        "auto_register": False,
        "creds_file": creds_dir / "creds.json",
        "config_schema": [
            Field(key="greeting", label="Lời chào", default="Xin chào"),
            Field(key="api_token", label="API token", type="secret", required=True),
            Field(
                key="mode",
                label="Chế độ",
                type="select",
                options=["fast", "slow"],
                default="fast",
            ),
        ],
    }
    options.update(overrides)
    plugin = MBIPlugin(**options)  # type: ignore[arg-type]

    @plugin.action(
        "echo",
        label="Echo tin nhắn",
        description="Trả lại nội dung đầu vào",
        input_schema=[Field(key="message", label="Nội dung", required=True)],
    )
    async def echo(ctx):  # noqa: ANN001
        return PluginResult.json(
            {"message": ctx.inputs.get("message", ""), "run_id": ctx.run_id},
            summary="Đã echo",
        )

    @plugin.action(
        "report",
        label="Xuất báo cáo",
        mode="async",
        output_type="table",
        row_actions=[RowAction(action_id="echo", label="Echo lại")],
        input_schema=[Field(key="limit", type="integer", default=5)],
    )
    async def report(ctx):  # noqa: ANN001
        return PluginResult.table(
            ["id", {"key": "label", "label": "Nhãn"}],
            [{"id": 1, "label": "Dòng 1"}],
            summary="1 dòng",
        )

    return plugin


async def capture_http(plugin: MBIPlugin) -> None:
    """Drive the real ASGI app so status codes and bodies come from Python itself."""
    transport = httpx.ASGITransport(app=plugin.as_asgi())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://plugin", timeout=TIMEOUT
    ) as client:
        authorized = {"Authorization": f"Bearer {plugin.invoke_secret}"}

        async def record(name: str, **kwargs: object) -> None:
            response = await client.request(**kwargs)  # type: ignore[arg-type]
            dump(name, {"status": response.status_code, "body": response.json()})

        await record("health", method="GET", url="/mbi/health")
        await record("manifest_http", method="GET", url="/mbi/manifest")
        await record(
            "invoke_sync",
            method="POST",
            url="/mbi/actions/echo/invoke",
            headers=authorized,
            json={"run_id": "run-1", "inputs": {"message": "xin chào"}},
        )
        await record(
            "invoke_run_id_header",
            method="POST",
            url="/mbi/actions/echo/invoke",
            headers={**authorized, "X-MBI-Run-Id": "hdr-1"},
            json={},
        )
        await record(
            "invoke_async",
            method="POST",
            url="/mbi/actions/report/invoke",
            headers=authorized,
            json={"inputs": {"limit": 1}},
        )
        await record(
            "invoke_unauthorized",
            method="POST",
            url="/mbi/actions/echo/invoke",
            json={},
        )
        await record(
            "invoke_unknown_action",
            method="POST",
            url="/mbi/actions/nope/invoke",
            headers=authorized,
            json={},
        )
        await record(
            "invoke_invalid_body",
            method="POST",
            url="/mbi/actions/echo/invoke",
            headers={**authorized, "Content-Type": "application/json"},
            content=b"[1,2]",
        )
        await record(
            "invoke_idempotency_first",
            method="POST",
            url="/mbi/actions/echo/invoke",
            headers={**authorized, "Idempotency-Key": "k-1"},
            json={"run_id": "first"},
        )
        await record(
            "invoke_idempotency_replay",
            method="POST",
            url="/mbi/actions/echo/invoke",
            headers={**authorized, "Idempotency-Key": "k-1"},
            json={"run_id": "second"},
        )


def main() -> None:
    plugin = build_plugin()
    plugin.set_credentials(mbi_api_key="api-key-1", invoke_secret="invoke-secret-1")

    dump("manifest", plugin.manifest())

    with_runtime = build_plugin(
        local_path="/opt/demo",
        local_command=["python", "/opt/demo/main.py"],
    )
    dump("manifest_local_runtime", with_runtime.manifest())

    dump("field_minimal", Field(key="message").to_dict())
    dump("field_secret", Field(key="api_token", label="API token", type="secret").to_dict())
    dump(
        "field_select",
        Field(
            key="mode",
            label="Chế độ",
            type="select",
            options=["fast", "slow"],
            default="fast",
            description="Tốc độ xử lý",
        ).to_dict(),
    )
    dump("row_action_default", RowAction(action_id="detail").to_dict())
    dump(
        "row_action_prompt",
        RowAction(
            action_id="detail",
            label="Chi tiết",
            param_map={"id": "cve_id"},
            prompt_options=True,
        ).to_dict(),
    )

    dump("result_table", PluginResult.table(
        ["id", {"key": "cvss", "label": "Điểm CVSS"}],
        [{"id": 1, "cvss": "9.8"}],
        summary="1 dòng",
        row_action=RowAction(action_id="detail", param_map={"id": "id"}),
    ).to_payload())
    dump("result_markdown", PluginResult.markdown("# Tiêu đề", summary="markdown").to_payload())
    dump("result_json", PluginResult.json({"ok": True}, summary="json").to_payload())
    dump(
        "result_file",
        PluginResult.file("report.md", b"# hi", content_type="text/markdown").to_payload(),
    )
    dump("result_error", PluginResult.error("boom").to_payload())

    asyncio.run(capture_http(plugin))
    print(f"fixtures written to {FIXTURES}")


if __name__ == "__main__":
    main()
