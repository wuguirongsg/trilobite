use super::*;
use std::sync::mpsc::{self, Receiver};

fn start() -> (Arc<Session>, Receiver<Event>) {
    let (tx, rx) = mpsc::channel();
    let sink: Sink = Arc::new(move |event| tx.send(event).map_err(err));
    #[cfg(unix)]
    let mut cmd = CommandBuilder::new("/bin/sh");
    #[cfg(windows)]
    let mut cmd = CommandBuilder::new("cmd.exe");
    #[cfg(unix)]
    cmd.arg("-i");
    let session = Session::spawn_command(&std::env::temp_dir(), cmd, sink).expect("spawn PTY");
    (session, rx)
}

fn screen(seq: u64) -> Screen {
    Screen {
        applied_seq: seq,
        cols: 80,
        rows: 24,
        cursor_x: 0,
        cursor_y: 0,
        alternate: false,
        lines: vec![],
        truncated: false,
    }
}

fn read_until(session: &Session, rx: &Receiver<Event>, marker: &str) -> String {
    let deadline = Instant::now() + Duration::from_secs(8);
    let mut text = String::new();
    while Instant::now() < deadline {
        if let Ok(Event::Output { seq, data, .. }) = rx.recv_timeout(Duration::from_millis(100)) {
            text.push_str(&String::from_utf8_lossy(&data));
            session.acknowledge(screen(seq)).expect("ack");
            if text.contains(marker) {
                return text;
            }
        }
    }
    panic!("missing marker {marker:?}: {text:?}");
}

#[test]
fn real_pty_roundtrip_resize_and_exit() {
    let (session, rx) = start();
    session.resize(96, 30).expect("resize");
    assert!(session.resize(0, 0).is_err());
    #[cfg(unix)]
    let probe = b"printf 'TERMINAL_%s\\n' ROUNDTRIP\r".as_slice();
    #[cfg(windows)]
    let probe = b"echo TERMINAL_ROUNDTRIP\r".as_slice();
    session.write(Control::Human, 0, "", probe).expect("input");
    let text = read_until(&session, &rx, "TERMINAL_ROUNDTRIP");
    assert!(text.contains("TERMINAL_ROUNDTRIP"));
    session
        .write(Control::Human, 0, "", b"exit 7\r")
        .expect("exit input");
    let deadline = Instant::now() + Duration::from_secs(8);
    loop {
        assert!(Instant::now() < deadline, "child must be reaped");
        match rx.recv_timeout(Duration::from_secs(2)).expect("exit event") {
            Event::Output { seq, .. } => session.acknowledge(screen(seq)).expect("ack"),
            Event::Exit { code, .. } => {
                assert_eq!(code, Some(7));
                break;
            }
            _ => {}
        }
    }
    assert!(session.info().expect("info").closed);
    session.close();
}

#[test]
fn takeover_fences_old_agent_inputs_and_replays_do_not_write_twice() {
    let (session, rx) = start();
    session
        .write(Control::Human, 0, "", b"echo READY_FOR_AGENT\r")
        .expect("ready");
    read_until(&session, &rx, "READY_FOR_AGENT");
    // Fully drain any prompt bytes before publishing a fresh renderer snapshot.
    std::thread::sleep(Duration::from_millis(80));
    while let Ok(Event::Output { seq, .. }) = rx.try_recv() {
        session.acknowledge(screen(seq)).expect("ack");
    }
    let grant = session.control(Control::Agent).expect("grant");
    let data = b"echo AGENT_ONCE\r";
    assert_eq!(
        session
            .write(Control::Agent, grant.epoch, "action-1", data)
            .expect("agent input"),
        data.len()
    );
    // Same action returns its existing receipt even if the screen has moved.
    assert_eq!(
        session
            .write(Control::Agent, grant.epoch, "action-1", data)
            .expect("replay receipt"),
        data.len()
    );
    assert!(session
        .write(
            Control::Agent,
            grant.epoch,
            "action-1",
            b"different command\r"
        )
        .is_err());
    session.control(Control::Human).expect("takeover");
    assert!(session
        .write(
            Control::Agent,
            grant.epoch,
            "action-2",
            b"echo MUST_NOT_RUN\r"
        )
        .is_err());
    assert!(session
        .write(
            Control::Agent,
            grant.epoch,
            "action-2",
            b"echo MUST_NOT_RUN\r"
        )
        .is_err());
    session.close();
}

#[test]
#[cfg(unix)]
fn output_stops_at_the_window_and_close_wakes_the_blocked_reader() {
    let (tx, rx) = mpsc::channel();
    let mut command = CommandBuilder::new("/bin/sh");
    command.args([
        "-c",
        "while :; do printf '0123456789012345678901234567890123456789'; done",
    ]);
    let session = Session::spawn_command(
        &std::env::temp_dir(),
        command,
        Arc::new(move |event| tx.send(event).map_err(err)),
    )
    .unwrap();
    let deadline = Instant::now() + Duration::from_secs(5);
    while session.flow.lock().unwrap().bytes < OUTPUT_WINDOW {
        assert!(Instant::now() < deadline, "producer should fill the window");
        std::thread::sleep(Duration::from_millis(10));
    }
    std::thread::sleep(Duration::from_millis(50));
    assert!(session.flow.lock().unwrap().bytes <= OUTPUT_WINDOW + 8192);
    session.close();
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        assert!(
            Instant::now() < deadline,
            "close must kill/reap a backpressured producer"
        );
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(Event::Exit { .. }) => break,
            Ok(_) => {}
            Err(_) => {}
        }
    }
}

#[test]
fn independent_sessions_and_bounded_output_acknowledgements() {
    let (one, _) = start();
    let (two, _) = start();
    assert_ne!(
        one.info().unwrap().session_id,
        two.info().unwrap().session_id
    );
    assert!(one.acknowledge(screen(u64::MAX)).is_err());
    assert!(one.observe().is_err());
    one.control(Control::Agent).unwrap();
    assert_eq!(two.info().unwrap().control, Control::Human);
    one.close();
    two.close();
}

#[test]
fn refuses_relative_cwd_and_oversized_input() {
    assert!(Session::spawn(Path::new("."), Arc::new(|_| Ok(()))).is_err());
    let (session, _) = start();
    assert!(session
        .write(Control::Human, 0, "", &vec![b'a'; MAX_INPUT + 1])
        .is_err());
    session.close();
}
