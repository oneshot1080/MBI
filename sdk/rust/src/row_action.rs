//! Per-row button rendered inside a table result in the MBI Web Console.

use serde::ser::{Serialize, Serializer};
use serde_json::{json, Map, Value};

pub const DEFAULT_ROW_LABEL: &str = "Xem chi tiết";

/// Python's `RowAction`: `action_id`, a label, a `param_map`, optional prompt.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RowAction {
    pub action_id: String,
    pub label: String,
    pub param_map: Vec<(String, String)>,
    pub prompt_options: bool,
}

impl RowAction {
    pub fn new(action_id: impl Into<String>) -> Self {
        Self {
            action_id: action_id.into(),
            label: DEFAULT_ROW_LABEL.to_string(),
            param_map: Vec::new(),
            prompt_options: false,
        }
    }

    pub fn label(mut self, label: impl Into<String>) -> Self {
        self.label = label.into();
        self
    }

    pub fn param(mut self, key: impl Into<String>, value: impl Into<String>) -> Self {
        self.param_map.push((key.into(), value.into()));
        self
    }

    pub fn prompt_options(mut self) -> Self {
        self.prompt_options = true;
        self
    }

    /// Render exactly like Python's `RowAction.to_dict()`.
    pub fn to_json(&self) -> Value {
        let mut map = Map::new();
        map.insert("action_id".to_string(), json!(self.action_id));
        map.insert("label".to_string(), json!(self.label));
        let params: Map<String, Value> = self
            .param_map
            .iter()
            .map(|(key, value)| (key.clone(), json!(value)))
            .collect();
        map.insert("param_map".to_string(), Value::Object(params));
        if self.prompt_options {
            map.insert("prompt_options".to_string(), json!(true));
        }
        Value::Object(map)
    }
}

impl Serialize for RowAction {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.to_json().serialize(serializer)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_label_and_empty_param_map() {
        assert_eq!(
            RowAction::new("details").to_json(),
            json!({"action_id": "details", "label": "Xem chi tiết", "param_map": {}})
        );
    }

    #[test]
    fn prompt_options_is_only_present_when_enabled() {
        let action = RowAction::new("details")
            .label("Chi tiết")
            .param("cve_id", "CVE-2026-1")
            .prompt_options();
        assert_eq!(
            action.to_json(),
            json!({
                "action_id": "details",
                "label": "Chi tiết",
                "param_map": {"cve_id": "CVE-2026-1"},
                "prompt_options": true,
            })
        );
    }
}
