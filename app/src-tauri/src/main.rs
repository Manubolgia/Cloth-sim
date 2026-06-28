// FitLab desktop shell (PLAN §2): native window, file-system access for project
// save/load, and supervision of the Python sidecar that holds Blender warm.
//
// The sidecar is launched as a child process on startup and torn down on exit.
// Point FITLAB_PYTHON at the venv interpreter that has bpy installed; otherwise
// the shell falls back to `python3` on PATH.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::process::{Child, Command};
use std::sync::Mutex;

use tauri::Manager;

/// Holds the sidecar child so we can kill it when the app quits.
struct Sidecar(Mutex<Option<Child>>);

fn sidecar_python() -> String {
    std::env::var("FITLAB_PYTHON").unwrap_or_else(|_| "python3".to_string())
}

/// Resolve the sidecar entry point relative to the app's resource dir in a
/// bundled build, or the repo layout during development.
fn sidecar_script(app: &tauri::AppHandle) -> std::path::PathBuf {
    if let Ok(resource) = app.path().resource_dir() {
        let bundled = resource.join("sidecar").join("api.py");
        if bundled.exists() {
            return bundled;
        }
    }
    // dev: app/src-tauri/../../sidecar/api.py
    std::path::PathBuf::from("../../sidecar/api.py")
}

fn spawn_sidecar(app: &tauri::AppHandle) -> std::io::Result<Child> {
    let script = sidecar_script(app);
    println!("[fitlab] launching sidecar: {} {:?}", sidecar_python(), script);
    Command::new(sidecar_python())
        .arg(script)
        .spawn()
}

#[tauri::command]
fn sidecar_command_hint() -> String {
    format!(
        "{} sidecar/api.py  (set FITLAB_PYTHON to your bpy venv)",
        sidecar_python()
    )
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .manage(Sidecar(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![sidecar_command_hint])
        .setup(|app| {
            match spawn_sidecar(&app.handle()) {
                Ok(child) => {
                    let state = app.state::<Sidecar>();
                    *state.0.lock().unwrap() = Some(child);
                }
                Err(e) => eprintln!(
                    "[fitlab] could not launch sidecar ({e}). Start it manually: \
                     `python sidecar/api.py`"
                ),
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let state = window.state::<Sidecar>();
                if let Some(mut child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running FitLab");
}
