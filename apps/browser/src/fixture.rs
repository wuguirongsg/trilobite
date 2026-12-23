//! Loopback-only synthetic cookie fixture. No directory serving, model or credentials.
use std::{
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    time::Duration,
};

const COOKIE: &str = "tlb_cef_c0=synthetic-v1";

fn response(request: &str) -> String {
    if !request.starts_with("GET /manual.html HTTP/1.") {
        return "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".into();
    }
    let seen = request.lines().any(|line| {
        line.split_once(':').is_some_and(|(name, value)| {
            name.eq_ignore_ascii_case("cookie") && value.split(';').any(|v| v.trim() == COOKIE)
        })
    });
    let status = if seen {
        "已读取上次的虚构测试 Cookie"
    } else {
        "未读取到测试 Cookie，本次将写入"
    };
    let html = include_str!("../../../src-tauri/fixtures/browser-manual.html").replace(
        "</html>",
        &format!("<p role=\"status\">CEF C0 持久化检查：{status}。无真实账号。</p></html>"),
    );
    format!(
        "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nSet-Cookie: {COOKIE}; Max-Age=86400; Path=/; SameSite=Strict; HttpOnly\r\nConnection: close\r\n\r\n{html}",
        html.len()
    )
}

fn serve(mut stream: TcpStream) -> std::io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(2)))?;
    stream.set_write_timeout(Some(Duration::from_secs(2)))?;
    let mut bytes = Vec::new();
    let mut chunk = [0u8; 1024];
    while bytes.len() < 8192 {
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            return Ok(());
        }
        bytes.extend_from_slice(&chunk[..n]);
        if bytes.windows(4).any(|w| w == b"\r\n\r\n") {
            if let Ok(request) = std::str::from_utf8(&bytes) {
                stream.write_all(response(request).as_bytes())?;
            }
            return Ok(());
        }
    }
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let listener = TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))?;
    println!(
        "Synthetic fixture: http://127.0.0.1:{}/manual.html",
        listener.local_addr()?.port()
    );
    println!("Only a fixed synthetic Cookie is stored; stop this server with Ctrl-C.");
    for stream in listener.incoming() {
        let _ = serve(stream?);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_get_route_only() {
        for r in [
            "POST /manual.html HTTP/1.1\r\n\r\n",
            "GET /../ HTTP/1.1\r\n\r\n",
            "GET /manual.html?q=x HTTP/1.1\r\n\r\n",
        ] {
            assert!(response(r).starts_with("HTTP/1.1 404"));
        }
    }
    #[test]
    fn observes_only_our_exact_synthetic_cookie() {
        assert!(response("GET /manual.html HTTP/1.1\r\n\r\n").contains("未读取到测试 Cookie"));
        assert!(
            response(
                "GET /manual.html HTTP/1.1\r\nCookie: other=x; tlb_cef_c0=synthetic-v1\r\n\r\n"
            )
            .contains("已读取上次")
        );
        assert!(
            response("GET /manual.html HTTP/1.1\r\nCookie: tlb_cef_c0=wrong\r\n\r\n")
                .contains("未读取到测试 Cookie")
        );
    }
}
