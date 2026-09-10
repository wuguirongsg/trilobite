//! 实例与子进程的版本化回执 schema。

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ChildKind {
    Sidecar,
    LocalAi,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChildRecord {
    pub kind: ChildKind,
    pub pid: Option<u32>,
    pub process_group_id: Option<i32>,
    pub port: Option<u16>,
    pub endpoint: Option<String>,
    pub started_at_millis: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstanceReceipt {
    pub instance_id: String,
    pub generation: String,
    pub data_root: String,
    pub host_pid: u32,
    pub started_at_millis: u64,
    pub sidecar: Option<ChildRecord>,
    pub local_ai: Option<ChildRecord>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn receipt_round_trips_json() {
        let receipt = InstanceReceipt {
            instance_id: "candidate-1".to_string(),
            generation: "source".to_string(),
            data_root: "/tmp/data".to_string(),
            host_pid: 42,
            started_at_millis: 123,
            sidecar: Some(ChildRecord {
                kind: ChildKind::Sidecar,
                pid: Some(7),
                process_group_id: Some(7),
                port: Some(5000),
                endpoint: Some("http://127.0.0.1:5000/health".to_string()),
                started_at_millis: 120,
            }),
            local_ai: None,
        };
        let json = serde_json::to_string(&receipt).expect("serialize");
        let decoded: InstanceReceipt = serde_json::from_str(&json).expect("deserialize");
        assert_eq!(decoded.instance_id, "candidate-1");
        assert_eq!(decoded.sidecar.as_ref().unwrap().kind, ChildKind::Sidecar);
        assert_eq!(decoded.sidecar.as_ref().unwrap().port, Some(5000));
    }
}
