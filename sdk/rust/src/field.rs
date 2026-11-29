//! Config/input field descriptor rendered by the MBI Web Console forms.

use serde::ser::{Serialize, Serializer};
use serde_json::{json, Map, Value};

/// One input or config field.
///
/// `Field::new("key")` matches Python's `Field(key=...)`: a required-optional
/// string field labelled with its own key.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Field {
    pub key: String,
    pub label: String,
    pub kind: String,
    pub required: bool,
    pub default: Option<Value>,
    pub options: Vec<String>,
    pub description: String,
    pub secret: bool,
}

impl Field {
    pub fn new(key: impl Into<String>) -> Self {
        Self {
            key: key.into(),
            label: String::new(),
            kind: "string".to_string(),
            required: false,
            default: None,
            options: Vec::new(),
            description: String::new(),
            secret: false,
        }
    }

    /// Override the rendered label (defaults to the key).
    pub fn label(mut self, label: impl Into<String>) -> Self {
        self.label = label.into();
        self
    }

    /// `string | number | integer | boolean | select | secret | textarea`.
    pub fn kind(mut self, kind: impl Into<String>) -> Self {
        self.kind = kind.into();
        self
    }

    pub fn required(mut self) -> Self {
        self.required = true;
        self
    }

    pub fn default_value(mut self, value: impl Into<Value>) -> Self {
        self.default = Some(value.into());
        self
    }

    pub fn options<I, S>(mut self, options: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        self.options = options.into_iter().map(Into::into).collect();
        self
    }

    pub fn description(mut self, description: impl Into<String>) -> Self {
        self.description = description.into();
        self
    }

    /// Mark the value as a secret; the effective `type` becomes `"secret"`.
    pub fn secret(mut self) -> Self {
        self.secret = true;
        self
    }

    /// Render exactly like Python's `Field.to_dict()`.
    pub fn to_json(&self) -> Value {
        let mut map = Map::new();
        let effective_type = if self.secret {
            "secret"
        } else {
            self.kind.as_str()
        };
        let label = if self.label.is_empty() {
            &self.key
        } else {
            &self.label
        };
        map.insert("key".to_string(), json!(self.key));
        map.insert("label".to_string(), json!(label));
        map.insert("type".to_string(), json!(effective_type));
        map.insert("required".to_string(), json!(self.required));
        if let Some(default) = &self.default {
            map.insert("default".to_string(), default.clone());
        }
        if !self.options.is_empty() {
            map.insert("options".to_string(), json!(self.options));
        }
        if !self.description.is_empty() {
            map.insert("description".to_string(), json!(self.description));
        }
        if self.secret || self.kind == "secret" {
            map.insert("secret".to_string(), json!(true));
        }
        Value::Object(map)
    }
}

impl Serialize for Field {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.to_json().serialize(serializer)
    }
}

/// Render a field list the way both SDKs embed it in `config_schema`/`input_schema`.
pub(crate) fn fields_to_json(fields: &[Field]) -> Value {
    Value::Array(fields.iter().map(Field::to_json).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn minimal_field_matches_python_shape() {
        assert_eq!(
            Field::new("api_key").to_json(),
            json!({"key": "api_key", "label": "api_key", "type": "string", "required": false})
        );
    }

    #[test]
    fn secret_field_forces_type_and_flag() {
        let field = Field::new("token").label("Bot token").required().secret();
        assert_eq!(
            field.to_json(),
            json!({
                "key": "token",
                "label": "Bot token",
                "type": "secret",
                "required": true,
                "secret": true,
            })
        );
    }

    #[test]
    fn select_field_keeps_options_and_default() {
        let field = Field::new("mode")
            .kind("select")
            .default_value("fast")
            .options(["fast", "slow"])
            .description("Chọn tốc độ");
        assert_eq!(
            field.to_json(),
            json!({
                "key": "mode",
                "label": "mode",
                "type": "select",
                "required": false,
                "default": "fast",
                "options": ["fast", "slow"],
                "description": "Chọn tốc độ",
            })
        );
    }
}
