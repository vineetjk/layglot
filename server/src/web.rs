//! The web client. A copy is built into the binary; `--web-dir` serves a folder instead.

use std::path::{Component, PathBuf};
use std::sync::OnceLock;

use axum::body::Body;
use axum::http::{header, StatusCode, Uri};
use axum::response::{IntoResponse, Response};
use rust_embed::Embed;

#[derive(Embed)]
#[folder = "../src/layglot/web/"]
struct Bundled;

static WEB_DIR: OnceLock<Option<PathBuf>> = OnceLock::new();

pub fn set_dir(dir: Option<PathBuf>) {
    let _ = WEB_DIR.set(dir);
}

pub async fn serve(uri: Uri) -> Response {
    let path = uri.path().trim_start_matches('/');
    if path.starts_with("api/") {
        return (
            StatusCode::NOT_FOUND,
            axum::Json(serde_json::json!({"detail": "Not Found"})),
        )
            .into_response();
    }
    let path = if path.is_empty() || path.ends_with('/') {
        format!("{path}index.html")
    } else {
        path.to_string()
    };
    match load(&path).await {
        Some(bytes) => {
            let mime = mime_guess::from_path(&path).first_or_octet_stream();
            (
                [(header::CONTENT_TYPE, mime.as_ref().to_string())],
                Body::from(bytes),
            )
                .into_response()
        }
        None => (StatusCode::NOT_FOUND, "Not found").into_response(),
    }
}

async fn load(path: &str) -> Option<Vec<u8>> {
    match WEB_DIR.get().and_then(Option::as_ref) {
        Some(dir) => {
            let rel = PathBuf::from(path);
            if rel.components().any(|c| !matches!(c, Component::Normal(_))) {
                return None;
            }
            tokio::fs::read(dir.join(rel)).await.ok()
        }
        None => Bundled::get(path).map(|f| f.data.into_owned()),
    }
}
