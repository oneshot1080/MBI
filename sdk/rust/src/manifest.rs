//! Action specification and the manifest served at `GET /mbi/manifest`.

use serde::ser::{Serialize, Serializer};
use serde_json::{json, Map, Value};

use crate::field::{fields_to_json, Field};
use crate::row_action::RowAction;

/// Protocol revision understood by MBI (`manifest.protocol_version`).
pub const PROTOCOL_VERSION: &str = "1.0";
/// SDK release reported in `manifest.sdk_version`; keep in step with the Python SDK.
pub const SDK_VERSION: &str = "1.2.0";

/// Declared capability of a plugin, as registered with the Plugin Hub.
#[derive(Debug, Clone, PartialEq)]
pub struct ActionSpec {
    pub id: String,
    pub label: String,
    pub description: String,
    pub scope: String,
    pub mode: String,
    pub output_type: String,
    pub input_schema: Vec<Field>,
    pub row_action: Option<RowAction>,
    pub row_actions: Vec<RowAction>,
}

impl ActionSpec {
    pub fn new(id: impl Into<String>) -> Self {
        Self {
            id: id.into(),
            label: String::new(),
            description: String::new(),
            scope: "global".to_string(),
            mode: "sync".to_string(),
            output_type: "json".to_string(),
            input_schema: Vec::new(),
            row_action: None,
            row_actions: Vec::new(),
        }
    }

    pub fn label(mut self, label: impl Into<String>) -> Self {
        self.label = label.into();
        self
    }

    pub fn description(mut self, description: impl Into<String>) -> Self {
        self.description = description.into();
        self
    }

    pub fn scope(mut self, scope: impl Into<String>) -> Self {
        self.scope = scope.into();
        self
    }

    /// `"sync"` (default) or `"async"` (202 + callback delivery).
    pub fn mode(mut self, mode: impl Into<String>) -> Self {
        self.mode = mode.into();
        self
    }

    pub fn output_type(mut self, output_type: impl Into<String>) -> Self {
        self.output_type = output_type.into();
        self
    }

    pub fn field(mut self, field: Field) -> Self {
        self.input_schema.push(field);
        self
    }

    pub fn row_action(mut self, action: RowAction) -> Self {
        self.row_action = Some(action);
        self
    }

    pub fn row_actions<I>(mut self, actions: I) -> Self
    where
        I: IntoIterator<Item = RowAction>,
    {
        self.row_actions = actions.into_iter().collect();
        self
    }

    pub fn is_async(&self) -> bool {
        self.mode.eq_ignore_ascii_case("async")
    }

    /// Render exactly like Python's action spec (`label` falls back to `id`, the
    /// first of `row_actions` also fills `row_action`).
    pub fn to_json(&self) -> Value {
        let mut map = Map::new();
        let label = if self.label.is_empty() {
            &self.id
        } else {
            &self.label
        };
        map.insert("id".to_string(), json!(self.id));
        map.insert("label".to_string(), json!(label));
        map.insert("description".to_string(), json!(self.description));
        map.insert("scope".to_string(), json!(self.scope));
        map.insert("mode".to_string(), json!(self.mode.to_lowercase()));
        map.insert("output_type".to_string(), json!(self.output_type));
        map.insert(
            "input_schema".to_string(),
            fields_to_json(&self.input_schema),
        );
        if let Some(action) = &self.row_action {
            map.insert("row_action".to_string(), action.to_json());
        }
        if !self.row_actions.is_empty() {
            map.insert(
                "row_actions".to_string(),
                Value::Array(self.row_actions.iter().map(RowAction::to_json).collect()),
            );
            if !map.contains_key("row_action") {
                map.insert("row_action".to_string(), self.row_actions[0].to_json());
            }
        }
        Value::Object(map)
    }
}

impl Serialize for ActionSpec {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.to_json().serialize(serializer)
    }
}

/// Optional hint telling MBI where the plugin runs when it is not a remote service.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LocalRuntime {
    pub local_path: String,
    pub local_command: String,
}

impl LocalRuntime {
    pub fn new(local_path: impl Into<String>, local_command: impl Into<String>) -> Self {
        Self {
            local_path: local_path.into(),
            local_command: local_command.into(),
        }
    }

    pub fn to_json(&self) -> Value {
        json!({
            "local_path": self.local_path,
            "local_command": self.local_command,
        })
    }
}

/// The whole `GET /mbi/manifest` document.
#[derive(Debug, Clone, PartialEq)]
pub struct Manifest {
    pub plugin_id: String,
    pub name: String,
    pub version: String,
    pub description: String,
    pub config_schema: Vec<Field>,
    pub actions: Vec<ActionSpec>,
    pub local_runtime: Option<LocalRuntime>,
}

impl Manifest {
    /// Render exactly like Python's `MBIPlugin.manifest()`.
    pub fn to_json(&self) -> Value {
        let mut map = Map::new();
        map.insert("protocol_version".to_string(), json!(PROTOCOL_VERSION));
        map.insert("sdk_version".to_string(), json!(SDK_VERSION));
        map.insert("plugin_id".to_string(), json!(self.plugin_id));
        map.insert("name".to_string(), json!(self.name));
        map.insert("version".to_string(), json!(self.version));
        map.insert("description".to_string(), json!(self.description));
        map.insert(
            "config_schema".to_string(),
            fields_to_json(&self.config_schema),
        );
        map.insert(
            "actions".to_string(),
            Value::Array(self.actions.iter().map(ActionSpec::to_json).collect()),
        );
        if let Some(local_runtime) = &self.local_runtime {
            map.insert("local_runtime".to_string(), local_runtime.to_json());
        }
        Value::Object(map)
    }
}

impl Serialize for Manifest {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.to_json().serialize(serializer)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn action_spec_label_defaults_to_id_and_mode_is_lowercased() {
        let spec = ActionSpec::new("scan").mode("ASYNC");
        let json = spec.to_json();
        assert_eq!(json["label"], json!("scan"));
        assert_eq!(json["mode"], json!("async"));
        assert_eq!(json["scope"], json!("global"));
        assert_eq!(json["output_type"], json!("json"));
        assert_eq!(json["input_schema"], json!([]));
        assert!(spec.is_async());
    }

    #[test]
    fn first_row_action_also_fills_row_action() {
        let spec = ActionSpec::new("scan")
            .row_actions([RowAction::new("first"), RowAction::new("second")]);
        let json = spec.to_json();
        assert_eq!(json["row_action"]["action_id"], json!("first"));
        assert_eq!(json["row_actions"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn manifest_embeds_protocol_and_sdk_version() {
        let manifest = Manifest {
            plugin_id: "demo".to_string(),
            name: "Demo".to_string(),
            version: "1.0.0".to_string(),
            description: String::new(),
            config_schema: Vec::new(),
            actions: vec![ActionSpec::new("ping")],
            local_runtime: None,
        };
        let json = manifest.to_json();
        assert_eq!(json["protocol_version"], json!("1.0"));
        assert_eq!(json["sdk_version"], json!("1.2.0"));
        assert_eq!(json["config_schema"], json!([]));
        assert!(json.get("local_runtime").is_none());
    }
}
