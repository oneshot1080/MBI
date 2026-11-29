//! Run a Rust MBI plugin over HTTP: `cargo run --example echo_plugin --features server`.
//!
//! Serves the three protocol routes on `PLUGIN_PORT` (default 9101):
//!   GET  /mbi/health
//!   GET  /mbi/manifest
//!   POST /mbi/actions/{action_id}/invoke

use std::sync::Arc;

use mbi_plugin_sdk::{ActionSpec, Column, Field, Plugin, PluginResult, RowAction};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let port: u16 = std::env::var("PLUGIN_PORT")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(9101);
    let invoke_secret = std::env::var("MBI_INVOKE_SECRET").unwrap_or_default();
    let mbi_api_key = std::env::var("MBI_API_KEY").unwrap_or_default();

    let mut plugin = Plugin::builder("echo", "Echo Plugin")
        .version(env!("CARGO_PKG_VERSION"))
        .description("Reference Rust plugin for MBI Remote Plugin Protocol v1")
        .config_field(
            Field::new("greeting")
                .label("Lời chào")
                .default_value("Xin chào"),
        )
        .invoke_secret(invoke_secret)
        .mbi_api_key(mbi_api_key)
        .build();

    plugin.add_action(
        ActionSpec::new("echo")
            .label("Echo tin nhắn")
            .description("Trả lại nội dung đầu vào")
            .output_type("json")
            .field(Field::new("message").label("Nội dung").required()),
        |ctx| {
            let message = ctx.input_str("message").unwrap_or("").to_string();
            let greeting = ctx.config_str("greeting").unwrap_or("Xin chào").to_string();
            PluginResult::json(
                serde_json::json!({"greeting": greeting, "message": message}),
                "Đã echo",
            )
        },
    );

    plugin.add_action(
        ActionSpec::new("report")
            .label("Xuất báo cáo")
            .output_type("table")
            .row_action(RowAction::new("echo").label("Echo lại"))
            .field(Field::new("limit").kind("integer").default_value(5)),
        |ctx| {
            let limit = ctx
                .inputs
                .get("limit")
                .and_then(serde_json::Value::as_u64)
                .unwrap_or(5);
            let rows: Vec<serde_json::Value> = (1..=limit)
                .map(|index| serde_json::json!({"id": index, "label": format!("Dòng {index}")}))
                .collect();
            PluginResult::table(
                &[Column::from("id"), Column::labelled("label", "Nhãn")],
                rows,
                format!("{limit} dòng"),
                None,
            )
        },
    );

    let plugin = Arc::new(plugin);
    println!("Echo plugin manifest: {}", plugin.manifest());
    let app = mbi_plugin_sdk::axum_adapter::router(plugin);
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await?;
    println!("listening on http://127.0.0.1:{port}");
    axum::serve(listener, app).await?;
    Ok(())
}
