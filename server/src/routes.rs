//! HTTP API, the same one the Python server offers, so the web client and `layglot
//! translate --server` work against either.

use std::collections::HashMap;
use std::convert::Infallible;
use std::path::Path as FsPath;
use std::sync::Arc;
use std::time::Duration;

use axum::body::Body;
use axum::extract::{DefaultBodyLimit, Multipart, Path, Request, State};
use axum::http::{header, HeaderMap, HeaderValue, StatusCode};
use axum::middleware::{self, Next};
use axum::response::sse::{Event, KeepAlive, Sse};
use axum::response::{IntoResponse, Response};
use axum::routing::get;
use axum::{Json, Router};
use futures_util::stream::{self, Stream};
use serde_json::{json, Value};
use subtle::ConstantTimeEq;
use tokio::io::AsyncWriteExt;

use crate::jobs::{is_terminal, Job, Jobs, Status};
use crate::web;

pub struct App {
    pub jobs: Arc<Jobs>,
    /// What `layglot worker info` reported at start-up.
    pub engine: Value,
}

type Shared = Arc<App>;

pub struct ApiError(StatusCode, String);

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (self.0, Json(json!({"detail": self.1}))).into_response()
    }
}

fn err(code: StatusCode, msg: impl Into<String>) -> ApiError {
    ApiError(code, msg.into())
}

pub fn router(app: Shared) -> Router {
    // The multipart reader enforces the real limit; this only stops bodies far beyond it.
    let body_limit = (app.jobs.config.max_upload_bytes() + 1024 * 1024) as usize;
    Router::new()
        .route("/api/health", get(health))
        .route("/api/info", get(info))
        .route(
            "/api/jobs",
            axum::routing::post(create_job).layer(DefaultBodyLimit::max(body_limit)),
        )
        .route("/api/jobs/{id}", get(get_job).delete(cancel_job))
        .route("/api/jobs/{id}/events", get(events))
        .route("/api/jobs/{id}/pages/{page}/{kind}", get(page_image))
        .route("/api/jobs/{id}/result.pdf", get(result))
        .fallback(web::serve)
        .layer(middleware::from_fn_with_state(app.clone(), check_token))
        .with_state(app)
}

/// Every /api/ path except health and info needs the token, from the Authorization header
/// or a `token` query parameter (EventSource and <img> cannot send headers).
async fn check_token(State(app): State<Shared>, req: Request, next: Next) -> Response {
    let Some(token) = app.jobs.config.token() else {
        return next.run(req).await;
    };
    let path = req.uri().path();
    if !path.starts_with("/api/") || path == "/api/health" || path == "/api/info" {
        return next.run(req).await;
    }
    let from_header = req
        .headers()
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .map(|v| v.strip_prefix("Bearer ").unwrap_or(v).trim().to_string())
        .filter(|v| !v.is_empty());
    let given = from_header.or_else(|| {
        req.uri()
            .query()
            .and_then(|q| serde_urlencoded::from_str::<HashMap<String, String>>(q).ok())
            .and_then(|mut m| m.remove("token"))
    });
    match given {
        Some(g) if bool::from(g.as_bytes().ct_eq(token.as_bytes())) => next.run(req).await,
        _ => err(StatusCode::UNAUTHORIZED, "Access token required").into_response(),
    }
}

async fn health() -> Json<Value> {
    Json(json!({"ok": true, "version": env!("CARGO_PKG_VERSION"), "server": "layglot-server"}))
}

async fn info(State(app): State<Shared>) -> Json<Value> {
    let mut info = app.engine.clone();
    let cfg = &app.jobs.config;
    info["token_required"] = json!(cfg.token().is_some());
    info["max_upload_mb"] = json!(cfg.max_upload_mb);
    info["server"] = json!({"name": "layglot-server", "version": env!("CARGO_PKG_VERSION"), "workers": cfg.workers});
    Json(info)
}

fn clean_name(name: Option<&str>) -> String {
    let base = name
        .unwrap_or("")
        .rsplit(['/', '\\'])
        .next()
        .unwrap_or("")
        .chars()
        .filter(|c| !c.is_control())
        .collect::<String>();
    if base.trim().is_empty() {
        "document.pdf".into()
    } else {
        base
    }
}

async fn create_job(
    State(app): State<Shared>,
    mut form: Multipart,
) -> Result<Json<Value>, ApiError> {
    let jobs = &app.jobs;
    let limit = jobs.config.max_upload_bytes();
    let id = Jobs::new_id();
    let folder = jobs.root.join(&id);
    let remove = |f: &FsPath| {
        let _ = std::fs::remove_dir_all(f);
    };

    let mut field = loop {
        match form.next_field().await {
            Ok(Some(f)) if f.name() == Some("file") => break f,
            Ok(Some(_)) => continue,
            Ok(None) => {
                return Err(err(
                    StatusCode::UNPROCESSABLE_ENTITY,
                    "No file in the upload (field name: file)",
                ))
            }
            Err(e) => return Err(upload_error(e, jobs.config.max_upload_mb)),
        }
    };
    let filename = clean_name(field.file_name());
    tokio::fs::create_dir_all(&folder).await.map_err(|e| {
        err(
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Could not store the upload: {e}"),
        )
    })?;
    let path = folder.join("source.pdf");
    let mut file = tokio::fs::File::create(&path).await.map_err(|e| {
        err(
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Could not store the upload: {e}"),
        )
    })?;
    let mut size: u64 = 0;
    let mut head: Vec<u8> = Vec::new();
    loop {
        let chunk = match field.chunk().await {
            Ok(Some(c)) => c,
            Ok(None) => break,
            Err(e) => {
                remove(&folder);
                return Err(upload_error(e, jobs.config.max_upload_mb));
            }
        };
        if head.len() < 5 {
            head.extend_from_slice(&chunk[..chunk.len().min(5 - head.len())]);
        }
        size += chunk.len() as u64;
        if size > limit {
            remove(&folder);
            return Err(err(
                StatusCode::PAYLOAD_TOO_LARGE,
                format!("File is larger than {} MB", jobs.config.max_upload_mb),
            ));
        }
        if let Err(e) = file.write_all(&chunk).await {
            remove(&folder);
            return Err(err(
                StatusCode::INTERNAL_SERVER_ERROR,
                format!("Could not store the upload: {e}"),
            ));
        }
    }
    let _ = file.flush().await;
    drop(file);
    if head != b"%PDF-" {
        remove(&folder);
        return Err(err(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "Only PDF files are supported in this version",
        ));
    }
    let pages = match jobs.prepare(&folder).await {
        Ok(p) => p,
        Err(msg) => {
            remove(&folder);
            return Err(err(StatusCode::UNPROCESSABLE_ENTITY, msg));
        }
    };
    let job = Job::new(id, filename, folder, pages);
    tracing::info!(job = %job.id, pages, bytes = size, "job queued");
    let summary = job.summary();
    jobs.add(job);
    Ok(Json(summary))
}

fn upload_error(e: axum::extract::multipart::MultipartError, max_mb: u64) -> ApiError {
    if e.status() == StatusCode::PAYLOAD_TOO_LARGE {
        err(
            StatusCode::PAYLOAD_TOO_LARGE,
            format!("File is larger than {max_mb} MB"),
        )
    } else {
        err(e.status(), format!("Upload failed: {}", e.body_text()))
    }
}

fn find(app: &App, id: &str) -> Result<Arc<Job>, ApiError> {
    app.jobs
        .get(id)
        .ok_or_else(|| err(StatusCode::NOT_FOUND, "No such job"))
}

async fn get_job(
    State(app): State<Shared>,
    Path(id): Path<String>,
) -> Result<Json<Value>, ApiError> {
    Ok(Json(find(&app, &id)?.summary()))
}

async fn cancel_job(
    State(app): State<Shared>,
    Path(id): Path<String>,
) -> Result<Json<Value>, ApiError> {
    let job = find(&app, &id)?;
    job.cancel();
    Ok(Json(job.summary()))
}

/// Progress as Server-Sent Events. Earlier events are replayed first, so a client that
/// connects late (or reconnects) sees the whole job.
async fn events(
    State(app): State<Shared>,
    Path(id): Path<String>,
) -> Result<impl IntoResponse, ApiError> {
    let job = find(&app, &id)?;
    let rx = job.subscribe();
    let stream = event_stream(job, rx);
    let mut headers = HeaderMap::new();
    headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-cache"));
    headers.insert("x-accel-buffering", HeaderValue::from_static("no"));
    let sse = Sse::new(stream).keep_alive(
        KeepAlive::new()
            .interval(Duration::from_secs(15))
            .text("keep-alive"),
    );
    Ok((headers, sse))
}

fn event_stream(
    job: Arc<Job>,
    rx: tokio::sync::watch::Receiver<usize>,
) -> impl Stream<Item = Result<Event, Infallible>> {
    struct S {
        job: Arc<Job>,
        rx: tokio::sync::watch::Receiver<usize>,
        seq: usize,
        pending: std::collections::VecDeque<Value>,
        finished: bool,
    }
    let start = S {
        job,
        rx,
        seq: 0,
        pending: Default::default(),
        finished: false,
    };
    stream::unfold(start, |mut s| async move {
        loop {
            if s.finished {
                return None;
            }
            if let Some(event) = s.pending.pop_front() {
                s.finished = is_terminal(&event);
                let data = serde_json::to_string(&event).unwrap_or_default();
                return Some((Ok(Event::default().data(data)), s));
            }
            let fresh = s.job.events_from(s.seq);
            if !fresh.is_empty() {
                s.seq += fresh.len();
                s.pending.extend(fresh);
                continue;
            }
            if s.rx.changed().await.is_err() {
                return None;
            }
        }
    })
}

async fn page_image(
    State(app): State<Shared>,
    Path((id, page, kind)): Path<(String, u32, String)>,
) -> Result<Response, ApiError> {
    let kind = match kind.as_str() {
        "original.png" => "original",
        "translated.png" => "translated",
        _ => return Err(err(StatusCode::NOT_FOUND, "Not found")),
    };
    let job = find(&app, &id)?;
    let path = job.previews().join(format!("{kind}-{page}.png"));
    let bytes = tokio::fs::read(&path)
        .await
        .map_err(|_| err(StatusCode::NOT_FOUND, "Not ready yet"))?;
    Ok((
        [
            (header::CONTENT_TYPE, "image/png"),
            (header::CACHE_CONTROL, "no-store"),
        ],
        Body::from(bytes),
    )
        .into_response())
}

async fn result(State(app): State<Shared>, Path(id): Path<String>) -> Result<Response, ApiError> {
    let job = find(&app, &id)?;
    let path = job.result();
    if job.status() != Status::Done || !path.exists() {
        return Err(err(StatusCode::CONFLICT, "Translation is not finished"));
    }
    let file = tokio::fs::File::open(&path)
        .await
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;
    let len = file.metadata().await.map(|m| m.len()).unwrap_or(0);
    let target = app.engine["target_lang"].as_str().unwrap_or("en");
    let stem = job
        .filename
        .rsplit_once('.')
        .map_or(job.filename.as_str(), |(s, _)| s);
    let name = format!("{stem}.{target}.pdf");
    let body = Body::from_stream(tokio_util_stream(file));
    Ok((
        [
            (header::CONTENT_TYPE, "application/pdf".to_string()),
            (header::CONTENT_LENGTH, len.to_string()),
            (header::CONTENT_DISPOSITION, content_disposition(&name)),
        ],
        body,
    )
        .into_response())
}

/// Stream a file in 64 KB chunks without pulling in tokio-util.
fn tokio_util_stream(file: tokio::fs::File) -> impl Stream<Item = std::io::Result<Vec<u8>>> {
    use tokio::io::AsyncReadExt;
    stream::unfold(Some(file), |file| async move {
        let mut file = file?;
        let mut buf = vec![0u8; 64 * 1024];
        match file.read(&mut buf).await {
            Ok(0) => None,
            Ok(n) => {
                buf.truncate(n);
                Some((Ok(buf), Some(file)))
            }
            Err(e) => Some((Err(e), None)),
        }
    })
}

/// `attachment` with an ASCII fallback name and the real name in RFC 5987 form.
pub fn content_disposition(name: &str) -> String {
    let ascii: String = name
        .chars()
        .map(|c| {
            if c.is_ascii_graphic() && c != '"' && c != '\\' || c == ' ' {
                c
            } else {
                '_'
            }
        })
        .collect();
    let mut encoded = String::new();
    for b in name.as_bytes() {
        if b.is_ascii_alphanumeric() || b"-._~".contains(b) {
            encoded.push(*b as char);
        } else {
            encoded.push_str(&format!("%{b:02X}"));
        }
    }
    format!("attachment; filename=\"{ascii}\"; filename*=UTF-8''{encoded}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_cleaned() {
        assert_eq!(clean_name(Some("../../etc/passwd")), "passwd");
        assert_eq!(clean_name(Some("C:\\docs\\图纸.pdf")), "图纸.pdf");
        assert_eq!(clean_name(None), "document.pdf");
        assert_eq!(clean_name(Some("  ")), "document.pdf");
    }

    #[test]
    fn download_name_is_safe() {
        let h = content_disposition("电气图 \"A\".en.pdf");
        assert!(h.starts_with("attachment; filename=\"___ _A_.en.pdf\""));
        assert!(h.contains("filename*=UTF-8''%E7%94%B5%E6%B0%94%E5%9B%BE%20%22A%22.en.pdf"));
    }
}
