//! Server settings: command-line flags, each with a LAYGLOT_* environment variable.

use std::path::PathBuf;

use clap::Parser;

#[derive(Parser, Debug, Clone)]
#[command(
    name = "layglot-server",
    version,
    about = "Host the Layglot engine on your network: web client, HTTP API and job queue.",
    long_about = "Host the Layglot engine on your network.\n\n\
        The server takes uploads, queues them, streams progress to the web client and the CLI, \
        checks the access token and cleans up old jobs. Each document is translated by the \
        Layglot engine (the Python package) in its own process. Model, OCR and glossary \
        settings are the engine's LAYGLOT_* variables and are passed through unchanged."
)]
pub struct Config {
    /// Address to listen on. Use 0.0.0.0 to serve the whole network.
    #[arg(long, env = "LAYGLOT_HOST", default_value = "127.0.0.1")]
    pub host: String,

    /// Port to listen on.
    #[arg(long, env = "LAYGLOT_PORT", default_value_t = 8000)]
    pub port: u16,

    /// Where uploads, results and the translation cache are kept.
    #[arg(long, env = "LAYGLOT_DATA_DIR")]
    pub data_dir: Option<PathBuf>,

    /// Require this access token for the API and the web client.
    #[arg(long = "token", env = "LAYGLOT_ACCESS_TOKEN", hide_env_values = true)]
    pub access_token: Option<String>,

    /// Documents translated at the same time.
    #[arg(long, env = "LAYGLOT_WORKERS", default_value_t = 2)]
    pub workers: usize,

    /// Largest upload accepted, in MB.
    #[arg(long, env = "LAYGLOT_MAX_UPLOAD_MB", default_value_t = 100)]
    pub max_upload_mb: u64,

    /// Finished jobs are removed after this many hours.
    #[arg(long, env = "LAYGLOT_JOB_TTL_HOURS", default_value_t = 24)]
    pub job_ttl_hours: u64,

    /// Python interpreter that has the layglot package installed.
    #[arg(long, env = "LAYGLOT_PYTHON", default_value = default_python())]
    pub python: String,

    /// Serve the web client from this folder instead of the copy built into the server.
    #[arg(long, env = "LAYGLOT_WEB_DIR")]
    pub web_dir: Option<PathBuf>,
}

const fn default_python() -> &'static str {
    if cfg!(windows) {
        "python"
    } else {
        "python3"
    }
}

impl Config {
    pub fn data_dir(&self) -> PathBuf {
        if let Some(dir) = &self.data_dir {
            return dir.clone();
        }
        let home = std::env::var_os("HOME")
            .or_else(|| std::env::var_os("USERPROFILE"))
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("."));
        home.join(".layglot")
    }

    pub fn token(&self) -> Option<&str> {
        self.access_token.as_deref().filter(|t| !t.is_empty())
    }

    pub fn max_upload_bytes(&self) -> u64 {
        self.max_upload_mb * 1024 * 1024
    }
}
