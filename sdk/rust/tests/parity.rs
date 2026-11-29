//! Cross-language parity: the Rust SDK must produce the exact JSON the Python SDK produces.
//!
//! Fixtures are generated from the real Python SDK:
//!
//! ```text
//! .venv/bin/python sdk/rust/tests/fixtures/generate.py
//! ```
//!
//! Every assertion compares `serde_json::Value`s, so object key order is irrelevant but
//! missing/extra keys, changed defaults and changed wording all fail.

use std::sync::Arc;

use serde_json::{json, Value};

use mbi_plugin_sdk::{
    ActionContext, ActionSpec, AsyncDispatcher, Column, Field, LocalRuntime, Plugin, PluginResult,
    Request, RowAction,
};

fn fixture(name: &str) -> Value {
    let path = format!("{}/tests/fixtures/{name}.json", env!("CARGO_MANIFEST_DIR"));
    let raw = std::fs::read_to_string(&path)
        .unwrap_or_else(|err| panic!("cannot read fixture {path}: {err}"));
    serde_json::from_str(&raw).unwrap_or_else(|err| panic!("cannot parse fixture {path}: {err}"))
}

struct NoopDispatcher;

impl AsyncDispatcher for NoopDispatcher {
    fn dispatch(&self, _action_id: &str, _ctx: ActionContext) {}
}

/// Mirrors `build_plugin()` in `tests/fixtures/generate.py`.
fn demo_plugin() -> Plugin {
    let mut plugin = Plugin::builder("demo-plugin", "Demo Plugin")
        .version("1.2.3")
        .description("Parity fixture")
        .config_field(
            Field::new("greeting")
                .label("Lời chào")
                .default_value("Xin chào"),
        )
        .config_field(
            Field::new("api_token")
                .label("API token")
                .kind("secret")
                .required(),
        )
        .config_field(
            Field::new("mode")
                .label("Chế độ")
                .kind("select")
                .options(["fast", "slow"])
                .default_value("fast"),
        )
        .invoke_secret("invoke-secret-1")
        .mbi_api_key("api-key-1")
        .build();

    plugin.add_action(
        ActionSpec::new("echo")
            .label("Echo tin nhắn")
            .description("Trả lại nội dung đầu vào")
            .field(Field::new("message").label("Nội dung").required()),
        |ctx| {
            PluginResult::json(
                json!({
                    "message": ctx.inputs.get("message").cloned().unwrap_or(json!("")),
                    "run_id": ctx.run_id,
                }),
                "Đã echo",
            )
        },
    );

    plugin.add_action(
        ActionSpec::new("report")
            .label("Xuất báo cáo")
            .mode("async")
            .output_type("table")
            .row_actions([RowAction::new("echo").label("Echo lại")])
            .field(Field::new("limit").kind("integer").default_value(5)),
        |_ctx| {
            PluginResult::table(
                &[Column::from("id"), Column::labelled("label", "Nhãn")],
                vec![json!({"id": 1, "label": "Dòng 1"})],
                "1 dòng",
                None,
            )
        },
    );

    plugin.set_async_dispatcher(Box::new(NoopDispatcher));
    plugin
}

fn invoke(plugin: &Plugin, request: Request) -> (u16, Value) {
    let response = plugin.handle(&request);
    (response.status, response.body_json())
}

fn assert_invoke_matches(plugin: &Plugin, fixture_name: &str, request: Request) {
    let expected = fixture(fixture_name);
    let (status, body) = invoke(plugin, request);
    assert_eq!(
        status as u64, expected["status"],
        "{fixture_name}: status mismatch"
    );
    assert_eq!(body, expected["body"], "{fixture_name}: body mismatch");
}

const AUTHORIZED: (&str, &str) = ("Authorization", "Bearer invoke-secret-1");

#[test]
fn manifest_matches_python() {
    assert_eq!(demo_plugin().manifest(), fixture("manifest"));
}

#[test]
fn manifest_with_local_runtime_matches_python() {
    let mut plugin = demo_plugin();
    plugin.set_local_runtime(LocalRuntime::new("/opt/demo", "python /opt/demo/main.py"));
    assert_eq!(plugin.manifest(), fixture("manifest_local_runtime"));
}

#[test]
fn field_fixtures_match_python() {
    assert_eq!(Field::new("message").to_json(), fixture("field_minimal"));
    assert_eq!(
        Field::new("api_token")
            .label("API token")
            .kind("secret")
            .to_json(),
        fixture("field_secret")
    );
    assert_eq!(
        Field::new("mode")
            .label("Chế độ")
            .kind("select")
            .options(["fast", "slow"])
            .default_value("fast")
            .description("Tốc độ xử lý")
            .to_json(),
        fixture("field_select")
    );
}

#[test]
fn row_action_fixtures_match_python() {
    assert_eq!(
        RowAction::new("detail").to_json(),
        fixture("row_action_default")
    );
    assert_eq!(
        RowAction::new("detail")
            .label("Chi tiết")
            .param("id", "cve_id")
            .prompt_options()
            .to_json(),
        fixture("row_action_prompt")
    );
}

#[test]
fn result_fixtures_match_python() {
    assert_eq!(
        PluginResult::table(
            &[Column::from("id"), Column::labelled("cvss", "Điểm CVSS")],
            vec![json!({"id": 1, "cvss": "9.8"})],
            "1 dòng",
            Some(RowAction::new("detail").param("id", "id")),
        )
        .to_payload(),
        fixture("result_table")
    );
    assert_eq!(
        PluginResult::markdown("# Tiêu đề", "markdown").to_payload(),
        fixture("result_markdown")
    );
    assert_eq!(
        PluginResult::json(json!({"ok": true}), "json").to_payload(),
        fixture("result_json")
    );
    assert_eq!(
        PluginResult::file("report.md", b"# hi", "", "text/markdown").to_payload(),
        fixture("result_file")
    );
    assert_eq!(
        PluginResult::error("boom").to_payload(),
        fixture("result_error")
    );
}

#[test]
fn health_matches_python() {
    let plugin = Arc::new(demo_plugin());
    let expected = fixture("health");
    let response = plugin.handle(&Request::new("GET", "/mbi/health"));
    assert_eq!(response.status as u64, expected["status"]);
    assert_eq!(response.body_json(), expected["body"]);
}

#[test]
fn invoke_sync_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_sync",
        Request::new("POST", "/mbi/actions/echo/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .body(
                r#"{"run_id": "run-1", "inputs": {"message": "xin chào"}}"#
                    .as_bytes()
                    .to_vec(),
            ),
    );
}

#[test]
fn invoke_run_id_header_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_run_id_header",
        Request::new("POST", "/mbi/actions/echo/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .header("X-MBI-Run-Id", "hdr-1")
            .body(b"{}".to_vec()),
    );
}

#[test]
fn invoke_async_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_async",
        Request::new("POST", "/mbi/actions/report/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .body(br#"{"inputs": {"limit": 1}}"#.to_vec()),
    );
}

#[test]
fn invoke_unauthorized_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_unauthorized",
        Request::new("POST", "/mbi/actions/echo/invoke").body(b"{}".to_vec()),
    );
}

#[test]
fn invoke_unknown_action_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_unknown_action",
        Request::new("POST", "/mbi/actions/nope/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .body(b"{}".to_vec()),
    );
}

#[test]
fn invoke_invalid_body_matches_python() {
    let plugin = demo_plugin();
    assert_invoke_matches(
        &plugin,
        "invoke_invalid_body",
        Request::new("POST", "/mbi/actions/echo/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .body(b"[1,2]".to_vec()),
    );
}

#[test]
fn idempotent_replay_matches_python() {
    let plugin = demo_plugin();
    let request = |run_id: &str| {
        let body = format!(r#"{{"run_id": "{run_id}"}}"#).into_bytes();
        Request::new("POST", "/mbi/actions/echo/invoke")
            .header(AUTHORIZED.0, AUTHORIZED.1)
            .header("Idempotency-Key", "k-1")
            .body(body)
    };

    assert_invoke_matches(&plugin, "invoke_idempotency_first", request("first"));

    let expected = fixture("invoke_idempotency_replay");
    let first = plugin.handle(&request("first"));
    let replay = plugin.handle(&request("second"));
    // Python replays the cached first answer, and keeps the very same body.
    assert_eq!(first.body, replay.body);
    assert_eq!(replay.status as u64, expected["status"]);
    assert_eq!(replay.body_json(), expected["body"]);
    assert!(replay.headers.iter().any(|(name, value)| name
        .eq_ignore_ascii_case("X-Idempotency-Replayed")
        && value == "true"));
}
