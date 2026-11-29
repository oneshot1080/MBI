//! Plugin registry and the framework-agnostic request dispatcher.
//!
//! The dispatcher is pure: it takes a [`Request`] and returns a [`Response`], so the
//! same protocol code backs the `server` feature and any test harness.

use std::sync::Mutex;

use serde_json::{json, Map, Value};

use crate::auth::verify_bearer;
use crate::context::ActionContext;
use crate::field::Field;
use crate::idempotency::IdempotencyCache;
use crate::manifest::{ActionSpec, LocalRuntime, Manifest};

/// Anything that can answer one action invocation.
pub trait ActionHandler: Send + Sync {
    fn invoke(&self, ctx: &ActionContext) -> crate::result::PluginResult;
}

impl<F> ActionHandler for F
where
    F: Fn(&ActionContext) -> crate::result::PluginResult + Send + Sync,
{
    fn invoke(&self, ctx: &ActionContext) -> crate::result::PluginResult {
        self(ctx)
    }
}

/// Hands an async action off to the embedder's runtime; the SDK answers 202.
pub trait AsyncDispatcher: Send + Sync {
    fn dispatch(&self, action_id: &str, ctx: ActionContext);
}

/// Minimal HTTP request the dispatcher understands.
#[derive(Debug, Clone, Default)]
pub struct Request {
    pub method: String,
    pub path: String,
    headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl Request {
    pub fn new(method: impl Into<String>, path: impl Into<String>) -> Self {
        Self {
            method: method.into(),
            path: path.into(),
            headers: Vec::new(),
            body: Vec::new(),
        }
    }

    pub fn header(mut self, name: impl Into<String>, value: impl Into<String>) -> Self {
        self.headers.push((name.into(), value.into()));
        self
    }

    pub fn body(mut self, body: impl Into<Vec<u8>>) -> Self {
        self.body = body.into();
        self
    }

    /// Case-insensitive header lookup, like every HTTP server.
    pub fn get_header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(key, _)| key.eq_ignore_ascii_case(name))
            .map(|(_, value)| value.as_str())
    }
}

/// HTTP response produced by [`Plugin::handle`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Response {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: String,
}

impl Response {
    pub fn json(status: u16, payload: &Value) -> Self {
        Self {
            status,
            headers: vec![("content-type".to_string(), "application/json".to_string())],
            body: payload.to_string(),
        }
    }

    pub fn with_header(mut self, name: impl Into<String>, value: impl Into<String>) -> Self {
        self.headers.push((name.into(), value.into()));
        self
    }

    pub fn body_json(&self) -> Value {
        serde_json::from_str(&self.body).unwrap_or(Value::Null)
    }
}

struct Registration {
    spec: ActionSpec,
    handler: Box<dyn ActionHandler>,
}

/// Builder for [`Plugin`]; mirrors the Python constructor arguments.
pub struct PluginBuilder {
    plugin_id: String,
    name: String,
    version: String,
    description: String,
    config_schema: Vec<Field>,
    local_runtime: Option<LocalRuntime>,
    invoke_secret: String,
    mbi_api_key: String,
    require_auth: bool,
    idempotency_cache_size: usize,
}

impl PluginBuilder {
    pub fn version(mut self, version: impl Into<String>) -> Self {
        self.version = version.into();
        self
    }

    pub fn description(mut self, description: impl Into<String>) -> Self {
        self.description = description.into();
        self
    }

    pub fn config_field(mut self, field: Field) -> Self {
        self.config_schema.push(field);
        self
    }

    pub fn local_runtime(mut self, local_runtime: LocalRuntime) -> Self {
        self.local_runtime = Some(local_runtime);
        self
    }

    /// Credential handed out by the claim step; without it every invoke is 401.
    pub fn invoke_secret(mut self, secret: impl Into<String>) -> Self {
        self.invoke_secret = secret.into();
        self
    }

    /// API key from the claim step; only used for `/mbi/health`'s `claimed` flag.
    pub fn mbi_api_key(mut self, mbi_api_key: impl Into<String>) -> Self {
        self.mbi_api_key = mbi_api_key.into();
        self
    }

    /// Apply both halves of a successful claim at once.
    pub fn credentials(mut self, credentials: &crate::registration::Credentials) -> Self {
        self.invoke_secret = credentials.invoke_secret.clone();
        self.mbi_api_key = credentials.mbi_api_key.clone();
        self
    }

    pub fn require_auth(mut self, require_auth: bool) -> Self {
        self.require_auth = require_auth;
        self
    }

    pub fn idempotency_cache_size(mut self, size: usize) -> Self {
        self.idempotency_cache_size = size;
        self
    }

    pub fn build(self) -> Plugin {
        Plugin {
            manifest: Manifest {
                plugin_id: self.plugin_id,
                name: self.name,
                version: self.version,
                description: self.description,
                config_schema: self.config_schema,
                actions: Vec::new(),
                local_runtime: self.local_runtime,
            },
            actions: Vec::new(),
            invoke_secret: self.invoke_secret,
            mbi_api_key: self.mbi_api_key,
            require_auth: self.require_auth,
            dispatcher: None,
            cache: Mutex::new(IdempotencyCache::new(self.idempotency_cache_size)),
        }
    }
}

/// A plugin instance: manifest plus the action table it can execute.
pub struct Plugin {
    manifest: Manifest,
    actions: Vec<Registration>,
    invoke_secret: String,
    mbi_api_key: String,
    require_auth: bool,
    dispatcher: Option<Box<dyn AsyncDispatcher>>,
    cache: Mutex<IdempotencyCache>,
}

impl Plugin {
    pub fn builder(plugin_id: impl Into<String>, name: impl Into<String>) -> PluginBuilder {
        PluginBuilder {
            plugin_id: plugin_id.into(),
            name: name.into(),
            version: "1.0.0".to_string(),
            description: String::new(),
            config_schema: Vec::new(),
            local_runtime: None,
            invoke_secret: String::new(),
            mbi_api_key: String::new(),
            require_auth: true,
            idempotency_cache_size: 256,
        }
    }

    pub fn add_action<H>(&mut self, spec: ActionSpec, handler: H)
    where
        H: Fn(&ActionContext) -> crate::result::PluginResult + Send + Sync + 'static,
    {
        self.manifest.actions.push(spec.clone());
        self.actions.push(Registration {
            spec,
            handler: Box::new(handler),
        });
    }

    /// Register the runtime that receives `mode = "async"` invocations.
    pub fn set_async_dispatcher(&mut self, dispatcher: Box<dyn AsyncDispatcher>) {
        self.dispatcher = Some(dispatcher);
    }

    pub fn set_invoke_secret(&mut self, secret: impl Into<String>) {
        self.invoke_secret = secret.into();
    }

    /// Advertise where the plugin runs locally (adds `manifest.local_runtime`).
    pub fn set_local_runtime(&mut self, local_runtime: LocalRuntime) {
        self.manifest.local_runtime = Some(local_runtime);
    }

    pub fn set_mbi_api_key(&mut self, mbi_api_key: impl Into<String>) {
        self.mbi_api_key = mbi_api_key.into();
    }

    /// Store both halves of a claim response.
    pub fn set_credentials(&mut self, credentials: &crate::registration::Credentials) {
        self.invoke_secret = credentials.invoke_secret.clone();
        self.mbi_api_key = credentials.mbi_api_key.clone();
    }

    /// `true` when both credentials are known, as reported by `/mbi/health`.
    /// Python needs `invoke_secret` **and** `mbi_api_key`; so does this.
    pub fn is_claimed(&self) -> bool {
        !self.invoke_secret.is_empty() && !self.mbi_api_key.is_empty()
    }

    pub fn plugin_id(&self) -> &str {
        &self.manifest.plugin_id
    }

    /// `GET /mbi/manifest`
    pub fn manifest(&self) -> Value {
        self.manifest.to_json()
    }

    /// `GET /mbi/health`
    pub fn health(&self) -> Value {
        json!({
            "status": "ok",
            "plugin_id": self.manifest.plugin_id,
            "version": self.manifest.version,
            "sdk_version": crate::manifest::SDK_VERSION,
            "claimed": self.is_claimed(),
        })
    }

    /// Route one HTTP request through the protocol.
    pub fn handle(&self, request: &Request) -> Response {
        match (request.method.as_str(), request.path.as_str()) {
            ("GET", "/mbi/health") => Response::json(200, &self.health()),
            ("GET", "/mbi/manifest") => Response::json(200, &self.manifest()),
            ("POST", path) => match action_id_from_path(path) {
                Some(action_id) => self.invoke(action_id, request),
                None => Response::json(404, &json!({"error": "not found"})),
            },
            _ => Response::json(404, &json!({"error": "not found"})),
        }
    }

    fn invoke(&self, action_id: &str, request: &Request) -> Response {
        if self.require_auth
            && !verify_bearer(request.get_header("authorization"), &self.invoke_secret)
        {
            return Response::json(
                401,
                &json!({"error": "Unauthorized: invalid invoke_secret"}),
            );
        }

        let Some(registration) = self.actions.iter().find(|a| a.spec.id == action_id) else {
            return Response::json(
                404,
                &json!({"status": "failed", "error": format!("Unknown action: {action_id}")}),
            );
        };

        let idempotency_key = request
            .get_header("idempotency-key")
            .unwrap_or("")
            .trim()
            .to_string();
        if !idempotency_key.is_empty() {
            let cached = self
                .cache
                .lock()
                .expect("idempotency cache poisoned")
                .get(&idempotency_key);
            if let Some(cached) = cached {
                return Response {
                    status: cached.status,
                    headers: vec![
                        ("content-type".to_string(), "application/json".to_string()),
                        ("X-Idempotency-Replayed".to_string(), "true".to_string()),
                    ],
                    body: cached.body,
                };
            }
        }

        let body: Map<String, Value> = match parse_object_body(&request.body) {
            Ok(body) => body,
            Err(response) => return response,
        };

        let ctx = ActionContext {
            run_id: first_string(&body, "run_id")
                .or_else(|| request.get_header("x-mbi-run-id").map(str::to_string))
                .unwrap_or_default(),
            action_id: action_id.to_string(),
            profile_id: first_string(&body, "profile_id").unwrap_or_else(|| "mti".to_string()),
            config: object_field(&body, "config"),
            inputs: object_field(&body, "inputs"),
            context: object_field(&body, "context"),
            callback_url: request
                .get_header("x-mbi-callback-url")
                .unwrap_or("")
                .trim()
                .to_string(),
            idempotency_key: idempotency_key.clone(),
        };

        if registration.spec.is_async() {
            let Some(dispatcher) = &self.dispatcher else {
                return Response::json(
                    500,
                    &json!({
                        "status": "failed",
                        "error": "no async dispatcher configured",
                    }),
                );
            };
            let accepted = json!({
                "status": "accepted",
                "summary": format!("Đang xử lý bất đồng bộ '{action_id}'..."),
            });
            dispatcher.dispatch(action_id, ctx);
            let response = Response::json(202, &accepted);
            self.remember(&idempotency_key, &response);
            return response;
        }

        let result = registration.handler.invoke(&ctx);
        let response = Response::json(200, &result.to_payload());
        self.remember(&idempotency_key, &response);
        response
    }

    fn remember(&self, key: &str, response: &Response) {
        if key.is_empty() {
            return;
        }
        self.cache.lock().expect("idempotency cache poisoned").put(
            key,
            response.status,
            response.body.clone(),
        );
    }
}

fn action_id_from_path(path: &str) -> Option<&str> {
    let rest = path.strip_prefix("/mbi/actions/")?;
    let action_id = rest.strip_suffix("/invoke")?;
    if action_id.is_empty() || action_id.contains('/') {
        return None;
    }
    Some(action_id)
}

fn parse_object_body(body: &[u8]) -> Result<Map<String, Value>, Response> {
    if body.is_empty() {
        return Ok(Map::new());
    }
    match serde_json::from_slice::<Value>(body) {
        Ok(Value::Object(map)) => Ok(map),
        Ok(_) => Err(Response::json(
            400,
            &json!({"status": "failed", "error": "Invalid JSON body"}),
        )),
        Err(_) => Ok(Map::new()),
    }
}

fn first_string(body: &Map<String, Value>, key: &str) -> Option<String> {
    body.get(key).and_then(|value| match value {
        Value::String(text) if !text.is_empty() => Some(text.clone()),
        _ => None,
    })
}

fn object_field(body: &Map<String, Value>, key: &str) -> Map<String, Value> {
    body.get(key)
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::result::PluginResult;

    fn plugin() -> Plugin {
        let mut plugin = Plugin::builder("demo", "Demo")
            .invoke_secret("s3cret")
            .mbi_api_key("api-1")
            .build();
        plugin.add_action(ActionSpec::new("ping"), |ctx| {
            PluginResult::json(json!({"pong": ctx.run_id}), "ok")
        });
        plugin.add_action(ActionSpec::new("slow").mode("async"), |_ctx| {
            PluginResult::json(json!({}), "")
        });
        plugin
    }

    #[test]
    fn health_reports_claim_state_and_versions() {
        let response = plugin().handle(&Request::new("GET", "/mbi/health"));
        assert_eq!(response.status, 200);
        let body = response.body_json();
        assert_eq!(body["status"], json!("ok"));
        assert_eq!(body["plugin_id"], json!("demo"));
        assert_eq!(body["sdk_version"], json!("1.2.0"));
        assert_eq!(body["claimed"], json!(true));
    }

    #[test]
    fn manifest_route_serves_the_declared_actions() {
        let response = plugin().handle(&Request::new("GET", "/mbi/manifest"));
        assert_eq!(response.status, 200);
        assert_eq!(response.body_json()["actions"][0]["id"], json!("ping"));
    }

    #[test]
    fn invoke_without_bearer_token_is_401() {
        let response =
            plugin().handle(&Request::new("POST", "/mbi/actions/ping/invoke").body(b"{}".to_vec()));
        assert_eq!(response.status, 401);
    }

    #[test]
    fn unknown_action_is_404_after_auth() {
        let response = plugin().handle(
            &Request::new("POST", "/mbi/actions/nope/invoke")
                .header("Authorization", "Bearer s3cret")
                .body(b"{}".to_vec()),
        );
        assert_eq!(response.status, 404);
        assert_eq!(response.body_json()["error"], json!("Unknown action: nope"));
    }

    #[test]
    fn sync_invoke_returns_the_handler_payload() {
        let response = plugin().handle(
            &Request::new("POST", "/mbi/actions/ping/invoke")
                .header("Authorization", "Bearer s3cret")
                .body(br#"{"run_id": "r-9"}"#.to_vec()),
        );
        assert_eq!(response.status, 200);
        let body = response.body_json();
        assert_eq!(body["status"], json!("succeeded"));
        assert_eq!(body["output"], json!({"pong": "r-9"}));
    }

    #[test]
    fn run_id_falls_back_to_the_mbi_header() {
        let response = plugin().handle(
            &Request::new("POST", "/mbi/actions/ping/invoke")
                .header("Authorization", "Bearer s3cret")
                .header("X-MBI-Run-Id", "hdr-1")
                .body(b"{}".to_vec()),
        );
        assert_eq!(response.body_json()["output"], json!({"pong": "hdr-1"}));
    }

    #[test]
    fn non_object_body_is_400() {
        let response = plugin().handle(
            &Request::new("POST", "/mbi/actions/ping/invoke")
                .header("Authorization", "Bearer s3cret")
                .body(b"[1,2]".to_vec()),
        );
        assert_eq!(response.status, 400);
    }

    #[test]
    fn async_action_without_dispatcher_fails_loudly() {
        let response = plugin().handle(
            &Request::new("POST", "/mbi/actions/slow/invoke")
                .header("Authorization", "Bearer s3cret")
                .body(b"{}".to_vec()),
        );
        assert_eq!(response.status, 500);
        assert_eq!(
            response.body_json()["error"],
            json!("no async dispatcher configured")
        );
    }

    #[test]
    fn repeated_idempotency_key_replays_the_first_answer() {
        let plugin = plugin();
        let request = || {
            Request::new("POST", "/mbi/actions/ping/invoke")
                .header("Authorization", "Bearer s3cret")
                .header("Idempotency-Key", "k-1")
                .body(br#"{"run_id": "first"}"#.to_vec())
        };
        let first = plugin.handle(&request());
        let second = plugin.handle(&request());
        assert_eq!(first.status, second.status);
        assert_eq!(first.body, second.body);
        assert!(second
            .headers
            .iter()
            .any(|(k, v)| k == "X-Idempotency-Replayed" && v == "true"));
    }

    #[test]
    fn action_path_must_be_a_single_segment() {
        assert_eq!(
            action_id_from_path("/mbi/actions/ping/invoke"),
            Some("ping")
        );
        assert_eq!(action_id_from_path("/mbi/actions//invoke"), None);
        assert_eq!(action_id_from_path("/mbi/actions/a/b/invoke"), None);
        assert_eq!(action_id_from_path("/mbi/actions/ping"), None);
    }
}
