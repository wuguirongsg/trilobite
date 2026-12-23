//! Session-owned local PTYs. No UI, model, credential or working-directory globals.
use portable_pty::{native_pty_system, ChildKiller, CommandBuilder, MasterPty, PtySize};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};
use std::hash::{Hash, Hasher};
use std::io::{Read, Write};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

pub const MAX_SESSIONS: usize = 24;
const OUTPUT_WINDOW: usize = 128 * 1024;
const MAX_INPUT: usize = 16 * 1024;
type Result<T> = std::result::Result<T, String>;
pub type Sink = Arc<dyn Fn(Event) -> Result<()> + Send + Sync>;

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Event {
    Output {
        session_id: String,
        seq: u64,
        data: Vec<u8>,
    },
    Exit {
        session_id: String,
        code: Option<u32>,
    },
    Error {
        session_id: String,
        message: String,
    },
}

#[derive(Clone, Debug, Serialize)]
pub struct SessionInfo {
    pub session_id: String,
    pub title: String,
    pub cwd: String,
    pub control: Control,
    pub epoch: u64,
    pub closed: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Control {
    Human,
    Agent,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Screen {
    pub applied_seq: u64,
    pub cols: u16,
    pub rows: u16,
    pub cursor_x: u16,
    pub cursor_y: u16,
    pub alternate: bool,
    pub lines: Vec<String>,
    #[serde(default)]
    pub truncated: bool,
}

struct Flow {
    seq: u64,
    ack: u64,
    pending: BTreeMap<u64, usize>,
    bytes: usize,
    screen: Option<(Screen, Instant)>,
}
struct Input {
    control: Control,
    epoch: u64,
    // Retain only action identity and receipt, never terminal input/secrets.
    actions: HashMap<String, (u64, Result<usize>)>,
}

pub struct Session {
    id: String,
    title: String,
    cwd: String,
    master: Mutex<Box<dyn MasterPty + Send>>,
    writer: Mutex<Box<dyn Write + Send>>,
    killer: Mutex<Box<dyn ChildKiller + Send + Sync>>,
    input: Mutex<Input>,
    flow: Mutex<Flow>,
    ready: Condvar,
    closed: AtomicBool,
    exited: AtomicBool,
    process_id: Option<u32>,
}

impl Session {
    pub fn spawn(cwd: &Path, sink: Sink) -> Result<Arc<Self>> {
        Self::spawn_command(cwd, CommandBuilder::new_default_prog(), sink)
    }

    pub fn spawn_command(cwd: &Path, mut command: CommandBuilder, sink: Sink) -> Result<Arc<Self>> {
        if !cwd.is_absolute() || !cwd.is_dir() {
            return Err("终端启动目录必须是存在的绝对路径".into());
        }
        let pair = native_pty_system().openpty(size(80, 24)?).map_err(err)?;
        command.cwd(cwd);
        command.env("TERM", "xterm-256color");
        command.env("COLORTERM", "truecolor");
        let mut reader = pair.master.try_clone_reader().map_err(err)?;
        let writer = pair.master.take_writer().map_err(err)?;
        let mut child = pair.slave.spawn_command(command).map_err(err)?;
        drop(pair.slave);
        let session = Arc::new(Self {
            id: uuid::Uuid::new_v4().to_string(),
            title: "本地终端".into(),
            cwd: cwd.display().to_string(),
            master: Mutex::new(pair.master),
            writer: Mutex::new(writer),
            killer: Mutex::new(child.clone_killer()),
            input: Mutex::new(Input {
                control: Control::Human,
                epoch: 1,
                actions: HashMap::new(),
            }),
            flow: Mutex::new(Flow {
                seq: 0,
                ack: 0,
                pending: BTreeMap::new(),
                bytes: 0,
                screen: None,
            }),
            ready: Condvar::new(),
            closed: AtomicBool::new(false),
            exited: AtomicBool::new(false),
            process_id: child.process_id(),
        });
        let reading = session.clone();
        let output = sink.clone();
        std::thread::spawn(move || {
            let mut bytes = [0u8; 8192];
            loop {
                let count = match reader.read(&mut bytes) {
                    Ok(0) => break,
                    Ok(n) => n,
                    Err(error) => {
                        // Unix PTY EIO is a normal EOF after the slave exits.
                        if !reading.closed.load(Ordering::Acquire)
                            && error.raw_os_error() != Some(5)
                        {
                            let _ = output(Event::Error {
                                session_id: reading.id.clone(),
                                message: error.to_string(),
                            });
                        }
                        break;
                    }
                };
                // Continue draining a closed PTY until EOF. On macOS a child
                // blocked in a full tty write may not finish termination until
                // its output is drained; stopping this reader leaks the child.
                if reading.closed.load(Ordering::Acquire) {
                    continue;
                }
                let mut flow = match reading.flow.lock() {
                    Ok(f) => f,
                    Err(_) => break,
                };
                while flow.bytes >= OUTPUT_WINDOW && !reading.closed.load(Ordering::Acquire) {
                    flow = match reading.ready.wait(flow) {
                        Ok(f) => f,
                        Err(_) => return,
                    };
                }
                if reading.closed.load(Ordering::Acquire) {
                    drop(flow);
                    continue;
                }
                flow.seq += 1;
                let seq = flow.seq;
                flow.pending.insert(seq, count);
                flow.bytes += count;
                drop(flow);
                if output(Event::Output {
                    session_id: reading.id.clone(),
                    seq,
                    data: bytes[..count].to_vec(),
                })
                .is_err()
                {
                    reading.close();
                }
            }
        });
        let waiting = session.clone();
        std::thread::spawn(move || {
            let code = child.wait().ok().map(|status| status.exit_code());
            waiting.exited.store(true, Ordering::Release);
            // Drain the reader independently: a fast child may exit before the
            // renderer has consumed its final output. Exit never discards it.
            let _ = sink(Event::Exit {
                session_id: waiting.id.clone(),
                code,
            });
        });
        Ok(session)
    }

    pub fn info(&self) -> Result<SessionInfo> {
        let input = self.input.lock().map_err(err)?;
        Ok(SessionInfo {
            session_id: self.id.clone(),
            title: self.title.clone(),
            cwd: self.cwd.clone(),
            control: input.control,
            epoch: input.epoch,
            closed: self.closed.load(Ordering::Acquire) || self.exited.load(Ordering::Acquire),
        })
    }

    pub fn control(&self, control: Control) -> Result<SessionInfo> {
        {
            let mut input = self.input.lock().map_err(err)?;
            input.epoch += 1;
            input.control = control;
        }
        self.info()
    }

    pub fn acknowledge(&self, screen: Screen) -> Result<()> {
        size(screen.cols, screen.rows)?;
        if screen.cursor_x >= screen.cols || screen.cursor_y >= screen.rows {
            return Err("终端光标超出屏幕范围".into());
        }
        if screen.lines.len() > 300
            || screen.lines.iter().map(String::len).sum::<usize>() > 128 * 1024
        {
            return Err("终端观察超过容量上限".into());
        }
        let mut flow = self.flow.lock().map_err(err)?;
        if screen.applied_seq < flow.ack || screen.applied_seq > flow.seq {
            return Err("终端输出确认序号无效".into());
        }
        let acknowledged: Vec<u64> = flow
            .pending
            .range(..=screen.applied_seq)
            .map(|(seq, _)| *seq)
            .collect();
        for seq in acknowledged {
            if let Some(bytes) = flow.pending.remove(&seq) {
                flow.bytes -= bytes;
            }
        }
        flow.ack = screen.applied_seq;
        flow.screen = Some((screen, Instant::now()));
        self.ready.notify_all();
        Ok(())
    }

    pub fn observe(&self) -> Result<(SessionInfo, Screen)> {
        let input = self.input.lock().map_err(err)?;
        if input.control != Control::Agent {
            return Err("用户正在操作，已暂停Agent观察和输入".into());
        }
        let info = SessionInfo {
            session_id: self.id.clone(),
            title: self.title.clone(),
            cwd: self.cwd.clone(),
            control: input.control,
            epoch: input.epoch,
            closed: self.closed.load(Ordering::Acquire) || self.exited.load(Ordering::Acquire),
        };
        let flow = self.flow.lock().map_err(err)?;
        let (screen, at) = flow
            .screen
            .as_ref()
            .ok_or("终端尚无已解析的屏幕，等待窗口就绪")?;
        if screen.applied_seq != flow.seq || at.elapsed() > Duration::from_secs(4) {
            return Err("终端观察滞后或窗口失联，请等待新观察，不要盲目输入".into());
        }
        if screen.truncated {
            return Err("终端屏幕超出观察容量，请减小窗口列数后重新观察".into());
        }
        Ok((info, screen.clone()))
    }

    /// Input is committed in small fenced segments. A takeover cannot retract
    /// a segment already admitted to the OS; all subsequent segments recheck.
    pub fn write(
        &self,
        control: Control,
        epoch: u64,
        action_id: &str,
        data: &[u8],
    ) -> Result<usize> {
        if data.is_empty() || data.len() > MAX_INPUT {
            return Err("终端输入长度必须为1至16384字节".into());
        }
        if control == Control::Agent && (action_id.is_empty() || action_id.len() > 128) {
            return Err("Agent输入需要稳定action_id".into());
        }
        let mut hash = std::collections::hash_map::DefaultHasher::new();
        (epoch, data).hash(&mut hash);
        let fingerprint = hash.finish();
        // A manual keystroke revokes the lease before waiting on output/input
        // I/O. Already-admitted writes retain the partial-write semantics below.
        if control == Control::Human {
            let mut input = self.input.lock().map_err(err)?;
            if input.control != Control::Human {
                input.epoch += 1;
                input.control = Control::Human;
            }
        }
        let mut writer = self.writer.lock().map_err(err)?;
        {
            let mut input = self.input.lock().map_err(err)?;
            if control == Control::Human && input.control != Control::Human {
                input.epoch += 1;
                input.control = Control::Human;
            }
            if control == Control::Agent {
                if let Some((previous, receipt)) = input.actions.get(action_id) {
                    if *previous != fingerprint {
                        return Err("action_id已用于不同输入，不得复用".into());
                    }
                    return receipt.clone();
                }
                if input.actions.len() >= 4096 {
                    return Err("本会话动作记录已满，请创建新会话".into());
                }
                // Reserve before the first OS write; errors remain consumed.
                input.actions.insert(
                    action_id.into(),
                    (
                        fingerprint,
                        Err("该动作结果未知，先观察核对，不得重发".into()),
                    ),
                );
            }
        }
        let result = (|| {
            if control == Control::Agent {
                self.observe()?;
            }
            let mut sent = 0;
            for chunk in data.chunks(256) {
                let input = self.input.lock().map_err(err)?;
                if self.closed.load(Ordering::Acquire) || self.exited.load(Ordering::Acquire) {
                    return Err(format!("会话已关闭，已写入{sent}字节；不要自动重发"));
                }
                if control == Control::Agent
                    && (input.control != Control::Agent || input.epoch != epoch)
                {
                    return Err(format!(
                        "用户已接管或操作权已变化，已写入{sent}字节；不要自动重发"
                    ));
                }
                match writer.write(chunk) {
                    Ok(n) => {
                        sent += n;
                        if n != chunk.len() {
                            return Err(format!(
                                "输入仅部分写入{sent}字节，结果未知；不要自动重发"
                            ));
                        }
                    }
                    Err(error) => {
                        return Err(format!(
                            "输入失败（已确认写入{sent}字节）：{error}；不要自动重发"
                        ))
                    }
                }
            }
            writer.flush().map_err(err)?;
            Ok(sent)
        })();
        if control == Control::Agent {
            self.input
                .lock()
                .map_err(err)?
                .actions
                .insert(action_id.into(), (fingerprint, result.clone()));
        }
        result
    }

    pub fn resize(&self, cols: u16, rows: u16) -> Result<()> {
        self.master
            .lock()
            .map_err(err)?
            .resize(size(cols, rows)?)
            .map_err(err)?;
        self.flow.lock().map_err(err)?.screen = None;
        Ok(())
    }

    pub fn close(&self) {
        if !self.closed.swap(true, Ordering::AcqRel) {
            // Synchronize the condition check and notification, including a
            // reader that is about to sleep at the high-water mark.
            let _flow = self.flow.lock();
            self.ready.notify_all();
            #[cfg(unix)]
            {
                // PTY programs may be in a foreground group distinct from the
                // shell. Signal both groups before reaping the shell itself.
                let foreground = self
                    .master
                    .lock()
                    .ok()
                    .and_then(|m| m.process_group_leader());
                let groups = [
                    foreground.map(|p| p as i32),
                    self.process_id.map(|p| p as i32),
                ];
                for pid in groups.into_iter().flatten() {
                    if pid > 0 {
                        unsafe {
                            libc::kill(-pid, libc::SIGHUP);
                        }
                    }
                }
                // clone_killer on Unix sends only SIGHUP. Some noninteractive
                // programs ignore it, so a closed session needs a bounded
                // termination fallback rather than leaking its blocked child.
                std::thread::sleep(Duration::from_millis(100));
                if !self.exited.load(Ordering::Acquire) {
                    for pid in groups.into_iter().flatten() {
                        if pid > 0 {
                            unsafe {
                                libc::kill(-pid, libc::SIGKILL);
                            }
                        }
                    }
                    if let Some(pid) = self.process_id {
                        unsafe {
                            libc::kill(pid as i32, libc::SIGKILL);
                        }
                    }
                }
            }
            if let Ok(mut killer) = self.killer.lock() {
                let _ = killer.kill();
            }
        }
    }
}

fn size(cols: u16, rows: u16) -> Result<PtySize> {
    if !(2..=500).contains(&cols) || !(1..=200).contains(&rows) {
        return Err("终端尺寸超出范围".into());
    }
    Ok(PtySize {
        rows,
        cols,
        pixel_width: 0,
        pixel_height: 0,
    })
}
fn err(error: impl std::fmt::Display) -> String {
    error.to_string()
}

#[cfg(test)]
mod tests;
