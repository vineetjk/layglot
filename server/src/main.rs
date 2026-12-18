//! layglot-server: hosts the Layglot engine on a network.
//!
//! The server is written in Rust for the long-running parts: many people uploading at once,
//! large files streamed straight to disk, progress fanned out to every open browser, access
//! control and clean-up. The translation itself is done by the Layglot engine (Python, with
//! its own Rust scanner), started as one child process per document. A crash or a stuck
//! model in one document never takes the server down.

mod config;
mod jobs;
mod routes;
mod web;

use std::process::Stdio;
use std::sync::Arc;
use std::time::Duration;

use clap::Parser;
use serde_json::Value;
use tracing_subscriber::EnvFilter;

use crate::config::Config;
use crate::jobs::Jobs;
use crate::routes::App;

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_env("LAYGLOT_LOG").unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .with_target(false)
        .init();

    let config = Config::parse();
    if let Err(msg) = run(config).await {
        eprintln!("layglot-server: {msg}");
        std::process::exit(1);
    }
}

async fn run(config: Config) -> Result<(), String> {
    web::set_dir(config.web_dir.clone());
    let addr = format!("{}:{}", config.host, config.port);
    let jobs = Jobs::new(config.clone())
        .map_err(|e| format!("cannot use {}: {e}", config.data_dir().display()))?;
    let engine = engine_info(&jobs).await?;

    let local = matches!(config.host.as_str(), "127.0.0.1" | "localhost" | "::1");
    if !local && config.token().is_none() {
        tracing::warn!("serving on the network without an access token; set LAYGLOT_ACCESS_TOKEN or --token to require one");
    }

    let app = Arc::new(App {
        jobs: jobs.clone(),
        engine: engine.clone(),
    });
    let cleaner = jobs.clone();
    tokio::spawn(async move {
        let mut tick = tokio::time::interval(Duration::from_secs(600));
        loop {
            tick.tick().await;
            cleaner.cleanup();
        }
    });

    let listener = tokio::net::TcpListener::bind(&addr)
        .await
        .map_err(|e| format!("cannot listen on {addr}: {e}"))?;
    tracing::info!(
        "Layglot {} (server {}) on http://{addr}  model: {}  OCR: {}  workers: {}",
        engine["version"].as_str().unwrap_or("?"),
        env!("CARGO_PKG_VERSION"),
        engine["model"].as_str().unwrap_or("?"),
        if engine["ocr"].as_bool().unwrap_or(false) {
            "on"
        } else {
            "off"
        },
        config.workers.max(1),
    );
    axum::serve(listener, routes::router(app))
        .with_graceful_shutdown(shutdown())
        .await
        .map_err(|e| e.to_string())
}

/// Ask the engine what it is set up with (model, OCR, target language). This also checks
/// at start-up that Python and the layglot package can be found.
async fn engine_info(jobs: &Jobs) -> Result<Value, String> {
    let python = &jobs.config.python;
    let out = jobs
        .engine(&["info"])
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
        .await
        .map_err(|e| format!("cannot start {python}: {e}. Set LAYGLOT_PYTHON to the Python that has layglot installed."))?;
    let text = String::from_utf8_lossy(&out.stdout);
    text.lines()
        .rev()
        .find_map(|l| serde_json::from_str::<Value>(l).ok().filter(Value::is_object))
        .ok_or_else(|| {
            let err = String::from_utf8_lossy(&out.stderr);
            let last = err.lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("no output");
            format!("the Layglot engine did not start with {python} ({last}). Install it with `pip install layglot` or point LAYGLOT_PYTHON at the right Python.")
        })
}

async fn shutdown() {
    let ctrl_c = async {
        let _ = tokio::signal::ctrl_c().await;
    };
    #[cfg(unix)]
    let term = async {
        if let Ok(mut s) = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        {
            s.recv().await;
        }
    };
    #[cfg(not(unix))]
    let term = std::future::pending::<()>();
    tokio::select! {
        _ = ctrl_c => {},
        _ = term => {},
    }
    tracing::info!("shutting down");
}
