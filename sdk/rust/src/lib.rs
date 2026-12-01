//! Rust SDK for the **MBI Remote Plugin Protocol v1**.
//!
//! Mirrors the Python `mbi_plugin_sdk` JSON contract byte for byte, so a plugin
//! written in Rust is indistinguishable from a Python one as far as the MBI
//! Plugin Hub is concerned.
//!
//! ```no_run
//! use mbi_plugin_sdk::{ActionSpec, Field, Plugin, PluginResult};
//!
//! let mut plugin = Plugin::builder("demo", "Demo Plugin")
//!     .version("1.0.0")
//!     .description("Example")
//!     .build();
//! plugin.add_action(
//!     ActionSpec::new("ping")
//!         .label("Ping")
//!         .field(Field::new("message").label("Message")),
//!     |ctx| PluginResult::json(serde_json::json!({"echo": ctx.inputs.get("message")}), "ok"),
//! );
//!
//! // `plugin.manifest()` is the exact payload served at GET /mbi/manifest.
//! ```

pub mod auth;
pub mod context;
pub mod field;
pub mod idempotency;
pub mod manifest;
pub mod plugin;
pub mod registration;
pub mod result;
pub mod row_action;

#[cfg(feature = "server")]
pub mod axum_adapter;

pub use auth::verify_bearer;
pub use context::ActionContext;
pub use field::Field;
pub use manifest::{ActionSpec, LocalRuntime, Manifest, PROTOCOL_VERSION, SDK_VERSION};
pub use plugin::{ActionHandler, AsyncDispatcher, Plugin, PluginBuilder, Request, Response};
pub use registration::{
    claim_body, claim_path, Credentials, NotificationRequest, RegistrationRequest,
    NOTIFICATIONS_PATH,
};
pub use result::{Column, PluginResult};
pub use row_action::RowAction;
