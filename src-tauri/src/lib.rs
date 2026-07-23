mod commands;
mod sidecar;
mod types;

use std::sync::Arc;
use std::time::Duration;

use tauri::Manager;

use sidecar::SidecarState;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            commands::get_sidecar_status,
            commands::get_wing_tree,
            commands::search,
            commands::get_room_graph,
            commands::get_drawer_neighbors,
            commands::rebuild_graph_cache,
            commands::ensure_sidecar_running,
            commands::get_usage_stats,
            commands::rebuild_stats_cache,
            commands::get_conversation,
            commands::get_conversation_preview,
            commands::add_source,
            commands::start_sync,
            commands::get_sync_status,
            commands::get_recent_chats,
            commands::get_maintenance_plan,
            commands::apply_maintenance
        ])
        .setup(move |app| {
            let sidecar_state = Arc::new(SidecarState::new(app.handle().clone()));
            app.manage(sidecar_state.clone());
            let state = sidecar_state.clone();
            tauri::async_runtime::spawn(async move {
                if let Err(e) = sidecar::spawn_sidecar(&state).await {
                    eprintln!("[sidecar] spawn failed: {e}");
                    return;
                }
                let ready = sidecar::wait_for_health(&state, Duration::from_secs(30)).await;
                if ready {
                    println!("[sidecar] ready");
                } else {
                    eprintln!("[sidecar] did not become healthy within 30s");
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } = event {
                let state = window.state::<Arc<SidecarState>>().inner().clone();
                tauri::async_runtime::block_on(async move {
                    sidecar::shutdown_sidecar(&state).await;
                });
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
