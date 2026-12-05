// tmodel desktop shell. One window; the TypeScript frontend talks to the local
// Python engine over its loopback API (ADR-0003). The app starts the bundled
// engine on launch and stops it on quit (#124).

mod engine;
mod project_host;

use tauri::RunEvent;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(engine::EngineState::default())
        .manage(project_host::ProjectHostState::default())
        .invoke_handler(tauri::generate_handler![
            engine::engine_process,
            project_host::project_host_session,
            project_host::project_host_step,
            project_host::open_project_read,
            project_host::read_project,
            project_host::save_project_changes,
            project_host::ai::open_ai_connection,
            project_host::ai::send_ai_operation,
            project_host::ai::pending_ai_saves,
            project_host::ai::check_pending_ai_project,
            project_host::ai::reopen_pending_ai_project,
            project_host::ai::forget_pending_ai_save,
            project_host::ai::finish_pending_ai_save,
            project_host::open_import_connection,
            project_host::upload_import,
        ])
        .setup(|app| {
            engine::start(app.handle());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                engine::stop(app);
            }
        });
}
