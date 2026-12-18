//! Job queue. One folder per job; the engine runs in a child process and reports progress
//! as one JSON event per line, which is kept for replay and streamed to every listener.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::Command;
use tokio::sync::{watch, Semaphore};

use crate::config::Config;

const TERMINAL: [&str; 3] = ["done", "error", "cancelled"];

pub fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub fn is_terminal(event: &Value) -> bool {
    event
        .get("type")
        .and_then(Value::as_str)
        .is_some_and(|t| TERMINAL.contains(&t))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Queued,
    Running,
    Done,
    Failed,
    Cancelled,
}

impl Status {
    pub fn as_str(self) -> &'static str {
        match self {
            Status::Queued => "queued",
            Status::Running => "running",
            Status::Done => "done",
            Status::Failed => "failed",
            Status::Cancelled => "cancelled",
        }
    }

    pub fn finished(self) -> bool {
        matches!(self, Status::Done | Status::Failed | Status::Cancelled)
    }
}

pub struct JobState {
    pub status: Status,
    pub pages: u64,
    pub error: Option<String>,
    pub events: Vec<Value>,
    pub cancel: bool,
}

pub struct Job {
    pub id: String,
    pub filename: String,
    pub folder: PathBuf,
    pub created: f64,
    pub state: Mutex<JobState>,
    changed: watch::Sender<usize>,
}

impl Job {
    pub fn new(id: String, filename: String, folder: PathBuf, pages: u64) -> Arc<Job> {
        let (changed, _) = watch::channel(0);
        let job = Arc::new(Job {
            id,
            filename,
            folder,
            created: now(),
            state: Mutex::new(JobState {
                status: Status::Queued,
                pages,
                error: None,
                events: Vec::new(),
                cancel: false,
            }),
            changed,
        });
        let filename = job.filename.clone();
        job.add_event(json!({"type": "queued", "pages": pages, "filename": filename}));
        job
    }

    pub fn result(&self) -> PathBuf {
        self.folder.join("translated.pdf")
    }

    pub fn previews(&self) -> PathBuf {
        self.folder.join("pages")
    }

    pub fn add_event(&self, mut event: Value) {
        let count = {
            let mut st = self.state.lock().unwrap();
            if let Value::Object(map) = &mut event {
                map.insert("seq".into(), json!(st.events.len()));
            }
            st.events.push(event);
            st.events.len()
        };
        self.changed.send_replace(count);
    }

    pub fn subscribe(&self) -> watch::Receiver<usize> {
        self.changed.subscribe()
    }

    pub fn events_from(&self, seq: usize) -> Vec<Value> {
        let st = self.state.lock().unwrap();
        st.events
            .get(seq..)
            .map(<[Value]>::to_vec)
            .unwrap_or_default()
    }

    pub fn status(&self) -> Status {
        self.state.lock().unwrap().status
    }

    pub fn summary(&self) -> Value {
        let st = self.state.lock().unwrap();
        let done = st
            .events
            .iter()
            .filter(|e| e.get("type").and_then(Value::as_str) == Some("page_done"))
            .count();
        json!({
            "id": self.id,
            "filename": self.filename,
            "status": st.status.as_str(),
            "pages": st.pages,
            "error": st.error,
            "created": self.created,
            "pages_done": done,
        })
    }

    /// Ask the engine to stop. It checks for the `cancel` file before each page.
    pub fn cancel(&self) {
        let queued = {
            let mut st = self.state.lock().unwrap();
            if st.status.finished() {
                return;
            }
            st.cancel = true;
            st.status == Status::Queued
        };
        let _ = std::fs::write(self.folder.join("cancel"), b"");
        if queued {
            self.finish(Status::Cancelled, None);
            self.add_event(json!({"type": "cancelled"}));
        }
    }

    fn finish(&self, status: Status, error: Option<String>) {
        let mut st = self.state.lock().unwrap();
        st.status = status;
        st.error = error;
    }
}

pub struct Jobs {
    pub config: Config,
    pub root: PathBuf,
    slots: Arc<Semaphore>,
    jobs: Mutex<HashMap<String, Arc<Job>>>,
}

impl Jobs {
    pub fn new(config: Config) -> std::io::Result<Arc<Jobs>> {
        let root = config.data_dir().join("jobs");
        std::fs::create_dir_all(&root)?;
        let slots = Arc::new(Semaphore::new(config.workers.max(1)));
        let jobs = Arc::new(Jobs {
            config,
            root,
            slots,
            jobs: Mutex::new(HashMap::new()),
        });
        jobs.remove_stale_folders();
        Ok(jobs)
    }

    pub fn new_id() -> String {
        uuid::Uuid::new_v4().simple().to_string()[..16].to_string()
    }

    pub fn get(&self, id: &str) -> Option<Arc<Job>> {
        self.jobs.lock().unwrap().get(id).cloned()
    }

    /// The engine command: `<python> -m layglot worker <args>`.
    pub fn engine(&self, args: &[&str]) -> Command {
        let mut cmd = Command::new(&self.config.python);
        cmd.args(["-m", "layglot", "worker"])
            .args(args)
            .env("LAYGLOT_DATA_DIR", self.config.data_dir())
            .env("PYTHONIOENCODING", "utf-8")
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::null())
            .kill_on_drop(true);
        cmd
    }

    /// Render the original pages (so the web client can show them at once) and count them.
    pub async fn prepare(&self, folder: &Path) -> Result<u64, String> {
        let output = self
            .engine(&["prepare", &folder.to_string_lossy()])
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .output();
        let output = tokio::time::timeout(Duration::from_secs(600), output)
            .await
            .map_err(|_| "Reading the PDF took too long".to_string())?
            .map_err(|e| format!("Could not start the Layglot engine: {e}"))?;
        let last = String::from_utf8_lossy(&output.stdout)
            .lines()
            .rev()
            .find_map(|l| serde_json::from_str::<Value>(l).ok());
        match last {
            Some(v) if v["type"] == "prepared" => v["pages"]
                .as_u64()
                .ok_or_else(|| "The engine did not report a page count".to_string()),
            Some(v) if v["type"] == "error" => Err(v["message"]
                .as_str()
                .unwrap_or("Could not open this PDF")
                .to_string()),
            _ => {
                let err = String::from_utf8_lossy(&output.stderr);
                let line = err
                    .lines()
                    .rev()
                    .find(|l| !l.trim().is_empty())
                    .unwrap_or("no output");
                Err(format!("The engine could not read this PDF: {line}"))
            }
        }
    }

    pub fn add(self: &Arc<Self>, job: Arc<Job>) {
        self.jobs
            .lock()
            .unwrap()
            .insert(job.id.clone(), job.clone());
        let jobs = self.clone();
        tokio::spawn(async move { jobs.run(job).await });
        self.cleanup();
    }

    async fn run(self: Arc<Self>, job: Arc<Job>) {
        let _slot = self.slots.clone().acquire_owned().await;
        {
            let mut st = job.state.lock().unwrap();
            if st.cancel || st.status.finished() {
                return;
            }
            st.status = Status::Running;
        }
        let child = self
            .engine(&["run", &job.folder.to_string_lossy()])
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn();
        let mut child = match child {
            Ok(c) => c,
            Err(e) => {
                let msg = format!(
                    "Could not start the Layglot engine ({}): {e}",
                    self.config.python
                );
                job.finish(Status::Failed, Some(msg.clone()));
                job.add_event(json!({"type": "error", "message": msg}));
                return;
            }
        };
        let mut last: Option<String> = None;
        if let Some(stdout) = child.stdout.take() {
            let mut lines = BufReader::new(stdout).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                let Ok(event) = serde_json::from_str::<Value>(&line) else {
                    tracing::debug!(job = %job.id, "engine: {line}");
                    continue;
                };
                if !event.is_object() {
                    continue;
                }
                let kind = event["type"].as_str().unwrap_or_default().to_string();
                // Set the status before the event goes out, so a client that sees "done"
                // can download the result straight away.
                match kind.as_str() {
                    "done" => job.finish(Status::Done, None),
                    "cancelled" => job.finish(Status::Cancelled, None),
                    "error" => job.finish(
                        Status::Failed,
                        event["message"].as_str().map(str::to_string),
                    ),
                    _ => {}
                }
                job.add_event(event);
                if TERMINAL.contains(&kind.as_str()) {
                    last = Some(kind);
                }
            }
        }
        let code = child.wait().await.ok().and_then(|s| s.code());
        match last.as_deref() {
            Some(_) => {} // status already set from the event
            None => {
                if job.state.lock().unwrap().cancel {
                    job.finish(Status::Cancelled, None);
                    job.add_event(json!({"type": "cancelled"}));
                } else {
                    let msg = format!(
                        "The engine stopped unexpectedly (exit code {}). See the server log.",
                        code.map_or("unknown".to_string(), |c| c.to_string())
                    );
                    job.finish(Status::Failed, Some(msg.clone()));
                    job.add_event(json!({"type": "error", "message": msg}));
                }
            }
        }
        let events = job.events_from(0);
        let _ = tokio::fs::write(
            job.folder.join("events.json"),
            serde_json::to_vec(&events).unwrap_or_default(),
        )
        .await;
        tracing::info!(job = %job.id, status = job.status().as_str(), "job finished");
    }

    fn ttl(&self) -> f64 {
        (self.config.job_ttl_hours * 3600) as f64
    }

    /// Remove finished jobs older than the time to live.
    pub fn cleanup(&self) {
        let cutoff = now() - self.ttl();
        let old: Vec<Arc<Job>> = {
            let mut jobs = self.jobs.lock().unwrap();
            let ids: Vec<String> = jobs
                .values()
                .filter(|j| j.created < cutoff && j.status().finished())
                .map(|j| j.id.clone())
                .collect();
            ids.iter().filter_map(|id| jobs.remove(id)).collect()
        };
        for job in old {
            let _ = std::fs::remove_dir_all(&job.folder);
        }
    }

    /// Job folders left over from an earlier run of the server.
    fn remove_stale_folders(&self) {
        let cutoff = SystemTime::now() - Duration::from_secs(self.config.job_ttl_hours * 3600);
        let Ok(entries) = std::fs::read_dir(&self.root) else {
            return;
        };
        for entry in entries.flatten() {
            let old = entry
                .metadata()
                .and_then(|m| m.modified())
                .map(|t| t < cutoff)
                .unwrap_or(false);
            if old {
                let path = entry.path();
                let _ = if path.is_dir() {
                    std::fs::remove_dir_all(path)
                } else {
                    std::fs::remove_file(path)
                };
            }
        }
    }
}
