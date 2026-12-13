#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::{
    collections::VecDeque,
    fs,
    io::{BufRead, BufReader, Read, Write},
    os::windows::process::CommandExt,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::Duration,
};
use tauri::Manager;

#[derive(Clone, Serialize, Default)]
struct Report {
    running: bool,
    error: bool,
    lines: VecDeque<String>,
}

#[derive(Default)]
struct Session {
    child: Option<Child>,
    report: Report,
    stopped: bool,
    updating: bool,
}

type Shared = Arc<Mutex<Session>>;

fn append(report: &mut Report, message: String) {
    if report.lines.len() == 200 {
        report.lines.pop_front();
    }
    report.lines.push_back(message);
}

fn read_output(stream: impl Read + Send + 'static, state: Shared) -> thread::JoinHandle<()> {
    thread::spawn(move || {
        for line in BufReader::new(stream).lines().map_while(Result::ok) {
            append(&mut state.lock().unwrap().report, line);
        }
    })
}

fn package_dir() -> Result<PathBuf, String> {
    let executable = std::env::current_exe().map_err(|error| error.to_string())?;
    let directory = executable.parent().ok_or("找不到程序目录")?;
    if directory.join("runtime/python.exe").is_file() && directory.join("quanah_cube.py").is_file()
    {
        return Ok(directory.to_path_buf());
    }
    #[cfg(debug_assertions)]
    {
        let directory = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../dist/Quanah-Cube");
        if directory.join("runtime/python.exe").is_file()
            && directory.join("quanah_cube.py").is_file()
        {
            return Ok(directory);
        }
    }
    Err("找不到 Python 运行时。请解压完整的 Windows 便携包。".to_owned())
}

fn portable_update(mode: &str, version: Option<String>) -> Result<String, String> {
    let package = package_dir()?;
    let parent = package.parent().ok_or("找不到便携包的上级目录")?;
    let timestamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|error| error.to_string())?.as_nanos();
    let base = if mode == "check" { std::env::temp_dir() } else { parent.to_path_buf() };
    let staging = base.join(format!(".quanah-update-{}-{timestamp}", std::process::id()));
    fs::create_dir(&staging).map_err(|error| error.to_string())?;
    let result = (|| {
        let script = staging.join("portable-update.ps1");
        fs::write(&script, include_str!("../portable-update.ps1")).map_err(|error| error.to_string())?;
        fs::write(staging.join("public-key.xml"), include_str!("../update-public-key.xml"))
            .map_err(|error| error.to_string())?;
        let windows = std::env::var_os("SystemRoot").ok_or("找不到 Windows 系统目录")?;
        let mut command = Command::new(PathBuf::from(windows).join("System32/WindowsPowerShell/v1.0/powershell.exe"));
        command.args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(script)
            .args(["-Mode", mode, "-CurrentVersion", env!("CARGO_PKG_VERSION"), "-Package"])
            .arg(package)
            .arg("-AppProcessId").arg(std::process::id().to_string())
            .creation_flags(0x08000000);
        if let Some(version) = version {
            command.arg("-ExpectedVersion").arg(version);
        }
        let output = command.output().map_err(|error| error.to_string())?;
        if output.status.success() {
            Ok(String::from_utf8_lossy(&output.stdout).trim().to_owned())
        } else {
            Err(String::from_utf8_lossy(&output.stderr).trim().to_owned())
        }
    })();
    if mode == "check" || result.is_err() {
        let _ = fs::remove_dir_all(staging);
    }
    result
}

#[tauri::command]
async fn check_update() -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(|| portable_update("check", None))
        .await.map_err(|error| error.to_string())?
}

#[tauri::command]
async fn install_update(app: tauri::AppHandle, version: String, state: tauri::State<'_, Shared>) -> Result<(), String> {
    {
        let mut session = state.lock().unwrap();
        if session.report.running || session.updating {
            return Err("请在重洗结束后再更新。".to_owned());
        }
        session.updating = true;
    }
    let result = tauri::async_runtime::spawn_blocking(move || portable_update("prepare", Some(version)))
        .await.map_err(|error| error.to_string()).and_then(|result| result);
    if let Err(error) = result {
        state.lock().unwrap().updating = false;
        return Err(error);
    }
    app.exit(0);
    Ok(())
}

#[tauri::command]
fn start_run(
    mode: String,
    targets: Vec<[String; 3]>,
    detailed_log: bool,
    alert_volume: u8,
    max_rolls: u32,
    state: tauri::State<'_, Shared>,
) -> Result<(), String> {
    let directory = package_dir()?;
    let mut command = Command::new(directory.join("runtime/python.exe"));
    command
        .arg(directory.join("quanah_cube.py"))
        .arg("--switch-now")
        .arg("--alert-volume")
        .arg(alert_volume.min(100).to_string())
        .arg("--max-rolls")
        .arg(max_rolls.to_string())
        .current_dir(&directory)
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000); // CREATE_NO_WINDOW

    match mode.as_str() {
        "potential" | "either" => {
            if targets.is_empty() || targets.len() > 5 {
                return Err("请设置一到五组目标词条".to_owned());
            }
            if mode == "either" {
                command.arg("--also-cp");
            }
            for group in targets {
                command.arg("--target").args(group);
            }
        }
        "cp" => {}
        "flame" => {
            command.arg("--flame");
        }
        _ => return Err("无效的运行模式".to_owned()),
    }
    if !detailed_log {
        command.arg("--brief");
    }

    let mut session = state.lock().unwrap();
    if session.report.running || session.updating {
        return Err("已有任务正在运行".to_owned());
    }
    let mut child = command
        .spawn()
        .map_err(|error| format!("无法启动 OCR：{error}"))?;
    let stdout = read_output(child.stdout.take().unwrap(), state.inner().clone());
    let stderr = read_output(child.stderr.take().unwrap(), state.inner().clone());
    session.child = Some(child);
    session.report = Report {
        running: true,
        ..Report::default()
    };
    session.stopped = false;

    let shared = state.inner().clone();
    thread::spawn(move || {
        let outcome = loop {
            let status = shared.lock().unwrap().child.as_mut().unwrap().try_wait();
            match status {
                Ok(None) => thread::sleep(Duration::from_millis(100)),
                result => break result,
            }
        };
        let _ = stdout.join();
        let _ = stderr.join();
        let mut session = shared.lock().unwrap();
        session.child = None;
        session.report.running = false;
        if !session.stopped && !matches!(outcome, Ok(Some(status)) if status.success()) {
            session.report.error = true;
            append(&mut session.report, "OCR 进程异常退出。".to_owned());
        }
    });

    Ok(())
}

fn stop(state: &Shared) {
    let mut session = state.lock().unwrap();
    if let Some(child) = session.child.as_mut() {
        if let Some(mut input) = child.stdin.take() {
            let _ = input.write_all(b"\n");
            session.stopped = true;
        }
    }
}

#[tauri::command]
fn stop_run(state: tauri::State<'_, Shared>) {
    stop(state.inner());
}

#[tauri::command]
fn get_report(state: tauri::State<'_, Shared>) -> Report {
    state.lock().unwrap().report.clone()
}

fn window_size_path(app: &tauri::AppHandle) -> Option<PathBuf> {
    Some(app.path().app_config_dir().ok()?.join("window-size.txt"))
}

fn restore_window_size(window: &tauri::WebviewWindow) {
    let Some(path) = window_size_path(window.app_handle()) else {
        return;
    };
    let Ok(saved) = fs::read_to_string(path) else {
        return;
    };
    let Some((width, height)) = saved.trim().split_once(' ') else {
        return;
    };
    let (Ok(width), Ok(height)) = (width.parse::<u32>(), height.parse::<u32>()) else {
        return;
    };
    if width > 0 && height > 0 {
        let _ = window.set_size(tauri::LogicalSize::new(width, height));
    }
}

fn save_window_size(window: &tauri::Window) {
    if window.is_minimized().unwrap_or(true) || window.is_maximized().unwrap_or(true) {
        return;
    }
    let (Ok(size), Ok(scale)) = (window.inner_size(), window.scale_factor()) else {
        return;
    };
    let Some(path) = window_size_path(window.app_handle()) else {
        return;
    };
    let size = size.to_logical::<u32>(scale);
    if let Some(directory) = path.parent() {
        if fs::create_dir_all(directory).is_ok() {
            let _ = fs::write(path, format!("{} {}\n", size.width, size.height));
        }
    }
}

fn main() {
    tauri::Builder::default()
        .manage(Shared::default())
        .invoke_handler(tauri::generate_handler![start_run, stop_run, get_report, check_update, install_update])
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                restore_window_size(&window);
            }
            Ok(())
        })
        .on_window_event(|window, event| match event {
            tauri::WindowEvent::CloseRequested { .. } => save_window_size(window),
            tauri::WindowEvent::Destroyed => stop(window.state::<Shared>().inner()),
            _ => {}
        })
        .run(tauri::generate_context!())
        .expect("无法启动 Quanah Cube");
}
