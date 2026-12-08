//! Live host/sidecar status for the title and status bars.
//!
//! Latency is a `/health` round trip. CPU and RSS come from the OS process
//! tables. Encoding is sniffed from the currently open file, defaulting to UTF-8.

use std::collections::HashMap;
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[derive(Clone, Copy)]
struct CpuSample {
    cpu_secs: f64,
    at: Instant,
}

static CPU_SAMPLES: Mutex<Option<HashMap<u32, CpuSample>>> = Mutex::new(None);

pub fn detect_encoding(bytes: &[u8]) -> &'static str {
    if let Some((encoding, _)) = encoding_rs::Encoding::for_bom(bytes) {
        return encoding.name();
    }
    if std::str::from_utf8(bytes).is_ok() {
        return "UTF-8";
    }
    "BINARY"
}

pub fn detect_file_encoding(path: &str) -> Option<&'static str> {
    let bytes = std::fs::read(Path::new(path)).ok()?;
    let head = if bytes.len() > 8192 { &bytes[..8192] } else { &bytes };
    Some(detect_encoding(head))
}

pub async fn measure_health_latency(port: u16) -> Option<u32> {
    let url = format!("http://127.0.0.1:{port}/health");
    let started = Instant::now();
    let ok = reqwest::Client::new()
        .get(&url)
        .timeout(Duration::from_secs(2))
        .send()
        .await
        .map(|response| response.status().is_success())
        .unwrap_or(false);
    if !ok {
        return None;
    }
    Some(started.elapsed().as_millis().min(u128::from(u32::MAX)) as u32)
}

pub fn rss_bytes(pid: u32) -> Option<u64> {
    process_usage(pid).map(|usage| usage.rss_bytes)
}

pub fn cpu_percent(pid: u32) -> Option<f32> {
    let usage = process_usage(pid)?;
    let now = Instant::now();
    let mut guard = CPU_SAMPLES.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let samples = guard.get_or_insert_with(HashMap::new);
    let previous = samples.insert(
        pid,
        CpuSample {
            cpu_secs: usage.cpu_secs,
            at: now,
        },
    )?;
    let wall = now.duration_since(previous.at).as_secs_f64();
    if wall < 0.05 {
        return None;
    }
    let delta = (usage.cpu_secs - previous.cpu_secs).max(0.0);
    Some(((delta / wall) * 100.0) as f32)
}

struct ProcessUsage {
    rss_bytes: u64,
    cpu_secs: f64,
}

#[cfg(target_os = "macos")]
fn process_usage(pid: u32) -> Option<ProcessUsage> {
    const PROC_PIDTASKINFO: i32 = 4;

    #[repr(C)]
    struct ProcTaskInfo {
        pti_virtual_size: u64,
        pti_resident_size: u64,
        pti_total_user: u64,
        pti_total_system: u64,
        pti_threads_user: u64,
        pti_threads_system: u64,
        pti_policy: i32,
        pti_faults: i32,
        pti_pageins: i32,
        pti_cow_faults: i32,
        pti_messages_sent: i32,
        pti_messages_received: i32,
        pti_syscalls_mach: i32,
        pti_syscalls_unix: i32,
        pti_csw: i32,
        pti_threadnum: i32,
        pti_numrunning: i32,
        pti_priority: i32,
    }

    extern "C" {
        fn proc_pidinfo(
            pid: i32,
            flavor: i32,
            arg: u64,
            buffer: *mut libc::c_void,
            buffersize: i32,
        ) -> i32;
    }

    let mut info = ProcTaskInfo {
        pti_virtual_size: 0,
        pti_resident_size: 0,
        pti_total_user: 0,
        pti_total_system: 0,
        pti_threads_user: 0,
        pti_threads_system: 0,
        pti_policy: 0,
        pti_faults: 0,
        pti_pageins: 0,
        pti_cow_faults: 0,
        pti_messages_sent: 0,
        pti_messages_received: 0,
        pti_syscalls_mach: 0,
        pti_syscalls_unix: 0,
        pti_csw: 0,
        pti_threadnum: 0,
        pti_numrunning: 0,
        pti_priority: 0,
    };
    let size = std::mem::size_of::<ProcTaskInfo>() as i32;
    let written = unsafe {
        proc_pidinfo(
            pid as i32,
            PROC_PIDTASKINFO,
            0,
            &mut info as *mut ProcTaskInfo as *mut libc::c_void,
            size,
        )
    };
    if written <= 0 {
        return None;
    }
    Some(ProcessUsage {
        rss_bytes: info.pti_resident_size,
        cpu_secs: (info.pti_total_user + info.pti_total_system) as f64 / 1_000_000_000.0,
    })
}

#[cfg(target_os = "linux")]
fn process_usage(pid: u32) -> Option<ProcessUsage> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let after_comm = stat.rsplit_once(')')?.1;
    let fields: Vec<&str> = after_comm.split_whitespace().collect();
    // fields[11]=utime, fields[12]=stime after the comm field is stripped
    let utime: f64 = fields.get(11)?.parse().ok()?;
    let stime: f64 = fields.get(12)?.parse().ok()?;
    let ticks = unsafe { libc::sysconf(libc::_SC_CLK_TCK) };
    if ticks <= 0 {
        return None;
    }
    let status = std::fs::read_to_string(format!("/proc/{pid}/status")).ok()?;
    let rss_kb = status.lines().find_map(|line| {
        let rest = line.strip_prefix("VmRSS:")?;
        rest.split_whitespace().next()?.parse::<u64>().ok()
    })?;
    Some(ProcessUsage {
        rss_bytes: rss_kb.saturating_mul(1024),
        cpu_secs: (utime + stime) / ticks as f64,
    })
}

#[cfg(target_os = "windows")]
fn process_usage(pid: u32) -> Option<ProcessUsage> {
    use windows_sys::Win32::Foundation::{CloseHandle, FILETIME};
    use windows_sys::Win32::System::ProcessStatus::{
        K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
    };
    use windows_sys::Win32::System::Threading::{
        GetProcessTimes, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
    };

    /// FILETIME 是 100 纳秒计数，累计到秒。
    fn filetime_to_secs(value: FILETIME) -> f64 {
        let ticks = (u64::from(value.dwHighDateTime) << 32) | u64::from(value.dwLowDateTime);
        ticks as f64 / 10_000_000.0
    }

    // SAFETY: 只读查询；句柄在返回前关闭；计数器结构体的 cb 按实际大小初始化。
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return None;
        }
        let mut created: FILETIME = std::mem::zeroed();
        let mut exited: FILETIME = std::mem::zeroed();
        let mut kernel: FILETIME = std::mem::zeroed();
        let mut user: FILETIME = std::mem::zeroed();
        let times_ok = GetProcessTimes(handle, &mut created, &mut exited, &mut kernel, &mut user);
        let mut counters: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
        counters.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        let memory_ok = K32GetProcessMemoryInfo(handle, &mut counters, counters.cb);
        CloseHandle(handle);
        // 任一查询失败都返回 None：状态栏显示「未知」比显示假数值诚实。
        if times_ok == 0 || memory_ok == 0 {
            return None;
        }
        Some(ProcessUsage {
            rss_bytes: counters.WorkingSetSize as u64,
            cpu_secs: filetime_to_secs(kernel) + filetime_to_secs(user),
        })
    }
}

#[cfg(not(any(target_os = "macos", target_os = "linux", target_os = "windows")))]
fn process_usage(_pid: u32) -> Option<ProcessUsage> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::thread;

    #[test]
    fn detect_encoding_reads_utf8_and_bom() {
        assert_eq!(detect_encoding(b"hello \xE4\xB8\xAD"), "UTF-8");
        assert_eq!(detect_encoding(b"\xEF\xBB\xBFhello"), "UTF-8");
        assert_eq!(detect_encoding(b"\xFF\xFEa\x00"), "UTF-16LE");
        assert_eq!(detect_encoding(&[0xff, 0xfe, 0x00, 0x80, 0x00]), "UTF-16LE");
        assert_eq!(detect_encoding(&[0x80, 0x81, 0x82]), "BINARY");
    }

    #[test]
    fn detect_file_encoding_reads_on_disk_bytes() {
        let dir = std::env::temp_dir().join(format!("tlb-encoding-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("note.md");
        std::fs::write(&path, "# 你好\n").unwrap();
        assert_eq!(detect_file_encoding(path.to_str().unwrap()), Some("UTF-8"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn rss_bytes_reads_current_process() {
        let rss = rss_bytes(std::process::id()).expect("current process rss");
        assert!(rss > 0, "rss was {rss}");
    }

    #[test]
    fn cpu_percent_needs_two_samples() {
        let pid = std::process::id();
        {
            let mut guard = CPU_SAMPLES.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
            *guard = Some(HashMap::new());
        }
        assert_eq!(cpu_percent(pid), None);
        let _ = (0..200_000u64).fold(0u64, |acc, n| acc.wrapping_add(n));
        thread::sleep(Duration::from_millis(80));
        let pct = cpu_percent(pid);
        assert!(pct.is_some(), "second sample should yield a percentage");
    }

    #[tokio::test]
    async fn measure_health_latency_times_a_local_server() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut buf = [0u8; 1024];
            let _ = stream.read(&mut buf);
            let body = b"{\"status\":\"ok\"}";
            let response = format!(
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                body.len()
            );
            let _ = stream.write_all(response.as_bytes());
            let _ = stream.write_all(body);
        });
        let latency = measure_health_latency(port).await;
        assert!(latency.is_some(), "health ping should succeed");
    }
}


/// Windows 进程用量必须拿到真实数值，不能因为查询失败悄悄返回 0。
#[cfg(all(test, target_os = "windows"))]
mod windows_usage_tests {
    use super::*;

    #[test]
    fn reports_real_cpu_and_rss_for_current_process() {
        let pid = std::process::id();
        let usage = process_usage(pid).expect("GetProcessTimes/K32GetProcessMemoryInfo 应可用");
        assert!(usage.rss_bytes > 0, "rss 为 0，查询实际失败");
        // 只校验可读性：本进程已运行过一段时间，累计 CPU 时间应为非负有限值。
        assert!(usage.cpu_secs >= 0.0 && usage.cpu_secs.is_finite());
    }

    #[test]
    fn unknown_pid_is_none_rather_than_zero() {
        // 0 不是合法进程 ID；探测失败必须返回 None，界面才能显示「未知」。
        assert!(process_usage(0).is_none());
    }
}
