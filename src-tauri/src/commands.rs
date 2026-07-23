use std::sync::Arc;
use tauri::State;

use crate::sidecar::{self, SidecarState};
use crate::types::{
    Conversation, ConversationPreview, GraphData, SearchFilters, SearchResponse, SidecarStatus,
    UsageStats, WingTree,
};

#[tauri::command]
pub async fn get_sidecar_status(state: State<'_, Arc<SidecarState>>) -> Result<SidecarStatus, String> {
    Ok(sidecar::get_status(&state).await)
}

#[tauri::command]
pub async fn get_wing_tree(state: State<'_, Arc<SidecarState>>) -> Result<WingTree, String> {
    sidecar::get_wing_tree(&state).await
}

#[tauri::command]
pub async fn search(
    state: State<'_, Arc<SidecarState>>,
    query: String,
    filters: SearchFilters,
) -> Result<SearchResponse, String> {
    sidecar::search(&state, &query, &filters).await
}

#[tauri::command]
pub async fn get_room_graph(
    state: State<'_, Arc<SidecarState>>,
    wing: Option<String>,
) -> Result<GraphData, String> {
    sidecar::get_room_graph(&state, wing.as_deref()).await
}

#[tauri::command]
pub async fn get_drawer_neighbors(
    state: State<'_, Arc<SidecarState>>,
    wing: String,
    room: String,
) -> Result<GraphData, String> {
    sidecar::get_drawer_neighbors(&state, &wing, &room).await
}

#[tauri::command]
pub async fn rebuild_graph_cache(state: State<'_, Arc<SidecarState>>, scope: String) -> Result<(), String> {
    sidecar::rebuild_graph_cache(&state, &scope).await
}

#[tauri::command]
pub async fn ensure_sidecar_running(state: State<'_, Arc<SidecarState>>) -> Result<SidecarStatus, String> {
    Ok(sidecar::ensure_running(&state).await)
}

#[tauri::command]
pub async fn get_usage_stats(state: State<'_, Arc<SidecarState>>, force: bool) -> Result<UsageStats, String> {
    sidecar::get_usage_stats(&state, force).await
}

#[tauri::command]
pub async fn rebuild_stats_cache(state: State<'_, Arc<SidecarState>>) -> Result<(), String> {
    sidecar::rebuild_stats_cache(&state).await
}

#[tauri::command]
pub async fn get_conversation(
    state: State<'_, Arc<SidecarState>>,
    source_path: String,
) -> Result<Conversation, String> {
    sidecar::get_conversation(&state, &source_path).await
}

#[tauri::command]
pub async fn get_conversation_preview(
    state: State<'_, Arc<SidecarState>>,
    source_path: String,
) -> Result<ConversationPreview, String> {
    sidecar::get_conversation_preview(&state, &source_path).await
}

#[tauri::command]
pub async fn add_source(
    state: State<'_, Arc<SidecarState>>,
    path: String,
) -> Result<serde_json::Value, String> {
    sidecar::add_source(&state, &path).await
}

#[tauri::command]
pub async fn start_sync(
    state: State<'_, Arc<SidecarState>>,
    source_ids: Option<Vec<String>>,
) -> Result<serde_json::Value, String> {
    sidecar::start_sync(&state, source_ids).await
}

#[tauri::command]
pub async fn get_sync_status(
    state: State<'_, Arc<SidecarState>>,
    task_id: String,
) -> Result<serde_json::Value, String> {
    sidecar::get_sync_status(&state, &task_id).await
}

#[tauri::command]
pub async fn get_recent_chats(
    state: State<'_, Arc<SidecarState>>,
    limit: Option<u8>,
) -> Result<serde_json::Value, String> {
    sidecar::get_recent_chats(&state, limit.unwrap_or(10)).await
}

#[tauri::command]
pub async fn get_maintenance_plan(
    state: State<'_, Arc<SidecarState>>,
) -> Result<serde_json::Value, String> {
    sidecar::get_maintenance_plan(&state).await
}

#[tauri::command]
pub async fn apply_maintenance(
    state: State<'_, Arc<SidecarState>>,
    actions: Vec<String>,
    confirmed: bool,
) -> Result<serde_json::Value, String> {
    sidecar::apply_maintenance(&state, actions, confirmed).await
}
