use std::process::Stdio;
use std::sync::Arc;
use tokio::process::{Child, Command};
use tokio::sync::Mutex;
use tokio::time::{sleep, Duration};
use tauri::{AppHandle, Manager};

use crate::types::{
    Conversation, ConversationPreview, GraphData, SearchFilters, SearchResponse, SidecarStatus,
    UsageStats, WingTree,
};

const PORT: u16 = 27412;

pub struct SidecarState {
    pub child: Mutex<Option<Child>>,
    pub client: reqwest::Client,
    pub base_url: String,
    app: AppHandle,
}

impl SidecarState {
    pub fn new(app: AppHandle) -> Self {
        let client = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(3))
            .pool_max_idle_per_host(0)
            .build()
            .expect("failed to build local sidecar HTTP client");
        Self {
            child: Mutex::new(None),
            client,
            base_url: format!("http://127.0.0.1:{PORT}"),
            app,
        }
    }
}

fn project_root() -> std::path::PathBuf {
    // CARGO_MANIFEST_DIR resolves to .../Memolith/src-tauri at compile time,
    // independent of the process's runtime working directory.
    std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
}

enum SidecarLaunch {
    Frozen(std::path::PathBuf),
    Python {
        interpreter: std::path::PathBuf,
        script: std::path::PathBuf,
    },
}

fn frozen_executable_name() -> &'static str {
    if cfg!(windows) {
        "memolith-sidecar.exe"
    } else {
        "memolith-sidecar"
    }
}

fn resolve_sidecar_launch(state: &SidecarState) -> Result<SidecarLaunch, String> {
    if let Some(override_path) = std::env::var_os("MEMOLITH_SIDECAR_EXECUTABLE") {
        let executable = std::path::PathBuf::from(override_path);
        if executable.is_file() {
            return Ok(SidecarLaunch::Frozen(executable));
        }
        return Err(format!(
            "MEMOLITH_SIDECAR_EXECUTABLE does not point to a file: {}",
            executable.display()
        ));
    }

    if let Ok(resource_dir) = state.app.path().resource_dir() {
        let executable_name = frozen_executable_name();
        let packaged_candidates = [
            resource_dir.join("sidecar").join(executable_name),
            resource_dir
                .join("sidecar")
                .join("memolith-sidecar")
                .join(executable_name),
        ];
        if let Some(executable) = packaged_candidates.into_iter().find(|path| path.is_file()) {
            return Ok(SidecarLaunch::Frozen(executable));
        }
    }

    let root = project_root();
    let built = root
        .join("sidecar-dist")
        .join("memolith-sidecar")
        .join(frozen_executable_name());
    if built.is_file() {
        return Ok(SidecarLaunch::Frozen(built));
    }

    let interpreter = if cfg!(windows) {
        root.join(".runtime").join("Scripts").join("python.exe")
    } else {
        root.join(".runtime").join("bin").join("python")
    };
    let script = root.join("sidecar").join("server.py");
    if interpreter.is_file() && script.is_file() {
        return Ok(SidecarLaunch::Python {
            interpreter,
            script,
        });
    }

    Err(
        "Memolith sidecar runtime is missing. Run `python scripts/bootstrap_runtime.py` for development or build the packaged sidecar."
            .to_string(),
    )
}

pub async fn spawn_sidecar(state: &Arc<SidecarState>) -> Result<(), String> {
    let mut child_slot = state.child.lock().await;
    if let Some(child) = child_slot.as_mut() {
        match child.try_wait() {
            Ok(None) => return Ok(()),
            Ok(Some(_)) | Err(_) => {
                *child_slot = None;
            }
        }
    }

    // A previous application instance may still own the shared local
    // sidecar. Reuse it instead of starting another process.
    if let Ok(response) = state
        .client
        .get(format!("{}/health", state.base_url))
        .send()
        .await
    {
        if response.status().is_success() {
            return Ok(());
        }
    }

    let launch = resolve_sidecar_launch(state)?;
    let (mut command, launch_label) = match launch {
        SidecarLaunch::Frozen(executable) => {
            let label = executable.display().to_string();
            (Command::new(executable), label)
        }
        SidecarLaunch::Python {
            interpreter,
            script,
        } => {
            let label = format!("{} {}", interpreter.display(), script.display());
            let mut command = Command::new(interpreter);
            command.arg(script);
            (command, label)
        }
    };
    #[cfg(windows)]
    command.creation_flags(0x0800_0000);

    let child = command
        .stdout(Stdio::null())
        // The sidecar logs every local HTTP request. Keeping stderr piped
        // without continuously draining it eventually fills the OS pipe and
        // freezes all request handlers. The desktop UI already surfaces
        // actionable errors, so discard routine sidecar logs here.
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("failed to spawn Memolith sidecar ({launch_label}): {e}"))?;

    *child_slot = Some(child);
    Ok(())
}

pub async fn wait_for_health(state: &Arc<SidecarState>, timeout: Duration) -> bool {
    let deadline = tokio::time::Instant::now() + timeout;
    loop {
        if let Ok(resp) = state
            .client
            .get(format!("{}/health", state.base_url))
            .send()
            .await
        {
            if resp.status().is_success() {
                return true;
            }
        }
        if tokio::time::Instant::now() >= deadline {
            return false;
        }
        sleep(Duration::from_millis(200)).await;
    }
}

pub async fn get_status(state: &Arc<SidecarState>) -> SidecarStatus {
    match state
        .client
        .get(format!("{}/health", state.base_url))
        .send()
        .await
    {
        Ok(resp) => match resp.json::<serde_json::Value>().await {
            Ok(v) => SidecarStatus {
                running: true,
                warm: v.get("warm").and_then(|w| w.as_bool()).unwrap_or(false),
                drawer_count: v.get("drawer_count").and_then(|d| d.as_u64()),
                mempalace_version: v
                    .get("mempalace_version")
                    .and_then(|value| value.as_str())
                    .map(str::to_string),
                required_mempalace_version: v
                    .get("required_mempalace_version")
                    .and_then(|value| value.as_str())
                    .map(str::to_string),
                compatible: v.get("compatible").and_then(|value| value.as_bool()).unwrap_or(false),
                error: v
                    .get("error")
                    .and_then(|value| value.as_str())
                    .map(str::to_string),
            },
            Err(e) => SidecarStatus {
                running: true,
                warm: false,
                drawer_count: None,
                mempalace_version: None,
                required_mempalace_version: None,
                compatible: false,
                error: Some(e.to_string()),
            },
        },
        Err(e) => SidecarStatus {
            running: false,
            warm: false,
            drawer_count: None,
            mempalace_version: None,
            required_mempalace_version: None,
            compatible: false,
            error: Some(e.to_string()),
        },
    }
}

/// Checks health and, if the sidecar is unreachable (e.g. it crashed), respawns
/// it and waits for it to come back up. Safe to call repeatedly from a
/// frontend poll loop -- a no-op when the sidecar is already healthy.
pub async fn ensure_running(state: &Arc<SidecarState>) -> SidecarStatus {
    let status = get_status(state).await;
    if status.running {
        return status;
    }
    if spawn_sidecar(state).await.is_err() {
        return status;
    }
    let ready = wait_for_health(state, Duration::from_secs(30)).await;
    if ready {
        get_status(state).await
    } else {
        status
    }
}

pub async fn get_wing_tree(state: &Arc<SidecarState>) -> Result<WingTree, String> {
    let resp = state
        .client
        .get(format!("{}/wing-tree", state.base_url))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        return Err(format!("sidecar returned {}", resp.status()));
    }
    resp.json::<WingTree>().await.map_err(|e| e.to_string())
}

pub async fn search(state: &Arc<SidecarState>, query: &str, filters: &SearchFilters) -> Result<SearchResponse, String> {
    let mut req = state
        .client
        .get(format!("{}/search", state.base_url))
        .query(&[("q", query)]);

    if let Some(wing) = &filters.wing {
        req = req.query(&[("wing", wing)]);
    }
    if let Some(room) = &filters.room {
        req = req.query(&[("room", room)]);
    }
    if let Some(source_file) = &filters.source_file {
        req = req.query(&[("source_file", source_file)]);
    }
    if let Some(n) = filters.n_results {
        req = req.query(&[("n", n.to_string())]);
    }

    let resp = req.send().await.map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    resp.json::<SearchResponse>().await.map_err(|e| e.to_string())
}

pub async fn get_room_graph(state: &Arc<SidecarState>, wing: Option<&str>) -> Result<GraphData, String> {
    let mut req = state.client.get(format!("{}/room-graph", state.base_url));
    if let Some(wing) = wing {
        req = req.query(&[("wing", wing)]);
    }
    let resp = req.send().await.map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    resp.json::<GraphData>().await.map_err(|e| e.to_string())
}

pub async fn get_drawer_neighbors(state: &Arc<SidecarState>, wing: &str, room: &str) -> Result<GraphData, String> {
    let resp = state
        .client
        .get(format!("{}/drawer-neighbors", state.base_url))
        .query(&[("wing", wing), ("room", room)])
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    resp.json::<GraphData>().await.map_err(|e| e.to_string())
}

pub async fn rebuild_graph_cache(state: &Arc<SidecarState>, scope: &str) -> Result<(), String> {
    let resp = state
        .client
        .post(format!("{}/rebuild-graph-cache", state.base_url))
        .json(&serde_json::json!({ "scope": scope }))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    Ok(())
}

pub async fn get_usage_stats(state: &Arc<SidecarState>, force: bool) -> Result<UsageStats, String> {
    let mut req = state.client.get(format!("{}/usage-stats", state.base_url));
    if force {
        req = req.query(&[("force", "1")]);
    }
    let resp = req.send().await.map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    resp.json::<UsageStats>().await.map_err(|e| e.to_string())
}

pub async fn rebuild_stats_cache(state: &Arc<SidecarState>) -> Result<(), String> {
    let resp = state
        .client
        .post(format!("{}/rebuild-stats-cache", state.base_url))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    Ok(())
}

pub async fn get_conversation(state: &Arc<SidecarState>, source_path: &str) -> Result<Conversation, String> {
    let resp = state
        .client
        .get(format!("{}/conversation", state.base_url))
        .query(&[("source_path", source_path)])
        .timeout(Duration::from_secs(30))
        .send()
        .await
        .map_err(|e| format!("conversation request failed: {e}"))?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    let body = resp
        .bytes()
        .await
        .map_err(|e| format!("conversation transfer failed: {e}"))?;
    serde_json::from_slice::<Conversation>(&body).map_err(|e| {
        format!(
            "conversation JSON was invalid at line {}, column {} ({} bytes): {}",
            e.line(),
            e.column(),
            body.len(),
            e
        )
    })
}

pub async fn get_conversation_preview(
    state: &Arc<SidecarState>,
    source_path: &str,
) -> Result<ConversationPreview, String> {
    let resp = state
        .client
        .get(format!("{}/conversation-preview", state.base_url))
        .query(&[("source_path", source_path)])
        .timeout(Duration::from_secs(30))
        .send()
        .await
        .map_err(|e| format!("conversation preview request failed: {e}"))?;
    if !resp.status().is_success() {
        let status = resp.status();
        let body = resp.text().await.unwrap_or_default();
        return Err(format!("sidecar returned {status}: {body}"));
    }
    resp.json::<ConversationPreview>()
        .await
        .map_err(|e| format!("conversation preview response was invalid: {e}"))
}

pub async fn add_source(
    state: &Arc<SidecarState>,
    source_path: &str,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .post(format!("{}/sources/add", state.base_url))
        .json(&serde_json::json!({ "path": source_path }))
        .send()
        .await
        .map_err(|e| format!("source registration failed: {e}"))?;
    let status = resp.status();
    let body = resp
        .json::<serde_json::Value>()
        .await
        .map_err(|e| format!("source registration response was invalid: {e}"))?;
    // Recognition errors are intentionally returned as data: the frontend
    // shows their ready-to-copy diagnostic prompt instead of losing it in a
    // stringified Tauri error.
    if status.is_success() || status.as_u16() == 422 {
        Ok(body)
    } else {
        Err(format!("sidecar returned {status}: {body}"))
    }
}

pub async fn start_sync(
    state: &Arc<SidecarState>,
    source_ids: Option<Vec<String>>,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .post(format!("{}/sync/start", state.base_url))
        .json(&serde_json::json!({ "source_ids": source_ids }))
        .send()
        .await
        .map_err(|e| format!("sync could not be started: {e}"))?;
    parse_json_response(resp, "sync start").await
}

pub async fn get_sync_status(
    state: &Arc<SidecarState>,
    task_id: &str,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .get(format!("{}/sync/status", state.base_url))
        .query(&[("task_id", task_id)])
        .send()
        .await
        .map_err(|e| format!("sync status request failed: {e}"))?;
    parse_json_response(resp, "sync status").await
}

pub async fn get_recent_chats(
    state: &Arc<SidecarState>,
    limit: u8,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .get(format!("{}/recent-chats", state.base_url))
        .query(&[("limit", limit.clamp(1, 20).to_string())])
        .send()
        .await
        .map_err(|e| format!("recent chats request failed: {e}"))?;
    parse_json_response(resp, "recent chats").await
}

pub async fn get_maintenance_plan(
    state: &Arc<SidecarState>,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .get(format!("{}/maintenance/plan", state.base_url))
        .timeout(Duration::from_secs(300))
        .send()
        .await
        .map_err(|e| format!("maintenance plan request failed: {e}"))?;
    parse_json_response(resp, "maintenance plan").await
}

pub async fn apply_maintenance(
    state: &Arc<SidecarState>,
    actions: Vec<String>,
    confirmed: bool,
) -> Result<serde_json::Value, String> {
    let resp = state
        .client
        .post(format!("{}/maintenance/apply", state.base_url))
        .json(&serde_json::json!({ "actions": actions, "confirmed": confirmed }))
        .timeout(Duration::from_secs(3600))
        .send()
        .await
        .map_err(|e| format!("maintenance request failed: {e}"))?;
    parse_json_response(resp, "maintenance apply").await
}

async fn parse_json_response(
    resp: reqwest::Response,
    context: &str,
) -> Result<serde_json::Value, String> {
    let status = resp.status();
    let body = resp
        .text()
        .await
        .map_err(|e| format!("{context} transfer failed: {e}"))?;
    if !status.is_success() {
        return Err(format!("sidecar returned {status}: {body}"));
    }
    serde_json::from_str(&body).map_err(|e| format!("{context} response was invalid: {e}"))
}

pub async fn shutdown_sidecar(state: &Arc<SidecarState>) {
    let _ = state
        .client
        .post(format!("{}/shutdown", state.base_url))
        .send()
        .await;
    sleep(Duration::from_millis(500)).await;
    if let Some(child) = state.child.lock().await.as_mut() {
        let _ = child.kill().await;
    }
}
