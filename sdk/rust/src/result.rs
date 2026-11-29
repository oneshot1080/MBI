//! Action result envelope understood by the MBI Plugin Hub.

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use serde_json::{json, Map, Value};

use crate::row_action::RowAction;

/// One table column: `Column::from("cve_id")` is the shorthand for a key/label pair.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Column {
    pub key: String,
    pub label: String,
}

impl Column {
    pub fn new(key: impl Into<String>) -> Self {
        let key = key.into();
        Self {
            label: key.clone(),
            key,
        }
    }

    pub fn labelled(key: impl Into<String>, label: impl Into<String>) -> Self {
        Self {
            key: key.into(),
            label: label.into(),
        }
    }

    pub fn to_json(&self) -> Value {
        json!({"key": self.key, "label": self.label})
    }
}

impl From<&str> for Column {
    fn from(key: &str) -> Self {
        Column::new(key)
    }
}

impl From<String> for Column {
    fn from(key: String) -> Self {
        Column::new(key)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OutputType {
    Table,
    Markdown,
    Json,
    File,
}

impl OutputType {
    pub fn as_str(self) -> &'static str {
        match self {
            OutputType::Table => "table",
            OutputType::Markdown => "markdown",
            OutputType::Json => "json",
            OutputType::File => "file",
        }
    }
}

/// Python's `PluginResult`, including `to_payload()`'s conditional fields.
#[derive(Debug, Clone, PartialEq)]
pub struct PluginResult {
    pub succeeded: bool,
    pub output_type: OutputType,
    pub output: Value,
    pub summary: String,
    pub error_message: Option<String>,
    pub artifact_filename: Option<String>,
    pub artifact_content_b64: Option<String>,
}

impl PluginResult {
    pub fn table(
        columns: &[Column],
        rows: Vec<Value>,
        summary: impl Into<String>,
        row_action: Option<RowAction>,
    ) -> Self {
        let mut output = Map::new();
        output.insert(
            "columns".to_string(),
            Value::Array(columns.iter().map(Column::to_json).collect()),
        );
        output.insert("rows".to_string(), Value::Array(rows));
        if let Some(action) = row_action {
            output.insert("row_action".to_string(), action.to_json());
        }
        Self {
            succeeded: true,
            output_type: OutputType::Table,
            output: Value::Object(output),
            summary: summary.into(),
            error_message: None,
            artifact_filename: None,
            artifact_content_b64: None,
        }
    }

    pub fn markdown(text: impl Into<String>, summary: impl Into<String>) -> Self {
        Self::plain(OutputType::Markdown, Value::String(text.into()), summary)
    }

    pub fn json(value: Value, summary: impl Into<String>) -> Self {
        Self::plain(OutputType::Json, value, summary)
    }

    /// Base64 file result; the default summary mirrors the Python SDK wording.
    pub fn file(
        filename: impl Into<String>,
        content: &[u8],
        summary: impl Into<String>,
        content_type: impl Into<String>,
    ) -> Self {
        let filename = filename.into();
        let encoded = STANDARD.encode(content);
        let summary = {
            let given = summary.into();
            if given.is_empty() {
                format!("Đã tạo tệp {filename}")
            } else {
                given
            }
        };
        let output = json!({
            "filename": filename,
            "content_type": content_type.into(),
            "content_base64": encoded,
        });
        Self {
            succeeded: true,
            output_type: OutputType::File,
            output,
            summary,
            error_message: None,
            artifact_filename: Some(filename),
            artifact_content_b64: Some(encoded),
        }
    }

    pub fn error(message: impl Into<String>) -> Self {
        Self {
            succeeded: false,
            output_type: OutputType::Json,
            output: Value::Null,
            summary: String::new(),
            error_message: Some(message.into()),
            artifact_filename: None,
            artifact_content_b64: None,
        }
    }

    pub fn is_success(&self) -> bool {
        self.succeeded
    }

    fn plain(output_type: OutputType, output: Value, summary: impl Into<String>) -> Self {
        Self {
            succeeded: true,
            output_type,
            output,
            summary: summary.into(),
            error_message: None,
            artifact_filename: None,
            artifact_content_b64: None,
        }
    }

    /// Render exactly like Python's `PluginResult.to_payload()`.
    pub fn to_payload(&self) -> Value {
        if !self.succeeded {
            return json!({
                "status": "failed",
                "error": self.error_message.clone().unwrap_or_else(|| "Plugin action failed".to_string()),
            });
        }
        let mut body = Map::new();
        body.insert("status".to_string(), json!("succeeded"));
        body.insert("summary".to_string(), json!(self.summary));
        body.insert("output_type".to_string(), json!(self.output_type.as_str()));
        body.insert("output".to_string(), self.output.clone());
        if let Some(filename) = &self.artifact_filename {
            body.insert("artifact_filename".to_string(), json!(filename));
        }
        if let Some(content) = &self.artifact_content_b64 {
            body.insert("artifact_content_b64".to_string(), json!(content));
        }
        Value::Object(body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn markdown_payload_has_no_artifact_fields() {
        let payload = PluginResult::markdown("# hi", "tóm tắt").to_payload();
        assert_eq!(
            payload,
            json!({
                "status": "succeeded",
                "summary": "tóm tắt",
                "output_type": "markdown",
                "output": "# hi",
            })
        );
    }

    #[test]
    fn error_payload_drops_everything_but_status_and_error() {
        let payload = PluginResult::error("boom").to_payload();
        assert_eq!(payload, json!({"status": "failed", "error": "boom"}));
    }

    #[test]
    fn table_payload_serialises_columns_and_rows() {
        let result = PluginResult::table(
            &[
                Column::from("cve_id"),
                Column::labelled("cvss", "Điểm CVSS"),
            ],
            vec![json!({"cve_id": "CVE-2026-1", "cvss": "9.8"})],
            "1 dòng",
            Some(RowAction::new("detail")),
        );
        assert_eq!(
            result.to_payload()["output"],
            json!({
                "columns": [
                    {"key": "cve_id", "label": "cve_id"},
                    {"key": "cvss", "label": "Điểm CVSS"},
                ],
                "rows": [{"cve_id": "CVE-2026-1", "cvss": "9.8"}],
                "row_action": {"action_id": "detail", "label": "Xem chi tiết", "param_map": {}},
            })
        );
    }

    #[test]
    fn file_payload_embeds_base64_and_default_summary() {
        let payload = PluginResult::file("report.md", b"# hi", "", "text/markdown").to_payload();
        assert_eq!(payload["output"]["filename"], json!("report.md"));
        assert_eq!(payload["output"]["content_base64"], json!("IyBoaQ=="));
        assert_eq!(payload["artifact_filename"], json!("report.md"));
        assert_eq!(payload["artifact_content_b64"], json!("IyBoaQ=="));
        assert_eq!(payload["summary"], json!("Đã tạo tệp report.md"));
        assert_eq!(payload["output_type"], json!("file"));
    }
}
