//! NetGeo's desktop window on Windows: a WebView2 host that replaces the QtWebEngine window child.
//!
//! `launcher.py` starts it exactly like its own `--window-child -`: one URL line on stdin (it carries the
//! one-time session claim, so never argv), an optional `--control-file`, exit code 0 when the user closes it.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
#![cfg(windows)]

use std::ffi::c_void;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::{json, Value};
use tao::dpi::LogicalSize;
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoop, EventLoopBuilder, EventLoopProxy, EventLoopWindowTarget};
use tao::platform::windows::{EventLoopBuilderExtWindows, IconExtWindows, WindowBuilderExtWindows};
use tao::window::{Icon, ResizeDirection, Window, WindowBuilder, WindowId};
use wry::{
    NewWindowResponse, PageLoadEvent, PermissionKind, PermissionResponse, WebContext, WebView, WebViewBuilder,
    WebViewBuilderExtWindows,
};

const SHIM: &str = include_str!("shim.js");
const CLAIM_PATH: &str = "/api/auth/setup/claim"; // shell_contract.CLAIM_PATH
const BACKGROUND: (u8, u8, u8, u8) = (0x0F, 0x0F, 0x0E, 0xFF); // theme/tokens.ts --ng-bg-0
// Direct composition off: on Intel iGPUs (Iris Plus, driver 31.0.101) a frame with many `backdrop-filter` panels was
// presented half drawn, so whole panels blinked (13-24 broken frames in 12 s; 0 with this flag, 19 Dec 2026).
const BROWSER_ARGS: &str = "--disable-direct-composition --js-flags=--expose-gc \
    --disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection";

enum Msg {
    Call { id: u64, name: String, args: Vec<Value> },
    Reply { id: u64, result: Result<Value, String>, then_close: bool },
}

struct Args {
    url: String,
    control_file: Option<PathBuf>,
}

fn read_args() -> Option<Args> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if !args.iter().any(|a| a == "--window-child") {
        return None;
    }
    let mut url = String::new();
    std::io::stdin().read_line(&mut url).ok()?;
    let control_file = args.iter().position(|a| a == "--control-file").and_then(|i| args.get(i + 1)).map(PathBuf::from);
    Some(Args { url: url.trim().to_owned(), control_file })
}

/// `http://127.0.0.1:1234` of a URL; "" when it has none.
fn origin(url: &str) -> &str {
    let Some(start) = url.find("://").map(|i| i + 3) else { return "" };
    &url[..url[start..].find(['/', '?', '#']).map_or(url.len(), |i| start + i)]
}

/// Only our own UI may load in the window; anything else goes to the system browser.
fn is_ours(url: &str, home: &str) -> bool {
    ["about:", "data:", "blob:"].iter().any(|s| url.starts_with(s)) || origin(url) == home
}

fn query_value(url: &str, key: &str) -> Option<String> {
    let query = url.split_once('?')?.1;
    query.split('&').find_map(|kv| kv.strip_prefix(key)?.strip_prefix('=').map(str::to_owned))
}

fn percent_encode(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => (b as char).to_string(),
            _ => format!("%{b:02X}"),
        })
        .collect()
}

/// A pop-out may only show our console route; it re-presents the per-start claim like the main window did.
fn console_url(home: &str, native: Option<&str>, path: &str) -> Option<String> {
    if !path.starts_with("/console/") || path.contains("//") || path.contains('\\') {
        return None;
    }
    Some(match native {
        Some(secret) => format!("{home}{CLAIM_PATH}?native={secret}&next={}", percent_encode(path)),
        None => format!("{home}{path}"),
    })
}

fn resize_direction(edge: &str) -> Option<ResizeDirection> {
    Some(match edge {
        "n" => ResizeDirection::North,
        "s" => ResizeDirection::South,
        "e" => ResizeDirection::East,
        "w" => ResizeDirection::West,
        "ne" => ResizeDirection::NorthEast,
        "nw" => ResizeDirection::NorthWest,
        "se" => ResizeDirection::SouthEast,
        "sw" => ResizeDirection::SouthWest,
        _ => return None,
    })
}

fn open_external(url: &str) {
    if url.starts_with("http://") || url.starts_with("https://") {
        // No shell in between: the URL is one argument to the protocol handler.
        let _ = Command::new("rundll32.exe").args(["url.dll,FileProtocolHandler", url]).spawn();
    }
}

/// Validation and the health check of a runtime switch stay in Python (`launcher.py --check-switch`), which also
/// writes the control file the parent reads after this window closes.
fn switch_runtime(control: &Path, args: &[Value]) -> Result<Value, String> {
    let launcher: Vec<String> = std::env::var("NETGEO_LAUNCHER_ARGV")
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .filter(|v: &Vec<String>| !v.is_empty())
        .ok_or("Runtime switching is unavailable outside the managed native launcher.")?;
    let request = json!({
        "mode": args.first().cloned().unwrap_or_default(),
        "engineOrigin": args.get(1).cloned().unwrap_or_else(|| json!("")),
        "allowInsecureLan": args.get(2) == Some(&Value::Bool(true)),
    });
    let out = Command::new(&launcher[0])
        .args(&launcher[1..])
        .arg("--check-switch")
        .arg(request.to_string())
        .arg("--control-file")
        .arg(control)
        .output()
        .map_err(|e| e.to_string())?;
    if !out.status.success() {
        let why = String::from_utf8_lossy(&out.stderr);
        return Err(why.trim().lines().last().unwrap_or("Runtime switch was refused.").to_owned());
    }
    let version = String::from_utf8_lossy(&out.stdout).trim().to_owned();
    Ok(json!({ "restarting": true, "version": version }))
}

struct Pane {
    view: WebView, // dropped before its window
    window: Window,
}

struct Shell {
    home: String,
    native: Option<String>,
    control_file: Option<PathBuf>,
    context: WebContext,
    proxy: EventLoopProxy<Msg>,
}

impl Shell {
    fn open(&mut self, target: &EventLoopWindowTarget<Msg>, url: &str, main: bool) -> Result<Pane, String> {
        let icon = Icon::from_resource(1, None).ok();
        let (title, size, min) = if main {
            ("NetGeo", LogicalSize::new(1100.0, 720.0), LogicalSize::new(980.0, 604.0))
        } else {
            ("NetGeo console", LogicalSize::new(900.0, 560.0), LogicalSize::new(480.0, 240.0))
        };
        let window = WindowBuilder::new()
            .with_title(title)
            .with_inner_size(size)
            .with_min_inner_size(min)
            .with_decorations(!main) // the main window draws its own title bar (NativeTitleBar.tsx)
            .with_undecorated_shadow(true)
            .with_drag_and_drop(false) // leave HTML5 drag and drop to the page
            .with_background_color(BACKGROUND)
            .with_window_icon(icon)
            .build(target)
            .map_err(|e| e.to_string())?;
        let (home, home2, home3) = (self.home.clone(), self.home.clone(), self.home.clone());
        let proxy = self.proxy.clone();
        let ready = main.then(|| self.control_file.as_ref().map(|p| p.with_file_name("ready"))).flatten();
        let mut builder = WebViewBuilder::new_with_web_context(&mut self.context)
            .with_url(url)
            .with_incognito(true) // per start, like the Qt window: another instance on 127.0.0.1 must not share cookies
            .with_background_color(BACKGROUND)
            .with_additional_browser_args(BROWSER_ARGS)
            .with_browser_accelerator_keys(false)
            .with_hotkeys_zoom(false)
            .with_clipboard(true)
            .with_permission_handler(|kind| match kind {
                PermissionKind::ClipboardRead
                | PermissionKind::Microphone
                | PermissionKind::Camera
                // Asked from the second export of a session on: denied, the file silently never arrived.
                | PermissionKind::AutomaticDownloads => PermissionResponse::Allow,
                _ => PermissionResponse::Deny,
            })
            .with_navigation_handler(move |url| {
                let ours = is_ours(&url, &home);
                if !ours {
                    open_external(&url);
                }
                ours
            })
            .with_new_window_req_handler(move |url, _| {
                if !is_ours(&url, &home2) {
                    open_external(&url);
                }
                NewWindowResponse::Deny
            })
            .with_on_page_load_handler(move |event, _| {
                if let (PageLoadEvent::Finished, Some(path)) = (event, &ready) {
                    let _ = std::fs::write(path, b"");
                }
            });
        if main {
            builder = builder.with_initialization_script(SHIM).with_ipc_handler(move |request| {
                if origin(&request.uri().to_string()) != home3 {
                    return;
                }
                let Ok(body) = serde_json::from_str::<Value>(request.body()) else { return };
                if let (Some(id), Some(name)) = (body["id"].as_u64(), body["fn"].as_str()) {
                    let args = body["args"].as_array().cloned().unwrap_or_default();
                    let _ = proxy.send_event(Msg::Call { id, name: name.to_owned(), args });
                }
            });
        }
        let view = builder.build(&window).map_err(|e| e.to_string())?;
        Ok(Pane { view, window })
    }
}

/// The head of a Win32 `MSG`: all this hook reads.
#[repr(C)]
struct MsgHead {
    hwnd: *mut c_void,
    message: u32,
}

#[link(name = "user32")]
extern "system" {
    fn GetClassNameW(hwnd: *mut c_void, name: *mut u16, len: i32) -> i32;
}

/// tao keeps a hidden event window that counts as visible. `taskkill`, or a tool that asks the "main window" to close
/// while ours is minimized, posts WM_CLOSE to it; Windows then destroys it, no event arrives any more and the program
/// cannot be closed (20 Dec 2026). A close request there means: close the program.
fn quit_on_hidden_close(msg: *const c_void) -> bool {
    const WM_CLOSE: u32 = 0x10;
    // SAFETY: tao passes the MSG it just took from the queue, alive for this call; the buffer length is given.
    let name = unsafe {
        let msg = &*msg.cast::<MsgHead>();
        if msg.message != WM_CLOSE {
            return false;
        }
        let mut buf = [0u16; 64];
        let len = GetClassNameW(msg.hwnd, buf.as_mut_ptr(), buf.len() as i32).max(0) as usize;
        String::from_utf16_lossy(&buf[..len])
    };
    if name == "Tao Thread Event Target" {
        std::process::exit(0); // what tao itself does at the end of its loop
    }
    false
}

fn run(args: Args) -> Result<(), String> {
    let home = origin(&args.url).to_owned();
    if home.is_empty() {
        return Err("no URL on stdin".into());
    }
    let event_loop: EventLoop<Msg> = EventLoopBuilder::with_user_event().with_msg_hook(quit_on_hidden_close).build();
    let data = std::env::var_os("LOCALAPPDATA").map(|d| PathBuf::from(d).join("netgeo").join("webview2"));
    let mut shell = Shell {
        native: query_value(&args.url, "native"),
        home,
        control_file: args.control_file,
        context: WebContext::new(data),
        proxy: event_loop.create_proxy(),
    };
    let main = shell.open(&event_loop, &args.url, true)?;
    let mut popouts: Vec<(WindowId, Pane)> = Vec::new();
    let mut maximized = false;

    event_loop.run(move |event, target, flow| {
        *flow = ControlFlow::Wait;
        match event {
            Event::WindowEvent { window_id, event: WindowEvent::CloseRequested, .. } => {
                if window_id == main.window.id() {
                    *flow = ControlFlow::Exit;
                } else {
                    popouts.retain(|(id, _)| *id != window_id);
                }
            }
            Event::WindowEvent { window_id, event: WindowEvent::Resized(_), .. } if window_id == main.window.id() => {
                if main.window.is_maximized() != maximized {
                    maximized = !maximized;
                    let name = if maximized { "maximize" } else { "restore" };
                    let _ = main.view.evaluate_script(&format!("window.dispatchEvent(new Event('netgeo:{name}'))"));
                }
            }
            Event::UserEvent(Msg::Call { id, name, args }) => {
                let text = |i: usize| args.get(i).and_then(Value::as_str).unwrap_or("");
                let result = match name.as_str() {
                    "minimize" => {
                        main.window.set_minimized(true);
                        Ok(Value::Null)
                    }
                    "toggle_maximize" => {
                        main.window.set_maximized(!main.window.is_maximized());
                        Ok(Value::Null)
                    }
                    "close" => {
                        *flow = ControlFlow::Exit;
                        Ok(Value::Null)
                    }
                    "begin_move" => main.window.drag_window().map(|()| Value::Null).map_err(|e| e.to_string()),
                    "begin_resize" => match resize_direction(text(0)) {
                        Some(d) => main.window.drag_resize_window(d).map(|()| Value::Null).map_err(|e| e.to_string()),
                        None => Err("unknown edge".into()),
                    },
                    "button_layout" => Ok(json!({ "side": "right", "order": ["minimize", "maximize", "close"] })),
                    "open_console" => Ok(Value::Bool(
                        match console_url(&shell.home, shell.native.as_deref(), text(0)).map(|u| shell.open(target, &u, false)) {
                            Some(Ok(pane)) => {
                                popouts.push((pane.window.id(), pane));
                                true
                            }
                            Some(Err(e)) => {
                                eprintln!("[netgeo-shell] console window: {e}");
                                false
                            }
                            None => false,
                        },
                    )),
                    "switch_runtime_profile" => match shell.control_file.clone() {
                        Some(control) => {
                            let proxy = shell.proxy.clone();
                            std::thread::spawn(move || { // the health check can take seconds
                                let result = switch_runtime(&control, &args);
                                let then_close = result.is_ok();
                                let _ = proxy.send_event(Msg::Reply { id, result, then_close });
                            });
                            return;
                        }
                        None => Err("Runtime switching is unavailable outside the managed native launcher.".into()),
                    },
                    _ => Err(format!("unknown call {name}")),
                };
                let _ = shell.proxy.send_event(Msg::Reply { id, result, then_close: false });
            }
            Event::UserEvent(Msg::Reply { id, result, then_close }) => {
                let (ok, value) = match result {
                    Ok(v) => (true, v),
                    Err(e) => (false, Value::String(e)),
                };
                let _ = main.view.evaluate_script(&format!("window.__netgeoShell({id}, {ok}, {value})"));
                if then_close {
                    *flow = ControlFlow::Exit;
                }
            }
            _ => {}
        }
    })
}

fn main() {
    let Some(args) = read_args() else {
        // Started on its own (a taskbar pin of this window): start the real program beside or above it.
        if let Some(dir) = std::env::current_exe().ok().and_then(|p| p.parent().map(Path::to_path_buf)) {
            let app = [dir.join("netgeo.exe"), dir.join("..").join("netgeo.exe")].into_iter().find(|p| p.is_file());
            if let Some(app) = app {
                let _ = Command::new(app).spawn();
            }
        }
        return;
    };
    if let Err(e) = run(args) {
        eprintln!("[netgeo-shell] {e}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_our_origin_loads_in_the_window() {
        let home = "http://127.0.0.1:8123";
        assert_eq!(origin("http://127.0.0.1:8123/api/x?native=s"), home);
        assert!(is_ours("http://127.0.0.1:8123/?a=1", home) && is_ours("blob:http://127.0.0.1:8123/1", home));
        for bad in ["http://127.0.0.1:81234/", "http://127.0.0.1:8123.evil.test/", "http://127.0.0.1:8123@evil.test/", "https://example.com", "file:///c:/x", ""] {
            assert!(!is_ours(bad, home), "{bad}");
        }
    }

    #[test]
    fn console_popouts_stay_on_the_console_route() {
        let home = "http://127.0.0.1:1";
        assert_eq!(console_url(home, None, "/console/a?n=1").as_deref(), Some("http://127.0.0.1:1/console/a?n=1"));
        assert_eq!(
            console_url(home, Some("s-1"), "/console/a?n=1").as_deref(),
            Some("http://127.0.0.1:1/api/auth/setup/claim?native=s-1&next=%2Fconsole%2Fa%3Fn%3D1")
        );
        for bad in ["/", "//evil/console/", "/console//evil", "/console/\\evil", "https://evil"] {
            assert!(console_url(home, None, bad).is_none(), "{bad}");
        }
        assert_eq!(query_value("http://h/x?token=t&native=abc&next=/", "native").as_deref(), Some("abc"));
    }
}
