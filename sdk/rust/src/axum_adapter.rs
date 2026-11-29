//! `axum` adapter (feature `server`): the three protocol routes over the dispatcher.

use std::sync::Arc;

use axum::body::Bytes;
use axum::extract::{Path, State};
use axum::http::{HeaderMap, Method, StatusCode, Uri};
use axum::response::{IntoResponse, Response as AxumResponse};
use axum::routing::{get, post};
use axum::Router;

use crate::plugin::{Plugin, Request, Response};

/// Build a router serving `GET /mbi/health`, `GET /mbi/manifest` and
/// `POST /mbi/actions/{action_id}/invoke`.
pub fn router(plugin: Arc<Plugin>) -> Router {
    Router::new()
        .route("/mbi/health", get(health))
        .route("/mbi/manifest", get(manifest))
        .route("/mbi/actions/{action_id}/invoke", post(invoke))
        .with_state(plugin)
}

async fn health(State(plugin): State<Arc<Plugin>>) -> AxumResponse {
    to_axum(plugin.handle(&Request::new("GET", "/mbi/health")))
}

async fn manifest(State(plugin): State<Arc<Plugin>>) -> AxumResponse {
    to_axum(plugin.handle(&Request::new("GET", "/mbi/manifest")))
}

async fn invoke(
    State(plugin): State<Arc<Plugin>>,
    Path(action_id): Path<String>,
    method: Method,
    uri: Uri,
    headers: HeaderMap,
    body: Bytes,
) -> AxumResponse {
    let mut request = Request::new(method.as_str(), uri.path()).body(body.to_vec());
    for (name, value) in headers.iter() {
        if let Ok(value) = value.to_str() {
            request = request.header(name.as_str(), value);
        }
    }
    request.path = format!("/mbi/actions/{action_id}/invoke");
    to_axum(plugin.handle(&request))
}

fn to_axum(response: Response) -> AxumResponse {
    let status = StatusCode::from_u16(response.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    let mut builder = AxumResponse::builder().status(status);
    for (name, value) in &response.headers {
        builder = builder.header(name.as_str(), value.as_str());
    }
    builder
        .body(axum::body::Body::from(response.body))
        .unwrap_or_else(|_| StatusCode::INTERNAL_SERVER_ERROR.into_response())
}
