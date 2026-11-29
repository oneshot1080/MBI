//! Registration and one-time credential claim payloads.
//!
//! The SDK does not pick an HTTP client: it produces the exact request the MBI
//! Plugin Hub expects, so `reqwest`, `hyper` or a test double can send it.

use serde_json::{json, Map, Value};

use crate::manifest::Manifest;

/// `POST {mbi_url}/api/plugins/register`
#[derive(Debug, Clone)]
pub struct RegistrationRequest {
    pub plugin_id: String,
    pub base_url: String,
    pub invite_code: String,
    pub manifest: Manifest,
    pub local_path: Option<String>,
    pub local_command: Option<String>,
}

impl RegistrationRequest {
    pub fn new(
        plugin_id: impl Into<String>,
        base_url: impl Into<String>,
        manifest: Manifest,
    ) -> Self {
        Self {
            plugin_id: plugin_id.into(),
            base_url: base_url.into(),
            invite_code: String::new(),
            manifest,
            local_path: None,
            local_command: None,
        }
    }

    pub fn invite_code(mut self, invite_code: impl Into<String>) -> Self {
        self.invite_code = invite_code.into();
        self
    }

    pub fn local_runtime(
        mut self,
        local_path: impl Into<String>,
        local_command: impl Into<String>,
    ) -> Self {
        self.local_path = Some(local_path.into());
        self.local_command = Some(local_command.into());
        self
    }

    /// Headers Python's SDK sends: an idempotency key plus the optional invite code.
    pub fn headers(&self) -> Vec<(String, String)> {
        let mut headers = vec![(
            "Idempotency-Key".to_string(),
            format!("register-{}", self.plugin_id),
        )];
        if !self.invite_code.is_empty() {
            headers.push(("X-Plugin-Invite-Code".to_string(), self.invite_code.clone()));
        }
        headers
    }

    /// Request body, identical to Python's `register()` payload.
    pub fn to_json(&self) -> Value {
        let mut body = Map::new();
        body.insert("plugin_id".to_string(), json!(self.plugin_id));
        body.insert("base_url".to_string(), json!(self.base_url));
        body.insert("invite_code".to_string(), json!(self.invite_code));
        body.insert("manifest".to_string(), self.manifest.to_json());
        if let Some(local_path) = &self.local_path {
            body.insert("local_path".to_string(), json!(local_path));
            if let Some(local_command) = &self.local_command {
                body.insert("local_command".to_string(), json!(local_command));
            }
        }
        Value::Object(body)
    }
}

/// Path of the one-shot claim call for a registration id.
pub fn claim_path(registration_id: &str) -> String {
    format!("/api/plugins/register/{registration_id}/claim")
}

/// Body of the one-shot claim call.
pub fn claim_body(claim_secret: &str) -> Value {
    json!({ "claim_secret": claim_secret })
}

/// Credentials returned by a successful claim; store them like a password.
#[derive(Clone, PartialEq, Eq)]
pub struct Credentials {
    pub mbi_api_key: String,
    pub invoke_secret: String,
    pub username: String,
}

impl Credentials {
    /// Parse a claim response, ignoring anything that is not a full credential pair.
    pub fn from_claim_response(body: &Value, plugin_id: &str) -> Option<Self> {
        let api_key = body.get("mbi_api_key").and_then(Value::as_str)?;
        let invoke_secret = body.get("invoke_secret").and_then(Value::as_str)?;
        if api_key.is_empty() || invoke_secret.is_empty() {
            return None;
        }
        let username = body
            .get("username")
            .and_then(Value::as_str)
            .filter(|value| !value.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| format!("plugin:{plugin_id}"));
        Some(Self {
            mbi_api_key: api_key.to_string(),
            invoke_secret: invoke_secret.to_string(),
            username,
        })
    }
}

impl std::fmt::Debug for Credentials {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Credentials")
            .field("mbi_api_key", &"<redacted>")
            .field("invoke_secret", &"<redacted>")
            .field("username", &self.username)
            .finish()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::manifest::{ActionSpec, Manifest, SDK_VERSION};
    use serde_json::json;

    fn manifest() -> Manifest {
        Manifest {
            plugin_id: "demo".to_string(),
            name: "Demo".to_string(),
            version: "1.0.0".to_string(),
            description: String::new(),
            config_schema: Vec::new(),
            actions: vec![ActionSpec::new("ping")],
            local_runtime: None,
        }
    }

    #[test]
    fn registration_payload_matches_the_python_shape() {
        let request = RegistrationRequest::new("demo", "http://127.0.0.1:9101", manifest())
            .invite_code("invite-1");
        let body = request.to_json();
        assert_eq!(body["plugin_id"], json!("demo"));
        assert_eq!(body["invite_code"], json!("invite-1"));
        assert_eq!(body["manifest"]["sdk_version"], json!(SDK_VERSION));
        assert!(body.get("local_path").is_none());
        assert_eq!(
            request.headers(),
            vec![
                ("Idempotency-Key".to_string(), "register-demo".to_string()),
                ("X-Plugin-Invite-Code".to_string(), "invite-1".to_string()),
            ]
        );
    }

    #[test]
    fn local_runtime_is_sent_only_when_configured() {
        let request = RegistrationRequest::new("demo", "http://127.0.0.1:9101", manifest())
            .local_runtime("/opt/demo", "python /opt/demo/main.py");
        let body = request.to_json();
        assert_eq!(body["local_path"], json!("/opt/demo"));
        assert_eq!(body["local_command"], json!("python /opt/demo/main.py"));
    }

    #[test]
    fn claim_path_and_body_are_stable() {
        assert_eq!(claim_path("reg-7"), "/api/plugins/register/reg-7/claim");
        assert_eq!(claim_body("s3cret"), json!({"claim_secret": "s3cret"}));
    }

    #[test]
    fn credentials_require_both_secrets_and_default_the_username() {
        let full = json!({"mbi_api_key": "api-1", "invoke_secret": "inv-1"});
        let credentials = Credentials::from_claim_response(&full, "demo").unwrap();
        assert_eq!(credentials.username, "plugin:demo");
        assert_eq!(credentials.invoke_secret, "inv-1");

        assert!(
            Credentials::from_claim_response(&json!({"mbi_api_key": "api-1"}), "demo").is_none()
        );
        assert!(Credentials::from_claim_response(
            &json!({"mbi_api_key": "api-1", "invoke_secret": ""}),
            "demo"
        )
        .is_none());
    }

    #[test]
    fn credentials_debug_output_redacts_secrets() {
        let credentials = Credentials {
            mbi_api_key: "api-1".to_string(),
            invoke_secret: "inv-1".to_string(),
            username: "plugin:demo".to_string(),
        };
        let rendered = format!("{credentials:?}");
        assert!(!rendered.contains("api-1"));
        assert!(!rendered.contains("inv-1"));
        assert!(rendered.contains("plugin:demo"));
    }
}
