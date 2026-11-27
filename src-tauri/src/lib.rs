mod companion_policy;
mod companion_watchdog;
mod voice_results;
mod companion_source_variants;
pub mod app_control;
pub mod app_event_log;
pub mod browser_workspace;
pub mod cef_helper;
mod browser_chat;
pub mod commands;
pub mod data_dir;
pub mod generation;
pub mod host_api;
pub mod host_projects;
pub mod keychain;
pub mod local_ai;
pub mod logging;
pub mod onboarding;
pub mod runtime;
pub mod runtime_download;
pub mod runtime_hardware;
pub mod runtime_install;
pub mod runtime_manifest;
pub mod runtime_mode;
pub mod sidecar;
pub mod state;
pub mod status_telemetry;
pub mod ui_serving;
pub mod user_models;

use std::sync::Arc;

use state::AppState;
#[cfg(target_os = "macos")]
use tauri::TitleBarStyle;
use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem, Submenu},
    tray::TrayIconBuilder,
    webview::NewWindowResponse,
    Emitter, Manager, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

fn guard_browser_ipc(
    handler: impl Fn(tauri::ipc::Invoke) -> bool + Send + Sync + 'static,
) -> impl Fn(tauri::ipc::Invoke) -> bool + Send + Sync + 'static {
    move |invoke| {
        // External content must not call custom commands, including commands
        // without explicit ACL permission files. Plugin ACL is webview-scoped.
        if browser_workspace::is_untrusted_page(invoke.message.webview_ref().label()) {
            invoke.resolver.reject("外站网页无权调用 Trilobite 命令");
            return true;
        }
        handler(invoke)
    }
}

fn show_quick_capture(app: &tauri::AppHandle) {
    let window = app.get_webview_window("quick-capture").or_else(|| {
        // 平台 conf 若用 windows 数组整表替换且漏写 quick-capture，启动时不会建窗；此处按 config 补建
        let mut cfg = app
            .config()
            .app
            .windows
            .iter()
            .find(|w| w.label == "quick-capture")
            .cloned()?;
        match runtime_mode::SourceRuntimeConfig::from_env() {
            Ok(Some(source)) => match source.webview_url("quick-capture.html") {
                Ok(Some(url)) => cfg.url = url,
                Ok(None) => {}
                Err(error) => {
                    eprintln!("[trilobite] invalid source runtime quick-capture URL: {error}");
                    return None;
                }
            },
            Ok(None) => {}
            Err(error) => {
                eprintln!("[trilobite] invalid source runtime quick-capture URL: {error}");
                return None;
            }
        }
        match WebviewWindowBuilder::from_config(app, &cfg) {
            Ok(builder) => builder.build().ok(),
            Err(e) => {
                eprintln!("[tlb] quick-capture from_config failed: {e}");
                None
            }
        }
    });
    if let Some(w) = window {
        let _ = w.center();
        let _ = w.show();
        let _ = w.set_focus();
    } else {
        eprintln!("[tlb] quick-capture window missing");
    }
}

#[tauri::command]
async fn show_quick_capture_window(app: tauri::AppHandle) {
    show_quick_capture(&app);
}

/**
 * 伙伴窗口的两档形态（REQ-152）：展开是协作工作台，收起是常驻桌面的小挂件。
 * 展开态的尺寸与位置记在进程内存里，一次收起—展开往返即可原样回到原处；
 * 进程重启后回到配置文件里的默认展开尺寸。
 */
const COMPANION_EXPANDED_SIZE: (f64, f64) = (1180.0, 780.0);
const COMPANION_EXPANDED_MIN: (f64, f64) = (960.0, 640.0);
const COMPANION_COMPACT_SIZE: (f64, f64) = (118.0, 144.0);
/// 挂件允许缩放的边界：默认尺寸的 1/2 与 2 倍（REQ-158）。
const COMPANION_COMPACT_MIN: (f64, f64) = (59.0, 72.0);
const COMPANION_COMPACT_MAX: (f64, f64) = (236.0, 288.0);
/// 气泡态窗口的下限：再小就没法同时放下机器人和一块可读的气泡（REQ-173）。
const COMPANION_BUBBLE_MIN: (f64, f64) = (240.0, 168.0);

#[derive(Default)]
struct CompanionWindowMemory {
    expanded_size: Option<(f64, f64)>,
    /// 物理坐标，与 outer_position 口径一致，避免跨缩放比时错位。
    expanded_position: Option<(i32, i32)>,
    /// 挂件态上一次合法的等比尺寸，用来判断用户拖的是宽边还是高边。
    compact_size: Option<(f64, f64)>,
    compact: bool,
    /// 气泡态（REQ-173）：窗口临时放大成「机器人 + 气泡」的包围盒。
    /// 等比纠偏与光标跟随都以挂件窗口本身为基准，放大后必须让路，否则会把布局拉回 118:144。
    bubble: bool,
    /// 进入气泡前机器人的屏幕物理矩形 (x, y, w, h)，退出时按它复原。
    bubble_robot: Option<(i32, i32, u32, u32)>,
    /// 进入气泡前的挂件逻辑尺寸：用户可能把挂件缩放过，退出时不能回落到默认值。
    bubble_restore_size: Option<(f64, f64)>,
}


static COMPANION_WINDOW_MEMORY: std::sync::Mutex<Option<CompanionWindowMemory>> =
    std::sync::Mutex::new(None);

/// 读写窗口记忆；锁中毒时取回内部值继续用，不让一次 panic 永久挡住形态切换。
fn companion_window_memory<R>(action: impl FnOnce(&mut CompanionWindowMemory) -> R) -> R {
    let mut guard = match COMPANION_WINDOW_MEMORY.lock() {
        Ok(guard) => guard,
        Err(poisoned) => poisoned.into_inner(),
    };
    action(guard.get_or_insert_with(CompanionWindowMemory::default))
}

/// 把窗口夹回显示器可见区域：缩成挂件或展开回工作台时都不该半截落在屏幕外。
fn clamp_companion_window_into_screen(window: &tauri::WebviewWindow) {
    let monitor = window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten());
    let Some(monitor) = monitor else { return };
    let (Ok(size), Ok(position)) = (window.outer_size(), window.outer_position()) else {
        return;
    };

    let area = monitor.position();
    let max_x = area.x + monitor.size().width as i32 - size.width as i32;
    let max_y = area.y + monitor.size().height as i32 - size.height as i32;
    let x = position.x.clamp(area.x, max_x.max(area.x));
    let y = position.y.clamp(area.y, max_y.max(area.y));
    if x != position.x || y != position.y {
        let _ = window.set_position(tauri::PhysicalPosition::new(x, y));
    }
}

/**
 * 给挂件加系统级的比例约束（macOS）。
 *
 * 拖动边缘时由 AppKit 实时把尺寸锁在 contentAspectRatio 上，四个边角都对、零延迟。
 * 靠 Resized 事后纠正做不到这点：拖左上角时窗口会以左上角为锚点重新变尺寸，
 * 用户看到的是左边缘跳回去，观感上就是「缩小之后拉不大」。
 * 工作台用 1×1 的缩放步长解除比例约束，不能主动把比例设为 0×0：
 * AppKit 会在之后的原生拖动缩放中触发 SIGTRAP（SDL #14229）。
 */
#[cfg(target_os = "macos")]
fn set_companion_compact_aspect(window: &tauri::WebviewWindow, locked: bool) -> Result<(), String> {
    let _main_thread = objc2::MainThreadMarker::new()
        .ok_or_else(|| "伙伴窗口缩放约束必须在主线程修改".to_string())?;
    let handle = window.ns_window().map_err(|error| error.to_string())?;
    // SAFETY: 当前位于主线程，handle 是仍由 window 持有的 NSWindow 指针。
    unsafe {
        if locked {
            let size = objc2_foundation::NSSize {
                width: COMPANION_COMPACT_SIZE.0,
                height: COMPANION_COMPACT_SIZE.1,
            };
            let _: () = objc2::msg_send![
                handle as *mut objc2::runtime::AnyObject,
                setContentAspectRatio: size
            ];
        } else {
            // 比例与缩放步长互斥；恢复正常步长即可清除等比约束。
            let increments = objc2_foundation::NSSize {
                width: 1.0,
                height: 1.0,
            };
            let _: () = objc2::msg_send![
                handle as *mut objc2::runtime::AnyObject,
                setContentResizeIncrements: increments
            ];
        }
    }
    Ok(())
}

#[cfg(not(target_os = "macos"))]
fn set_companion_compact_aspect(_window: &tauri::WebviewWindow, _locked: bool) -> Result<(), String> {
    Ok(())
}

/// 非 macOS 的兜底：没有系统级比例约束，只能在 Resized 之后把尺寸拉回来。
///
/// macOS 走 setContentAspectRatio，这里留空——两套约束同时存在会互相拉扯，
/// 反而把用户刚拖出来的尺寸弹回旧值。
#[cfg(not(target_os = "macos"))]
fn keep_companion_compact_aspect(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("companion-control") else {
        return;
    };
    let (compact, bubble, previous) =
        companion_window_memory(|memory| (memory.compact, memory.bubble, memory.compact_size));
    if !compact || bubble {
        // 工作台是自由比例、气泡态是「机器人 + 气泡」的包围盒（REQ-173）：
        // 两者的 Resized 都不该被拉回挂件的 118:144。
        return;
    }
    let Ok(size) = window.inner_size() else {
        return;
    };
    let scale = window.scale_factor().unwrap_or(1.0);
    let current = (
        f64::from(size.width) / scale,
        f64::from(size.height) / scale,
    );
    let aspect = COMPANION_COMPACT_SIZE.0 / COMPANION_COMPACT_SIZE.1;
    let previous = previous.unwrap_or(COMPANION_COMPACT_SIZE);

    // 被拖得更多的那条边决定目标尺寸：拖宽就按宽算高，拖高就按高算宽。
    let width_delta = ((current.0 - previous.0) / previous.0).abs();
    let height_delta = ((current.1 - previous.1) / previous.1).abs();
    let width = if width_delta >= height_delta {
        current.0
    } else {
        current.1 * aspect
    };
    let width = width.clamp(COMPANION_COMPACT_MIN.0, COMPANION_COMPACT_MAX.0);
    let height = width / aspect;

    // 已经在比例上就别再碰窗口，否则每次 Resized 都会再触发一次自己的纠正。
    if (width - current.0).abs() < 0.5 && (height - current.1).abs() < 0.5 {
        companion_window_memory(|memory| memory.compact_size = Some(current));
        return;
    }

    companion_window_memory(|memory| memory.compact_size = Some((width, height)));
    let _ = window.set_size(tauri::LogicalSize::new(width, height));
}

#[cfg(target_os = "macos")]
fn keep_companion_compact_aspect(_app: &tauri::AppHandle) {}

/**
 * 切换伙伴窗口形态。展开态的最小尺寸是 960×640，直接 set_size 到挂件尺寸会被系统钳回，
 * 所以收起必须先解除最小尺寸约束；展开反过来要先放大再恢复约束，顺序不能换。
 */
#[tauri::command]
async fn set_companion_window_mode(app: tauri::AppHandle, mode: String) -> Result<(), String> {
    // async command 在工作线程执行。整次切换在主线程内有序完成，尤其不能
    // 从工作线程直接向裸 NSWindow 指针发送 AppKit 消息。
    let (sender, receiver) = tokio::sync::oneshot::channel();
    let handle = app.clone();
    app.run_on_main_thread(move || {
        let _ = sender.send(apply_companion_window_mode(&handle, &mode));
    })
    .map_err(|error| error.to_string())?;
    receiver.await.map_err(|error| error.to_string())?
}

fn apply_companion_window_mode(app: &tauri::AppHandle, mode: &str) -> Result<(), String> {
    let window = app
        .get_webview_window("companion-control")
        .ok_or_else(|| "伙伴窗口尚未创建".to_string())?;

    // 气泡态是挂件的子态（REQ-173）：切形态时先让它让位，并把机器人的屏幕位置取出来回位，
    // 否则放大后的窗口会被当成「挂件当前尺寸」记进记忆里。
    let bubble_robot = companion_window_memory(|memory| {
        memory.bubble = false;
        memory.bubble_restore_size = None;
        memory.bubble_robot.take()
    });

    match mode {
        "compact" => {
            let scale = window.scale_factor().unwrap_or(1.0);
            let size = window
                .inner_size()
                .map(|size| {
                    (
                        f64::from(size.width) / scale,
                        f64::from(size.height) / scale,
                    )
                })
                .ok();
            let position = bubble_robot
                .map(|(x, y, _, _)| tauri::PhysicalPosition::new(x, y))
                .or_else(|| window.outer_position().ok());
            companion_window_memory(|memory| {
                if !memory.compact && bubble_robot.is_none() {
                    memory.expanded_size = size;
                    memory.expanded_position = position.map(|point| (point.x, point.y));
                }
                memory.compact = true;
                memory.compact_size = Some(COMPANION_COMPACT_SIZE);
            });

            // 顺序不能换：先设上限会把 1180 宽的窗口立刻钳到 236，随之而来的 Resized
            // 会被记成「用户拖到了 2 倍」，默认尺寸就变大再也回不去了。
            // 所以先下界 → 落回默认尺寸 → 最后才设上界（此时 118 远小于 236，不会触发钳制）。
            window
                .set_min_size(Some(tauri::LogicalSize::new(
                    COMPANION_COMPACT_MIN.0,
                    COMPANION_COMPACT_MIN.1,
                )))
                .map_err(|error| error.to_string())?;
            window
                .set_size(tauri::LogicalSize::new(
                    COMPANION_COMPACT_SIZE.0,
                    COMPANION_COMPACT_SIZE.1,
                ))
                .map_err(|error| error.to_string())?;
            window
                .set_max_size(Some(tauri::LogicalSize::new(
                    COMPANION_COMPACT_MAX.0,
                    COMPANION_COMPACT_MAX.1,
                )))
                .map_err(|error| error.to_string())?;
            // 系统级比例约束：拖动时由 AppKit 实时保持 118:144，拖任意一条边都成立。
            set_companion_compact_aspect(&window, true)?;
            // 常驻挂件要压在其他窗口之上；展开回工作台时再取消。
            window
                .set_always_on_top(true)
                .map_err(|error| error.to_string())?;
            clamp_companion_window_into_screen(&window);
        }
        "expanded" => {
            let (size, position) = companion_window_memory(|memory| {
                memory.compact = false;
                (
                    memory.expanded_size.unwrap_or(COMPANION_EXPANDED_SIZE),
                    memory.expanded_position,
                )
            });

            window
                .set_always_on_top(false)
                .map_err(|error| error.to_string())?;
            // 工作台要自由比例，先解除系统级等比约束再放大。
            set_companion_compact_aspect(&window, false)?;
            // 先解除挂件的尺寸上限，否则 1180 宽的工作台会被钳回 236。
            window
                .set_max_size(None::<tauri::LogicalSize<f64>>)
                .map_err(|error| error.to_string())?;
            window
                .set_size(tauri::LogicalSize::new(
                    size.0.max(COMPANION_EXPANDED_MIN.0),
                    size.1.max(COMPANION_EXPANDED_MIN.1),
                ))
                .map_err(|error| error.to_string())?;
            window
                .set_min_size(Some(tauri::LogicalSize::new(
                    COMPANION_EXPANDED_MIN.0,
                    COMPANION_EXPANDED_MIN.1,
                )))
                .map_err(|error| error.to_string())?;
            if let Some((x, y)) = position {
                let _ = window.set_position(tauri::PhysicalPosition::new(x, y));
            }
            clamp_companion_window_into_screen(&window);
            let _ = window.set_focus();
        }
        other => return Err(format!("未知的伙伴窗口形态：{other}")),
    }

    Ok(())
}

#[derive(serde::Serialize)]
struct CompanionBubbleRect {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct CompanionScreenMetrics {
    /// 机器人在屏幕上的物理矩形——挂件窗口本身就是机器人的外框。
    robot: CompanionBubbleRect,
    /// 机器人所在显示器的工作区（物理像素，已扣菜单栏与 Dock）。
    work_area: CompanionBubbleRect,
    scale_factor: f64,
}

/**
 * 气泡选边要用到的屏幕事实（REQ-173）：机器人在哪、它所在显示器还剩多少可用空间。
 *
 * 只读、不做任何窗口改动，前端据此在四种朝向上挑一个。
 */
#[tauri::command]
fn get_companion_screen_metrics(app: tauri::AppHandle) -> Result<CompanionScreenMetrics, String> {
    let window = app
        .get_webview_window("companion-control")
        .ok_or_else(|| "伙伴窗口尚未创建".to_string())?;
    let position = window.outer_position().map_err(|error| error.to_string())?;
    let size = window.outer_size().map_err(|error| error.to_string())?;
    let monitor = window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten())
        .ok_or_else(|| "找不到伙伴窗口所在的显示器".to_string())?;
    let work = monitor.work_area();
    // 气泡态下窗口已经放大成包围盒，不能再把整窗当成机器人：优先用进入气泡前记下的机器人矩形。
    let robot = companion_window_memory(|memory| memory.bubble_robot);
    let (robot_x, robot_y, robot_width, robot_height) = match robot {
        Some((x, y, width, height)) => (
            f64::from(x),
            f64::from(y),
            f64::from(width),
            f64::from(height),
        ),
        None => (
            f64::from(position.x),
            f64::from(position.y),
            f64::from(size.width),
            f64::from(size.height),
        ),
    };
    Ok(CompanionScreenMetrics {
        robot: CompanionBubbleRect {
            x: robot_x,
            y: robot_y,
            width: robot_width,
            height: robot_height,
        },
        work_area: CompanionBubbleRect {
            x: f64::from(work.position.x),
            y: f64::from(work.position.y),
            width: f64::from(work.size.width),
            height: f64::from(work.size.height),
        },
        scale_factor: window.scale_factor().unwrap_or(1.0),
    })
}

#[derive(serde::Deserialize)]
struct CompanionBubbleFrame {
    width: f64,
    height: f64,
    x: f64,
    y: f64,
}

/**
 * 进入、调整或退出气泡形态（REQ-173）。
 *
 * 传入 frame 时窗口放大成「机器人 + 气泡」的包围盒；传 None 时回到进入前的挂件尺寸与机器人原位。
 * 位置由前端按机器人的屏幕矩形反推后传入，这里**不做屏幕夹取**——一夹就会把机器人挪走，
 * 而机器人原地不动是这块界面的硬约束。
 */
#[tauri::command]
async fn set_companion_bubble_frame(
    app: tauri::AppHandle,
    frame: Option<CompanionBubbleFrame>,
) -> Result<(), String> {
    // 与形态切换同理：整次调整在主线程内有序列完成，不能从工作线程碰裸 NSWindow 指针。
    let (sender, receiver) = tokio::sync::oneshot::channel();
    let handle = app.clone();
    app.run_on_main_thread(move || {
        let _ = sender.send(apply_companion_bubble_frame(&handle, frame));
    })
    .map_err(|error| error.to_string())?;
    receiver.await.map_err(|error| error.to_string())?
}

fn apply_companion_bubble_frame(
    app: &tauri::AppHandle,
    frame: Option<CompanionBubbleFrame>,
) -> Result<(), String> {
    let window = app
        .get_webview_window("companion-control")
        .ok_or_else(|| "伙伴窗口尚未创建".to_string())?;
    let scale = window.scale_factor().unwrap_or(1.0);

    match frame {
        Some(frame) => {
            let size = window.inner_size().map_err(|error| error.to_string())?;
            let outer = window.outer_size().map_err(|error| error.to_string())?;
            let position = window.outer_position().ok();
            // 只在首次进入时记录：换方向会反复调用，第二次记下的就已经是放大后的窗口了。
            companion_window_memory(|memory| {
                if !memory.bubble {
                    memory.bubble = true;
                    memory.compact = true;
                    memory.bubble_restore_size = Some((
                        f64::from(size.width) / scale,
                        f64::from(size.height) / scale,
                    ));
                    memory.bubble_robot =
                        position.map(|point| (point.x, point.y, outer.width, outer.height));
                }
            });

            window
                .set_always_on_top(true)
                .map_err(|error| error.to_string())?;
            // 挂件的等比约束会把放大后的窗口按 118:144 拉回来，必须先解除。
            set_companion_compact_aspect(&window, false)?;
            window
                .set_max_size(None::<tauri::LogicalSize<f64>>)
                .map_err(|error| error.to_string())?;
            window
                .set_min_size(Some(tauri::LogicalSize::new(
                    COMPANION_BUBBLE_MIN.0,
                    COMPANION_BUBBLE_MIN.1,
                )))
                .map_err(|error| error.to_string())?;
            window
                .set_size(tauri::LogicalSize::new(frame.width, frame.height))
                .map_err(|error| error.to_string())?;
            window
                .set_position(tauri::PhysicalPosition::new(
                    frame.x.round() as i32,
                    frame.y.round() as i32,
                ))
                .map_err(|error| error.to_string())?;
            Ok(())
        }
        None => {
            let (restore, robot) = companion_window_memory(|memory| {
                let restore = memory.bubble_restore_size.take();
                let robot = memory.bubble_robot.take();
                memory.bubble = false;
                memory.compact = true;
                (restore, robot)
            });

            window
                .set_always_on_top(true)
                .map_err(|error| error.to_string())?;
            // 顺序同收起挂件：先下界 → 落回挂件尺寸 → 最后设上界，否则会被气泡下限或挂件上限钳住。
            window
                .set_min_size(Some(tauri::LogicalSize::new(
                    COMPANION_COMPACT_MIN.0,
                    COMPANION_COMPACT_MIN.1,
                )))
                .map_err(|error| error.to_string())?;
            let (width, height) = restore.unwrap_or(COMPANION_COMPACT_SIZE);
            window
                .set_size(tauri::LogicalSize::new(width, height))
                .map_err(|error| error.to_string())?;
            window
                .set_max_size(Some(tauri::LogicalSize::new(
                    COMPANION_COMPACT_MAX.0,
                    COMPANION_COMPACT_MAX.1,
                )))
                .map_err(|error| error.to_string())?;
            set_companion_compact_aspect(&window, true)?;
            if let Some((x, y, _, _)) = robot {
                let _ = window.set_position(tauri::PhysicalPosition::new(x, y));
            }
            clamp_companion_window_into_screen(&window);
            Ok(())
        }
    }
}

/**
 * 桌面挂件的光标跟随（REQ-152）：独立窗口的 webview 只在自己身上收得到 pointermove，
 * 鼠标一离开窗口机器人就僵住不动；参考项目在网页里靠 window mousemove 就能跟。
 * 这里直接在系统层读光标位置，换算成「相对窗口中心、260pt 走满偏转」的归一化偏移推给前端。
 * 只在挂件态推送，工作台态不该每 70ms 打扰一次事件循环。
 *
 * 两个平台都要起：这个线程原来只在 macOS 上编译，Windows 上等于没有光标来源，
 * 机器人只会对着正前方不动（前端只监听 companion-pointer 事件，没有窗口内 fallback）。
 */

/// 读全局光标，统一成「主屏左上原点、逻辑点」口径（与 outer_position/inner_size 同一口径）。
///
/// macOS 直接读 CGEvent：tao 的 `cursor_position()` 在 macOS 上拿 `pixels_high`（物理像素）
/// 去减 `NSEvent::mouseLocation` 的逻辑 y（tao-0.34.8 macos/util/mod.rs），Retina 下 y 会偏，
/// 转头方向跟着歪，所以这里保留手写读取。
#[cfg(target_os = "macos")]
fn companion_cursor_point(_window: &tauri::WebviewWindow, _scale: f64) -> Option<(f64, f64)> {
    use std::os::raw::c_void;

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct CGPoint {
        x: f64,
        y: f64,
    }

    extern "C" {
        fn CGEventCreate(source: *const c_void) -> *mut c_void;
        fn CGEventGetLocation(event: *mut c_void) -> CGPoint;
        fn CFRelease(cf: *const c_void);
    }

    // CGEventGetLocation 用主屏左上原点、单位点，和窗口坐标同一口径。
    unsafe {
        let event = CGEventCreate(std::ptr::null());
        if event.is_null() {
            return None;
        }
        let point = CGEventGetLocation(event);
        CFRelease(event.cast());
        Some((point.x, point.y))
    }
}

/// Windows 走 `GetCursorPos`（tauri 的 `cursor_position()`）：主屏左上原点的物理像素，
/// 除以窗口缩放后与 macOS 分支同为逻辑点。光标落在别的缩放比的显示器上时按窗口缩放近似，
/// 只影响偏转幅度、不影响方向。
#[cfg(target_os = "windows")]
fn companion_cursor_point(window: &tauri::WebviewWindow, scale: f64) -> Option<(f64, f64)> {
    let point = window.cursor_position().ok()?;
    Some((point.x / scale, point.y / scale))
}

#[cfg(any(target_os = "macos", target_os = "windows"))]
fn spawn_companion_pointer_watcher(app: &tauri::AppHandle) {
    use std::sync::Once;

    /// 光标离开窗口中心多少点算走满 1.0；太小会一直顶在极限，太大又看不出转头。
    const FULL_SCALE_POINTS: f64 = 260.0;

    static STARTED: Once = Once::new();
    STARTED.call_once(|| {
        let handle = app.clone();
        std::thread::spawn(move || {
            let mut last = (f32::NAN, f32::NAN);
            loop {
                std::thread::sleep(std::time::Duration::from_millis(70));
                let Some(window) = handle.get_webview_window("companion-control") else {
                    continue;
                };
                if !window.is_visible().unwrap_or(false) {
                    continue;
                }
                let Ok(scale) = window.scale_factor() else {
                    continue;
                };
                if scale <= 0.0 {
                    continue;
                }
                let (compact, bubble, robot_rect) = companion_window_memory(|memory| {
                    (memory.compact, memory.bubble, memory.bubble_robot)
                });
                // 只在挂件/气泡态跟随；工作台态是一整块工作区，追光标只会让人分神。
                if !compact {
                    continue;
                }
                // 气泡态（REQ-173）窗口会放大，但机器人仍留在放大前那块矩形里（bubbleFrame
                // 保证它一格都不动）。所以基准要换成记下的机器人矩形中心：
                // 继续拿放大后的窗口中心推偏转，头会整体朝一侧歪。
                let (center_x, center_y) = match robot_rect {
                    Some((x, y, w, h)) if bubble && w > 0 && h > 0 => (
                        f64::from(x) / scale + f64::from(w) / scale / 2.0,
                        f64::from(y) / scale + f64::from(h) / scale / 2.0,
                    ),
                    _ => {
                        let (Ok(position), Ok(size)) =
                            (window.outer_position(), window.inner_size())
                        else {
                            continue;
                        };
                        let width = f64::from(size.width) / scale;
                        let height = f64::from(size.height) / scale;
                        if width <= 0.0 || height <= 0.0 {
                            continue;
                        }
                        (
                            f64::from(position.x) / scale + width / 2.0,
                            f64::from(position.y) / scale + height / 2.0,
                        )
                    }
                };

                let Some((pointer_x, pointer_y)) = companion_cursor_point(&window, scale) else {
                    continue;
                };

                let next = (
                    ((pointer_x - center_x) / FULL_SCALE_POINTS).clamp(-1.0, 1.0) as f32,
                    ((pointer_y - center_y) / FULL_SCALE_POINTS).clamp(-1.0, 1.0) as f32,
                );
                // 光标静止时不要空转推事件：变化不到 0.8% 就当没动。
                if (next.0 - last.0).abs() < 0.008 && (next.1 - last.1).abs() < 0.008 {
                    continue;
                }
                last = next;
                let _ = handle.emit("companion-pointer", (next.0, next.1));
            }
        });
    });
}

fn show_companion_control(app: &tauri::AppHandle) {
    // 只有首次创建才居中；此后每次打开都保留用户拖动后的位置（REQ-152）。
    let existed = app.get_webview_window("companion-control").is_some();
    let window = app.get_webview_window("companion-control").or_else(|| {
        let mut cfg = app
            .config()
            .app
            .windows
            .iter()
            .find(|w| w.label == "companion-control")
            .cloned()?;

        // 收成挂件时要像参考项目的机器人那样悬浮在桌面上：画布透明、关掉系统方形阴影，
        // 阴影交给 3D 场景自己画（REQ-152）。展开态内容自带背景色，透明不影响观感。
        //
        // Windows 侧必须同样设：tao 靠 DWM blur-behind 让窗口底色透明，wry 在
        // `attributes.transparent` 时把 WebView2 默认背景设成全透明，两者缺一就会露出
        // 一块不透明方框——Windows 上窗口类背景是黑的，所以挂件外面是那圈黑框。
        cfg.transparent = true;
        cfg.shadow = false;
        #[cfg(target_os = "macos")]
        {
            // 挂件大多数时间是非活动窗口：macOS 默认会把激活它的第一次点击整个吃掉，
            // 于是 data-tauri-drag-region 收不到 mousedown（拖不动）、屏幕手势收不到
            // pointerdown（要点两次才进语音）。首点穿透后两者都变成一次点击生效。
            cfg.accept_first_mouse = true;
        }

        // 独立窗口必须和主窗口使用同一份可信 UI 来源：
        // generation 运行时走 nonce 自定义协议，source runtime 走显式 Vite origin，
        // 随包模式则保留配置中的 companion.html。
        if let Some(state) = app.try_state::<AppState>() {
            if let Ok(guard) = state.ui_serving.lock() {
                if let Some(ui_serving) = guard.as_ref() {
                    match ui_serving.window_url().and_then(|url| {
                        url.join("companion.html")
                            .map_err(|error| format!("invalid companion URL: {error}"))
                    }) {
                        Ok(url) => cfg.url = tauri::WebviewUrl::CustomProtocol(url),
                        Err(error) => {
                            eprintln!("[trilobite] invalid generation companion URL: {error}");
                            return None;
                        }
                    }
                }
            }
        } else {
            match runtime_mode::SourceRuntimeConfig::from_env() {
                Ok(Some(source)) => match source.webview_url("companion.html") {
                    Ok(Some(url)) => cfg.url = url,
                    Ok(None) => {}
                    Err(error) => {
                        eprintln!("[trilobite] invalid source runtime companion URL: {error}");
                        return None;
                    }
                },
                Ok(None) => {}
                Err(error) => {
                    eprintln!("[trilobite] invalid source runtime companion URL: {error}");
                    return None;
                }
            }
        }

        let close_handle = app.clone();
        match WebviewWindowBuilder::from_config(app, &cfg) {
            // 画布底也显式设成全透明：transparent 只改窗口层，webview 自己还带一层默认白底。
            Ok(builder) => match builder
                .background_color(tauri::window::Color(0, 0, 0, 0))
                .build()
            {
                Ok(window) => {
                    // Windows/Linux 会把应用菜单栏画在窗口客户区顶部：挂件态它就是压在机器人
                    // 上方的一条横条，还把 inner_size 挤小、破坏 118:144 等比。伙伴窗口是自绘
                    // 界面（页签 + 关闭按钮），不需要系统菜单；隐藏后把客户区尺寸拉回配置值。
                    #[cfg(not(target_os = "macos"))]
                    {
                        let _ = window.hide_menu();
                        let _ = window.set_size(tauri::LogicalSize::new(cfg.width, cfg.height));
                    }
                    window.on_window_event(move |event| match event {
                        WindowEvent::CloseRequested { api, .. } => {
                            api.prevent_close();
                            let _ = close_handle.emit("voice-window-hidden", "companion-control");
                            if let Some(window) = close_handle.get_webview_window("companion-control") {
                                let _ = window.hide();
                            }
                        }
                        // 挂件只允许等比缩放（REQ-158）：拖动边缘后立刻把比例拉回来。
                        WindowEvent::Resized(_) => keep_companion_compact_aspect(&close_handle),
                        _ => {}
                    });
                    Some(window)
                }
                Err(error) => {
                    eprintln!("[trilobite] companion-control build failed: {error}");
                    None
                }
            },
            Err(error) => {
                eprintln!("[trilobite] companion-control from_config failed: {error}");
                None
            }
        }
    });
    if let Some(window) = window {
        if !existed {
            let _ = window.center();
        }
        let _ = window.show();
        let _ = window.set_focus();
        // 挂件要跟着桌面上任意位置的光标转头；函数内部用 Once 保证只起一个线程。
        #[cfg(any(target_os = "macos", target_os = "windows"))]
        spawn_companion_pointer_watcher(app);
    } else {
        eprintln!("[trilobite] companion-control window missing");
    }
}

#[tauri::command]
async fn show_companion_control_window(app: tauri::AppHandle) {
    show_companion_control(&app);
}

#[cfg(target_os = "macos")]
pub(crate) fn position_macos_traffic_lights(window: &tauri::WebviewWindow) -> tauri::Result<()> {
    window.with_webview(|webview| unsafe {
        use objc2_app_kit::{NSView, NSWindow, NSWindowButton};

        let window: &NSWindow = &*webview.ns_window().cast();
        let Some(close) = window.standardWindowButton(NSWindowButton::CloseButton) else {
            return;
        };
        let Some(minimize) = window.standardWindowButton(NSWindowButton::MiniaturizeButton) else {
            return;
        };
        let maximize = window.standardWindowButton(NSWindowButton::ZoomButton);

        let close_rect = NSView::frame(&close);
        let title_bar_height = close_rect.size.height + 25.0;
        let title_bar_container = close.superview().unwrap().superview().unwrap();
        let mut title_bar_rect = NSView::frame(&title_bar_container);
        title_bar_rect.size.height = title_bar_height;
        title_bar_rect.origin.y = window.frame().size.height - title_bar_height;
        title_bar_container.setFrame(title_bar_rect);

        let spacing = NSView::frame(&minimize).origin.x - close_rect.origin.x;
        for (index, button) in [Some(close), Some(minimize), maximize]
            .into_iter()
            .flatten()
            .enumerate()
        {
            let mut origin = NSView::frame(&button).origin;
            origin.x = 14.0 + index as f64 * spacing;
            button.setFrameOrigin(origin);
        }
    })
}

#[tauri::command]
async fn hide_quick_capture_window(app: tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("quick-capture") {
        let _ = w.hide();
    }
}

#[tauri::command]
async fn hide_companion_control_window(app: tauri::AppHandle) {
    let _ = app.emit("voice-window-hidden", "companion-control");
    let restore = app.clone();
    let _ = app.run_on_main_thread(move || {
        // 收起前若还停在气泡形态（REQ-173），先按挂件复原：下次打开不该是一块放大的透明板。
        if companion_window_memory(|memory| memory.bubble) {
            let _ = apply_companion_bubble_frame(&restore, None);
        }
        if let Some(window) = restore.get_webview_window("companion-control") {
            let _ = window.hide();
        }
    });
}

fn setup_platform_window(
    app: &mut tauri::App,
    ui_serving: Option<&crate::ui_serving::UiServingConfig>,
) -> Result<(), Box<dyn std::error::Error>> {
    // 从 config 读取 main 窗口配置（create=false，此处手动创建以便附加 on_navigation）
    let mut main_config = app
        .config()
        .app
        .windows
        .iter()
        .find(|w| w.label == "main")
        .cloned()
        .ok_or("main window config not found")?;
    let source_runtime = runtime_mode::SourceRuntimeConfig::from_env()
        .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidInput, error))?;
    if let Some(ui_serving) = ui_serving {
        // 外部 generation dist：经带 nonce 的自定义协议加载，不经过 loopback HTTP。
        tracing::info!(
            "ui serving nonce={} root={}",
            ui_serving.nonce(),
            ui_serving.dist_root().display()
        );
        main_config.url = tauri::WebviewUrl::CustomProtocol(
            ui_serving
                .window_url()
                .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidInput, error))?,
        );
    } else if let Some(source_runtime) = source_runtime.as_ref() {
        if let Some(url) = source_runtime
            .webview_url("")
            .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidInput, error))?
        {
            tracing::info!(
                "source runtime instance={} root={:?} ui={url}",
                source_runtime.instance_id,
                source_runtime.source_root
            );
            main_config.url = url;
        }
    }

    let source_ui_origin = source_runtime
        .as_ref()
        .and_then(|runtime| runtime.ui_url.as_ref())
        .map(|url| url.origin());
    let custom_ui_scheme = ui_serving.map(|ui| ui.scheme());
    let navigation_app_handle = app.handle().clone();
    let new_window_app_handle = app.handle().clone();
    let _win = WebviewWindowBuilder::from_config(app, &main_config)?
        .on_navigation(move |url| {
            // 只允许应用内 URL；外部链接由 JS 层通过 shell:open 处理
            let scheme = url.scheme();
            let host = url.host_str().unwrap_or("");
            let loopback_http = (scheme == "http" || scheme == "https")
                && (host == "localhost" || host == "127.0.0.1" || host == "tauri.localhost");
            // 自定义协议实例只在 app 内导航；不再把任意 loopback 页面视为可信 UI。
            let allowed_http = if custom_ui_scheme.is_some() {
                false
            } else if let Some(origin) = source_ui_origin.as_ref() {
                url.origin() == *origin
            } else {
                loopback_http
            };
            let allowed_custom = custom_ui_scheme.is_some_and(|allowed| scheme == allowed);
            let allowed = scheme == "tauri"
                || scheme == "asset"
                || scheme == "blob"
                || scheme == "data"
                || allowed_http
                || allowed_custom;
            if !allowed {
                let _ = navigation_app_handle.emit("tlb:route-link", url.to_string());
            }
            allowed
        })
        .on_new_window(move |url, _features| {
            // 阻止 WKWebView createWebViewWith 打开系统浏览器。
            // target="_blank" 锚点点击会在 JS 事件之前触发此回调；
            // 同时把 URL 发回前端，继续走统一链接路由。
            let _ = new_window_app_handle.emit("tlb:route-link", url.to_string());
            NewWindowResponse::Deny
        })
        .build()?;

    if let Some(win) = app.get_webview_window("main") {
        #[cfg(target_os = "macos")]
        {
            win.set_title_bar_style(TitleBarStyle::Overlay)?;
            win.set_title("")?;

            // macOS 会在窗口首次显示/聚焦时再次布局原生标题栏，因此延迟到布局完成后定位。
            let initial_window = win.clone();
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(std::time::Duration::from_millis(300)).await;
                let _ = position_macos_traffic_lights(&initial_window);
            });

            let focused_window = win.clone();
            win.on_window_event(move |event| {
                if matches!(event, WindowEvent::Focused(true)) {
                    let window = focused_window.clone();
                    tauri::async_runtime::spawn(async move {
                        tokio::time::sleep(std::time::Duration::from_millis(50)).await;
                        let _ = position_macos_traffic_lights(&window);
                    });
                }
            });
        }
        #[cfg(not(target_os = "macos"))]
        {
            // decorations 已在 tauri.windows.conf.json 设为 false；此处再设一次兜底
            win.set_decorations(false)?;
            win.set_title("Trilobite")?;
            let _ = win.show();
            let _ = win.set_focus();
        }
    }
    Ok(())
}

/// 应用菜单（macOS 原生菜单栏；Windows / Linux 由前端标题栏菜单渲染）。
///
/// 菜单项 id 必须与 `ui/src/appMenu.ts` 的 `AppMenuAction` 保持一致：
/// 未在 `on_menu_event` 里直接消化的 id，会经 `app-menu-action` 事件交给前端分发。
fn setup_app_menu(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    // ── Trilobite（macOS 上即应用菜单）───────────────────────────────────
    let about = MenuItem::with_id(app, "open-settings-about", "关于 Trilobite", true, None::<&str>)?;
    let settings = MenuItem::with_id(app, "open-settings", "设置", true, None::<&str>)?;
    let app_sep = PredefinedMenuItem::separator(app)?;
    let quit = MenuItem::with_id(app, "quit", "退出 Trilobite", true, Some("CmdOrCtrl+Q"))?;
    let app_menu = Submenu::with_items(app, "Trilobite", true, &[&about, &settings, &app_sep, &quit])?;

    // ── 编辑 ─────────────────────────────────────────────────────
    let undo = PredefinedMenuItem::undo(app, Some("撤销"))?;
    let redo = PredefinedMenuItem::redo(app, Some("重做"))?;
    let edit_sep1 = PredefinedMenuItem::separator(app)?;
    let cut = PredefinedMenuItem::cut(app, Some("剪切"))?;
    let copy = PredefinedMenuItem::copy(app, Some("复制"))?;
    let paste = PredefinedMenuItem::paste(app, Some("粘贴"))?;
    let select_all = PredefinedMenuItem::select_all(app, Some("全选"))?;
    let edit_sep2 = PredefinedMenuItem::separator(app)?;
    let search = MenuItem::with_id(app, "search", "在工作区中搜索", true, Some("CmdOrCtrl+K"))?;
    let edit = Submenu::with_items(
        app,
        "编辑",
        true,
        &[
            &undo,
            &redo,
            &edit_sep1,
            &cut,
            &copy,
            &paste,
            &select_all,
            &edit_sep2,
            &search,
        ],
    )?;

    // ── 查看 ─────────────────────────────────────────────────────
    let workspace = MenuItem::with_id(app, "open-workspace", "工作区", true, None::<&str>)?;
    let gallery = MenuItem::with_id(app, "open-gallery", "Gallery", true, None::<&str>)?;
    let projects = MenuItem::with_id(app, "open-projects", "项目空间", true, None::<&str>)?;
    let agent = MenuItem::with_id(app, "open-agent", "Agent", true, None::<&str>)?;
    let companion = MenuItem::with_id(app, "open-companion", "伙伴智能体", true, None::<&str>)?;
    let git = MenuItem::with_id(app, "open-git", "Git", true, None::<&str>)?;
    let view_sep = PredefinedMenuItem::separator(app)?;
    let ai_panel = MenuItem::with_id(app, "toggle-agent-panel", "Agent 面板", true, None::<&str>)?;
    let view = Submenu::with_items(
        app,
        "查看",
        true,
        &[
            &workspace,
            &gallery,
            &projects,
            &agent,
            &companion,
            &git,
            &view_sep,
            &ai_panel,
        ],
    )?;

    // ── 窗口 ─────────────────────────────────────────────────────
    // 最小化 / 最大化还原在 `on_menu_event` 里直接操作主窗口，不经前端分发。
    let minimize = MenuItem::with_id(app, "minimize-window", "最小化", true, None::<&str>)?;
    let maximize =
        MenuItem::with_id(app, "toggle-maximize-window", "最大化 / 还原", true, None::<&str>)?;
    let window_sep = PredefinedMenuItem::separator(app)?;
    let hide = MenuItem::with_id(app, "hide-window", "隐藏到托盘", true, None::<&str>)?;
    let window = Submenu::with_items(
        app,
        "窗口",
        true,
        &[&minimize, &maximize, &window_sep, &hide],
    )?;

    let menu = Menu::with_items(app, &[&app_menu, &edit, &view, &window])?;
    app.set_menu(menu)?;
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let ui_serving = match ui_serving::UiServingConfig::from_env() {
        Ok(Some(config)) => Some(Arc::new(config)),
        Ok(None) => None,
        Err(error) => {
            eprintln!("[trilobite] invalid UI serving config: {error}");
            None
        }
    };

    let mut builder = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_notification::init())
        .register_uri_scheme_protocol(browser_workspace::DEMO_SCHEME, |_, request| browser_workspace::demo_response(request))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _shortcut, event| {
                    if event.state() == ShortcutState::Pressed {
                        show_quick_capture(app);
                    }
                })
                .build(),
        );
    if let Some(config) = ui_serving.clone() {
        builder = builder.register_uri_scheme_protocol(ui_serving::UI_SCHEME, move |_ctx, request| {
            config.handle_request(request)
        });
    }

    builder
        .setup(move |app| {
            // ── 应用状态初始化 ────────────────────────────────────────
            let tauri_data_dir = app.path().app_data_dir().map_err(|e| {
                tauri::Error::Io(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    e.to_string(),
                ))
            })?;
            let home_dir = app.path().home_dir().map_err(|e| {
                tauri::Error::Io(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    e.to_string(),
                ))
            })?;
            let data_dir = crate::data_dir::resolve_and_absorb(&home_dir, &tauri_data_dir)
                .map_err(|e| {
                    tauri::Error::Io(std::io::Error::new(std::io::ErrorKind::Other, e))
                })?;
            app.manage(browser_workspace::BrowserWorkspaceState { data_root: data_dir.clone() });
            app.manage(cef_helper::CefHelperState::default());
            // Published so the sidecar agent can drive the same page the browser
            // window shows, instead of only the in-window pane.
            app.manage(browser_chat::BrowserSession::default());
            crate::logging::init(&data_dir);
            // 源码运行时可能不在 `.app`/Cargo `target` 目录内，此时 Tauri
            // `resource_dir()` 会返回 UnknownPath。回退到可执行文件目录（或数据根），
            // 源码 sidecar 与内嵌 manifest 不依赖 bundle 资源。
            let resource_dir = app.path().resource_dir().unwrap_or_else(|_| {
                std::env::current_exe()
                    .ok()
                    .and_then(|exe| exe.parent().map(std::path::Path::to_path_buf))
                    .unwrap_or_else(|| data_dir.clone())
            });
            #[cfg(any(debug_assertions, feature = "source-runtime"))]
            if let Err(error) = runtime_manifest::cache_development_manifest_if_present(&data_dir) {
                tracing::warn!("development runtime manifest ignored: {error}");
            }
            // generation 服务模式在创建窗口前解析 baseline/active 指针，避免首帧
            // 命中空 dist。
            if let Some(config) = ui_serving.as_ref() {
                if let Err(error) = ui_serving::configure_generation_serving(config, &data_dir) {
                    tracing::warn!("UI generation serving not configured: {error}");
                }
            }
            let app_state = AppState::init(data_dir, resource_dir)
                .map_err(|e| tauri::Error::Io(std::io::Error::new(std::io::ErrorKind::Other, e)))?;
            // 事件日志归档（REQ-EVENT-1）：180 天热日志 + 按天 NDJSON。
            // 后台线程执行，失败只记日志；归档是「先落盘再校验再删」，绝不阻塞启动。
            {
                let archive_data_dir = app_state.app_data_dir.clone();
                std::thread::spawn(move || {
                    let conn =
                        match crate::commands::projects::open_trilobite_db(&archive_data_dir) {
                            Ok(conn) => conn,
                            Err(error) => {
                                tracing::warn!("事件归档跳过（打不开事件库）: {error}");
                                return;
                            }
                        };
                    let dir = archive_data_dir.join("events").join("archive");
                    let mut total = 0usize;
                    for _ in 0..20 {
                        match crate::app_event_log::archive(
                            &conn,
                            &dir,
                            crate::app_event_log::DEFAULT_RETENTION_DAYS,
                        ) {
                            Ok(stats) if stats.archived > 0 => total += stats.archived,
                            Ok(_) => break,
                            Err(error) => {
                                tracing::warn!("事件归档中止: {error}");
                                break;
                            }
                        }
                    }
                    if total > 0 {
                        tracing::info!("事件归档完成：{total} 条写入 events/archive");
                    }
                });
            }
            app.manage(app_state);            // 日程提醒：Host 侧常驻轮询，窗口隐藏到托盘时也照常弹通知
            commands::schedule::spawn_reminder_loop(app.handle().clone());
            if let Some(config) = ui_serving.as_ref() {
                *app.state::<AppState>().ui_serving.lock().unwrap() = Some(config.clone());
            }
            setup_platform_window(app, ui_serving.as_deref())?;
            setup_app_menu(app)?;
            // candidate/source 实例不得注册全局快捷键、托盘或默认外部副作用。
            let is_candidate = app.state::<AppState>().runtime.is_candidate();
            let project_data = app.state::<AppState>().project_data_dir();
            app.asset_protocol_scope()
                .allow_directory(project_data.join("assets"), true)?;
            app.asset_protocol_scope()
                .allow_directory(project_data.join("scratch"), true)?;

            // ── 系统托盘 ────────────────────────────────────────────
            if !is_candidate {
                let capture_item =
                    MenuItem::with_id(app, "quick-capture", "快速录入", true, None::<&str>)?;
                let companion_item =
                    MenuItem::with_id(app, "open-companion", "伙伴智能体", true, None::<&str>)?;
                let open_item =
                    MenuItem::with_id(app, "open-main", "打开 Trilobite", true, None::<&str>)?;
                let sep = PredefinedMenuItem::separator(app)?;
                let quit_item =
                    MenuItem::with_id(app, "quit", "退出 Trilobite", true, None::<&str>)?;
                let tray_menu =
                    Menu::with_items(app, &[&capture_item, &companion_item, &open_item, &sep, &quit_item])?;

                let _tray = TrayIconBuilder::new()
                    .icon(app.default_window_icon().unwrap().clone())
                    .menu(&tray_menu)
                    .show_menu_on_left_click(false)
                    .on_menu_event(|app, event| match event.id().as_ref() {
                        "quick-capture" => show_quick_capture(app),
                        "open-companion" => show_companion_control(app),
                        "open-main" => {
                            if let Some(w) = app.get_webview_window("main") {
                                let _ = w.show();
                                let _ = w.set_focus();
                            }
                        }
                        "quit" => app.exit(0),
                        _ => {}
                    })
                    .build(app)?;
            }

            // ── 主窗口关闭 → hide 到托盘（不退出） ──────────────────
            // Windows 上 set_decorations / 初次布局可能误发 CloseRequested，
            // 启动宽限期内忽略，避免「闪一下就进托盘」被当成闪退。
            let main_window = app.get_webview_window("main").unwrap();
            {
                let handle = app.handle().clone();
                let started_at = std::time::Instant::now();
                main_window.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        if started_at.elapsed() < std::time::Duration::from_secs(3) {
                            eprintln!(
                                "[tlb] ignore CloseRequested during startup grace period"
                            );
                            if let Some(w) = handle.get_webview_window("main") {
                                let _ = w.show();
                                let _ = w.set_focus();
                            }
                            return;
                        }
                        if let Some(w) = handle.get_webview_window("main") {
                            let _ = w.hide();
                        }
                    }
                });
            }

            // ── 全局快捷键 Cmd/Ctrl+Shift+Space ─────────────────────
            #[cfg(target_os = "macos")]
            let shortcut = Shortcut::new(Some(Modifiers::SUPER | Modifiers::SHIFT), Code::Space);
            #[cfg(not(target_os = "macos"))]
            let shortcut = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::Space);
            if !is_candidate {
                app.global_shortcut().register(shortcut)?;
            }

            // ── Python sidecar ──────────────────────────────────────
            // 发行版的 sidecar 由前端首次启动准备页在校验并部署运行时后显式启动。
            // 此处只启动 Host API，避免首次启动时 sidecar 与运行时部署发生竞态。
            #[cfg(all(not(debug_assertions), not(feature = "source-runtime")))]
            {
                let handle = app.handle().clone();
                tauri::async_runtime::spawn(async move {
                    match host_api::start(handle.clone()).await {
                        Ok((port, token)) => {
                            let state = handle.state::<AppState>();
                            *state.host_port.lock().unwrap() = Some(port);
                            *state.host_token.lock().unwrap() = Some(token);
                        }
                        Err(error) => tracing::warn!("host api not started: {error}"),
                    }
                });
            }
            #[cfg(any(debug_assertions, feature = "source-runtime"))]
            {
                let app_state = app.state::<AppState>();
                let (
                    active_provider,
                    active_model,
                    active_base_url,
                    image_config,
                    vision_config,
                    science_enabled,
                    solvers_enabled,
                    max_tool_rounds,
                    reflection_before_save,
                    custom_providers,
                    custom_providers_payload,
                ) = {
                    let cfg = app_state.config.read().unwrap();
                    (
                        cfg.llm.provider.clone(),
                        cfg.llm.model.clone(),
                        cfg.llm.base_url.clone(),
                        cfg.image_generation.clone(),
                        cfg.vision.clone(),
                        cfg.science_enabled,
                        cfg.solvers_enabled,
                        cfg.max_tool_rounds,
                        cfg.reflection_before_save,
                        cfg.custom_providers.clone(),
                        cfg.custom_providers_payload(),
                    )
                };
                // 单一 keychain 入口：一次读取所有 API Key（一次密码弹窗）
                let all_keys = keychain::load_all_keys();
                let api_key = all_keys.get(&active_provider).cloned();
                let image_api_key = if image_config.provider == active_provider {
                    api_key.clone()
                } else {
                    all_keys.get(&image_config.provider).cloned()
                };
                let vision_api_key = if vision_config.provider == active_provider {
                    api_key.clone()
                } else if vision_config.provider == image_config.provider {
                    image_api_key.clone()
                } else {
                    all_keys.get(&vision_config.provider).cloned()
                };
                if api_key.is_some() || image_api_key.is_some() {
                    // 启动时把已存密钥的 provider 回写进配置：这是运行时同步，不是用户动作，
                    // 走 quiet 版本以免每次启动都凭空多一条「用户修改了设置」。
                    let _ = app_state.update_config_quiet(|cfg| {
                        if api_key.is_some() {
                            cfg.api_key_providers.insert(active_provider.clone());
                        }
                        if image_api_key.is_some() {
                            cfg.api_key_providers.insert(image_config.provider.clone());
                        }
                        if vision_api_key.is_some() {
                            cfg.api_key_providers.insert(vision_config.provider.clone());
                        }
                    });
                }
                let vault_path = app_state
                    .vault
                    .lock()
                    .unwrap()
                    .root
                    .to_string_lossy()
                    .into_owned();
                let project_id = app_state.vault.lock().unwrap().id.clone();
                let app_data_dir = app_state.app_data_dir.to_string_lossy().into_owned();
                let resource_dir = app_state.resource_dir.clone();
                let (search_engine, google_cse_id) = {
                    let cfg = app_state.config.read().unwrap();
                    (cfg.search.engine.clone(), cfg.search.google_cse_id.clone())
                };
                tracing::info!(
                    "sidecar spawn: provider={} model={} has_key={}",
                    active_provider,
                    active_model,
                    api_key.is_some()
                );
                let handle = app.handle().clone();
                tauri::async_runtime::spawn(async move {
                    let (host_port, host_token) = match host_api::start(handle.clone()).await {
                        Ok((port, token)) => {
                            let state = handle.state::<AppState>();
                            *state.host_port.lock().unwrap() = Some(port);
                            *state.host_token.lock().unwrap() = Some(token.clone());
                            (port, token)
                        }
                        Err(e) => {
                            tracing::warn!("host api not started: {e}");
                            return;
                        }
                    };
                    let startup_state = handle.state::<AppState>();
                    let _spawn_guard = startup_state.sidecar_spawn_lock.lock().await;
                    if startup_state.runtime.sidecar_port().is_some() { return; }
                    let (voice_config, voice_token, voice_allowed) = {
                        let state = handle.state::<AppState>();
                        let config = state.config.read().unwrap().voice.clone();
                        let token = state.voice_token.read().unwrap().clone();
                        (config, token, !state.runtime.is_candidate())
                    };
                    match sidecar::spawn_sidecar(
                        &active_provider,
                        &active_model,
                        active_base_url.as_deref(),
                        api_key.as_deref(),
                        &vault_path,
                        &app_data_dir,
                        &project_id,
                        &resource_dir,
                        host_port,
                        &host_token,
                        &search_engine,
                        &google_cse_id,
                        &image_config.provider,
                        &image_config.model,
                        image_config.base_url.as_deref(),
                        image_api_key.as_deref(),
                        &image_config.size,
                        &image_config.quality,
                        vision_config.enabled,
                        &vision_config.provider,
                        &vision_config.model,
                        vision_config.base_url.as_deref(),
                        vision_api_key.as_deref(),
                        science_enabled,
                        solvers_enabled,
                        max_tool_rounds,
                        reflection_before_save,
                        &all_keys,
                        &custom_providers,
                        &custom_providers_payload,
                        &voice_config,
                        &voice_token,
                        voice_allowed,
                    )
                    .await
                    {
                        Ok(sc) => {
                            let state = handle.state::<AppState>();
                            state.runtime.install_sidecar(Box::new(sc)).await;
                        }
                        Err(e) => {
                            tracing::warn!("sidecar not started: {e}");
                        }
                    }
                });
            }

            // ── 伙伴循环的外部监督 ─────────────────────────────────────
            // 判定逻辑（四态投影、排除 heartbeat 的 last_progress_at）早已写好，
            // 但消费方只有 UI 的一个标签：界面写「已停滞」，然后没有任何动作。
            // 自己判自己也不成立——循环卡住时它连「我卡住了」都不会说。
            {
                let handle_watch = app.handle().clone();
                tauri::async_runtime::spawn(async move {
                    // 等 sidecar 起来并拿到端口/token；启动失败就不监督，交给既有告警。
                    tokio::time::sleep(std::time::Duration::from_secs(30)).await;
                    let mut last_wake_at: Option<f64> = None;
                    loop {
                        tokio::time::sleep(std::time::Duration::from_secs(60)).await;
                        let (port, token) = {
                            let state = handle_watch.state::<AppState>();
                            if state.runtime.sidecar_port().is_none() {
                                continue;
                            }
                            let token = state.host_token.lock().ok().and_then(|t| t.clone());
                            match (state.runtime.sidecar_port(), token) {
                                (Some(port), Some(token)) => (port, token),
                                _ => continue,
                            }
                        };
                        let verdict = companion_watchdog::probe(port, &token).await;
                        let now = std::time::SystemTime::now()
                            .duration_since(std::time::UNIX_EPOCH)
                            .map(|d| d.as_secs_f64())
                            .unwrap_or(0.0);
                        match &verdict {
                            companion_watchdog::Verdict::Healthy => {}
                            companion_watchdog::Verdict::Unreachable { error } => {
                                // sidecar 正在重启也会走到这里，不是故障结论。
                                tracing::debug!("companion watchdog probe unavailable: {error}");
                            }
                            companion_watchdog::Verdict::LoopDead { since_seconds } => {
                                tracing::warn!(
                                    "companion loop appears dead (since_tick_seconds={since_seconds:?})"
                                );
                                let _ = handle_watch.emit("tlb:companion-watchdog", &verdict);
                            }
                            companion_watchdog::Verdict::StalledGoal { goal_id, since_seconds } => {
                                tracing::warn!(
                                    "companion goal {goal_id} stalled for {since_seconds}s; waking once"
                                );
                                let _ = handle_watch.emit("tlb:companion-watchdog", &verdict);
                                if companion_watchdog::should_wake(&verdict, last_wake_at, now) {
                                    match companion_watchdog::wake(port, &token).await {
                                        Ok(()) => last_wake_at = Some(now),
                                        Err(error) => {
                                            tracing::warn!("companion watchdog wake failed: {error}")
                                        }
                                    }
                                }
                            }
                        }
                    }
                });
            }

            // ── SIGTERM handler：tauri dev 热重载用 SIGTERM 杀进程，此时 Rust Drop
            //    不会运行，kill_on_drop 无效，需要显式 kill sidecar 再退出。──────
            #[cfg(unix)]
            {
                let handle_sig = app.handle().clone();
                tauri::async_runtime::spawn(async move {
                    if let Ok(mut stream) =
                        tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
                    {
                        stream.recv().await;
                        let state = handle_sig.state::<AppState>();
                        state.runtime.kill_sidecar().await;
                        if let Err(error) = state.local_ai.stop().await {
                            tracing::warn!("failed to stop local AI on SIGTERM: {error}");
                        }
                        handle_sig.exit(0);
                    }
                });
            }

            Ok(())
        })
        .on_menu_event(|app, event| match event.id().as_ref() {
            "quit" => app.exit(0),
            "open-companion" => show_companion_control(app),
            "minimize-window" => {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.minimize();
                }
            }
            "toggle-maximize-window" => {
                if let Some(w) = app.get_webview_window("main") {
                    if w.is_maximized().unwrap_or(false) {
                        let _ = w.unmaximize();
                    } else {
                        let _ = w.maximize();
                    }
                }
            }
            "hide-window" => {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.hide();
                }
            }
            id => {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.emit("app-menu-action", id.to_string());
                }
            }
        })
        .invoke_handler(guard_browser_ipc(tauri::generate_handler![
            voice_results::voice_result_request,
            voice_results::export_voice_result,
            voice_results::voice_result_selection,
            voice_results::open_voice_result_window,
            browser_workspace::open_browser_workspace,
            cef_helper::open_cef_browser_workspace,
            cef_helper::browser_backend_status,
            browser_workspace::browser_attach,
            browser_workspace::browser_navigate,
            browser_workspace::browser_manual_action,
            commands::voice::get_voice_context,
            commands::voice::set_voice_config,
            commands::voice::claim_voice,
            commands::voice::apply_voice_config,
            show_quick_capture_window,
            hide_quick_capture_window,
            show_companion_control_window,
            hide_companion_control_window,
            set_companion_window_mode,
            get_companion_screen_metrics,
            set_companion_bubble_frame,
            commands::events::list_app_events,
            commands::events::app_events_latest_seq,
            commands::events::app_events_stats,
            commands::events::app_event_kinds,
            commands::events::archive_app_events,
            commands::app_logs::write_ui_logs,
            commands::app_logs::read_logs,
            crate::app_control::ack_app_action,
            crate::app_control::list_pending_app_actions,
            crate::app_control::register_app_ui_capabilities,
            crate::app_control::report_app_ui_state,
            commands::notes::save_asset,
            commands::notes::save_paste_image,
            commands::notes::read_image_data_url,
            commands::notes::preview_document,
            commands::notes::resolve_asset_path,
            commands::notes::resolve_asset_paths,
            commands::notes::open_vault_resource,
            commands::notes::list_vault_resources,
            commands::notes::delete_vault_resource,
            commands::git::git_status,
            commands::git::git_diff_file,
            commands::git::git_push,
            commands::git::git_push_to,
            commands::git::git_force_push,
            commands::git::git_set_remote,
            commands::git::git_list_remotes,
            commands::git::git_get_sync_config,
            commands::git::git_set_sync_config,
            commands::git::git_has_remote,
            commands::git::git_commit_all,
            commands::git::git_sync,
            commands::git::git_log,
            commands::git::git_set_cred,
            commands::git::git_get_cred_kind,
            commands::config::set_api_key,
            commands::config::delete_api_key,
            commands::config::get_config,
            commands::config::set_git_config,
            commands::config::set_active_llm,
            commands::config::get_active_llm,
            commands::config::has_api_key,
            commands::config::get_llm_profiles,
            commands::config::get_llm_catalog,
            commands::config::save_llm_profile,
            commands::config::get_llm_model_history,
            commands::config::get_custom_providers,
            commands::config::upsert_custom_provider,
            commands::config::delete_custom_provider,
            commands::config::forget_llm_model,
            commands::config::get_image_generation_config,
            commands::config::set_image_generation_config,
            commands::config::get_vision_config,
            commands::config::set_vision_config,
            commands::config::get_judgment_config,
            commands::config::set_judgment_config,
            commands::config::get_search_config,
            commands::config::set_search_config,
            commands::config::get_science_config,
            commands::config::set_science_config,
            commands::config::get_solvers_config,
            commands::config::set_solvers_config,
            commands::config::get_max_tool_rounds,
            commands::config::set_max_tool_rounds,
            commands::config::get_reflection_before_save,
            commands::config::set_reflection_before_save,
            commands::workspace_fs::list_workspace_dir,
            commands::workspace_fs::search_workspace_files,
            commands::workspace_fs::read_workspace_file,
            commands::workspace_fs::write_workspace_file,
            commands::workspace_fs::write_workspace_file_scoped,
            commands::workspace_fs::create_workspace_file,
            commands::workspace_fs::create_workspace_dir,
            commands::workspace_fs::paste_workspace_entries_from_clipboard,
            commands::workspace_fs::resolve_workspace_path,            commands::workspace_fs::workspace_file_meta,

            commands::workspace_fs::read_workspace_file_bytes,
            commands::workspace_fs::rename_workspace_entry,
            commands::workspace_fs::delete_workspace_entry,
            commands::workspace_fs::copy_workspace_entry,
            commands::workspace_fs::move_workspace_entry,
            commands::workspace_fs::reveal_workspace_entry,
            commands::workspace_fs::resolve_workspace_entry_path,
            commands::projects::set_active_project,
            commands::sidecar::get_sidecar_port,
            commands::sidecar::ping_sidecar,
            commands::sidecar::get_status_telemetry,
            commands::sidecar::test_llm_endpoint,
            commands::sidecar::restart_sidecar,
            commands::runtime::list_runtime_artifacts,
            commands::runtime::prepare_bundled_runtime,
            commands::runtime::start_bundled_sidecar,
            commands::runtime::refresh_runtime_manifest,
            commands::runtime::install_runtime_artifact,
            commands::runtime::install_user_model,
            commands::runtime::remove_user_model,
            commands::runtime::cancel_runtime_artifact_download,
            commands::runtime::get_local_hardware_profile,
            commands::runtime::get_runtime_instance_receipt,
            commands::generation::promote_ui_generation,
            commands::generation::rollback_ui_generation,
            commands::runtime::list_local_model_recommendations,
            commands::local_ai::get_local_ai_status,
            commands::local_ai::start_local_ai,
            commands::local_ai::stop_local_ai,
            commands::notes::search_workspace,
            commands::fonts::list_system_fonts,
            commands::conv_history::list_convs,
            commands::conv_history::load_conv,
            commands::conv_history::save_conv,
            commands::conv_history::create_companion_b_conversation,
            commands::conv_history::ensure_companion_b_home,
            commands::conv_history::get_companion_desire,
            commands::conv_history::control_companion_desire,
            commands::conv_history::mutate_companion_goal,
            commands::conv_history::companion_runtime_settings,
            commands::schedule::schedule_overview,
            commands::inbox::inbox_overview,
            commands::inbox::inbox_command,
            commands::schedule::schedule_command,
            commands::conv_history::submit_companion_user_message,
            commands::conv_history::list_companion_messages,
            commands::conv_history::list_companion_a_replies,
            commands::conv_history::list_companion_tasks,
            commands::conv_history::list_companion_runs,
            commands::conv_history::list_companion_run_events,
            commands::conv_history::control_companion_task,
            commands::conv_history::bind_conversation_project,
            commands::conv_history::unbind_conversation_project,
            commands::conv_history::update_conversation_project_focus,
            commands::conv_history::set_conv_note,
            commands::conv_history::set_conv_starred,
            commands::conv_history::set_conv_llm,
    commands::conv_history::set_conv_approval_mode,
    commands::conv_history::get_conv_approval_state,
    commands::conv_history::get_default_approval_mode,
    commands::conv_history::set_default_approval_mode,
            commands::conv_history::get_conversation_project_scope,
            commands::conv_history::update_conv_title,
            commands::conv_history::mark_conv_compressed,
            commands::conv_history::archive_conv,
            commands::conv_history::unarchive_conv,
            commands::conv_history::delete_conv,
            commands::database::list_databases,
            commands::database::create_database,
            commands::database::delete_database,
            commands::database::rename_database,
            commands::database::rename_table,
            commands::database::modify_table_schema,
            commands::database::create_table,
            commands::database::list_tables,
            commands::database::drop_table,
            commands::database::add_column,
            commands::database::remove_column,
            commands::database::insert_rows,
            commands::database::update_row,
            commands::database::update_rows,
            commands::database::delete_rows,
            commands::database::list_rows,
            commands::database::import_csv,
            commands::database::query_raw,
            commands::projects::list_projects,
            commands::projects::get_project,
            commands::projects::create_project,
            commands::projects::open_project_workspace,
            commands::projects::update_project,
            commands::projects::archive_project,
            commands::projects::delete_project,
            commands::projects::create_deliverable_node,
            commands::projects::update_deliverable_node,
            commands::projects::delete_deliverable_node,
            commands::projects::reorder_deliverable_nodes,
            commands::projects::create_project_requirement,
            commands::projects::update_project_requirement,
            commands::projects::delete_project_requirement,
            commands::projects::reorder_project_requirements,
            commands::projects::upsert_context_type,
            commands::projects::rename_context_type,
            commands::projects::delete_context_type,
            commands::projects::create_context_item,
            commands::projects::update_context_item,
            commands::projects::delete_context_item,
            commands::project_changes::list_project_change_proposals,
            commands::project_changes::approve_project_change_proposal,
            commands::project_changes::reject_project_change_proposal,
            commands::project_delegation::assign_project_task_to_agent,
            commands::project_delegation::accept_project_task_review,
            commands::project_delegation::revoke_project_task_delegation,
            commands::projects::add_note_material,
            commands::projects::import_project_material,
            commands::projects::update_material,
            commands::projects::delete_material,
            commands::projects::create_project_task,
            commands::projects::update_project_task,
            commands::projects::delete_project_task,
            commands::projects::create_milestone,
            commands::projects::update_milestone,
            commands::projects::delete_milestone,
            commands::projects::create_project_whiteboard,
            commands::projects::update_project_whiteboard,
            commands::projects::delete_project_whiteboard,
            commands::projects::list_dev_log,
            commands::projects::append_dev_log_entry,
            commands::projects::search_dev_log,
        ]))
        .build(tauri::generate_context!())
        .expect("error while running tlb application")
        .run(|app_handle, event| {
            match event {
                // 退出前显式 drop SidecarHandle：Unix 同步终止隔离进程组，
                // Windows 关闭 KILL_ON_JOB_CLOSE Job Object，覆盖 Python
                // server 及其工作进程，而不只杀直接子进程。
                tauri::RunEvent::ExitRequested { .. } => {
                    let state = app_handle.state::<AppState>();
                    state.runtime.shutdown_sidecar_now();
                    state.runtime.shutdown_local_ai_now();
                    app_handle.state::<cef_helper::CefHelperState>().shutdown();
                }
                // macOS：Dock 图标点击时若无可见窗口则恢复主窗口
                #[cfg(target_os = "macos")]
                tauri::RunEvent::Reopen {
                    has_visible_windows,
                    ..
                } => {
                    if !has_visible_windows {
                        if let Some(w) = app_handle.get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.set_focus();
                        }
                    }
                }
                _ => {}
            }
        });
}
