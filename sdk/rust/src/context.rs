//! Execution context handed to every action invocation.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

/// Mirrors Python's `ActionContext`; every field tolerates a missing value.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct ActionContext {
    #[serde(default)]
    pub run_id: String,
    #[serde(default)]
    pub action_id: String,
    #[serde(default)]
    pub profile_id: String,
    #[serde(default)]
    pub config: Map<String, Value>,
    #[serde(default)]
    pub inputs: Map<String, Value>,
    #[serde(default)]
    pub context: Map<String, Value>,
    #[serde(default)]
    pub callback_url: String,
    #[serde(default)]
    pub idempotency_key: String,
}

impl ActionContext {
    /// Convenience accessor for an input rendered as a string.
    pub fn input_str(&self, key: &str) -> Option<&str> {
        self.inputs.get(key).and_then(Value::as_str)
    }

    /// Convenience accessor for a config value rendered as a string.
    pub fn config_str(&self, key: &str) -> Option<&str> {
        self.config.get(key).and_then(Value::as_str)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn missing_fields_fall_back_to_defaults() {
        let ctx: ActionContext = serde_json::from_value(json!({"run_id": "r-1"})).unwrap();
        assert_eq!(ctx.run_id, "r-1");
        assert_eq!(ctx.profile_id, "");
        assert!(ctx.inputs.is_empty());
    }

    #[test]
    fn accessors_read_inputs_and_config() {
        let ctx: ActionContext = serde_json::from_value(json!({
            "inputs": {"query": "log4j"},
            "config": {"api_key": "secret"},
        }))
        .unwrap();
        assert_eq!(ctx.input_str("query"), Some("log4j"));
        assert_eq!(ctx.config_str("api_key"), Some("secret"));
        assert_eq!(ctx.input_str("absent"), None);
    }
}
