use std::path::{Path, PathBuf};
use std::time::Duration;

/// 受管子进程回报监听端口的文件路径，位于实例数据根内，不进入全局配置。
pub fn managed_port_file(data_root: &Path, role: &str) -> PathBuf {
    data_root.join("run").join(format!("{role}.port"))
}

/// 清理上次运行遗留的端口文件并确保目录存在；返回本次实例应写入的路径。
pub fn reset_managed_port_file(data_root: &Path, role: &str) -> Result<PathBuf, String> {
    let path = managed_port_file(data_root, role);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("创建端口回报目录失败: {error}"))?;
    }
    let _ = std::fs::remove_file(&path);
    Ok(path)
}

/// 轮询等待子进程通过端口文件回报实际监听端口。
pub async fn await_port_file(path: &Path, timeout: Duration) -> Result<u16, String> {
    let deadline = tokio::time::Instant::now() + timeout;
    loop {
        if let Ok(contents) = std::fs::read_to_string(path) {
            if let Ok(port) = contents.trim().parse::<u16>() {
                if port > 0 {
                    return Ok(port);
                }
            }
        }
        if tokio::time::Instant::now() >= deadline {
            return Err(format!(
                "子进程未在 {}s 内通过 {} 上报监听端口",
                timeout.as_secs(),
                path.display()
            ));
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn awaits_reported_port_from_file() {
        let dir = std::env::temp_dir().join(format!("trilobite-port-test-{}", std::process::id()));
        let path = reset_managed_port_file(&dir, "sidecar").expect("reset port file");
        assert!(!path.exists(), "stale port file must be removed");

        std::fs::write(&path, "54321").expect("write port");
        let port = await_port_file(&path, Duration::from_secs(1))
            .await
            .expect("reported port");
        assert_eq!(port, 54321);

        std::fs::remove_dir_all(&dir).ok();
    }
}
