//! 伙伴循环的外部监督者。
//!
//! 判据来自 sidecar 的 `/internal/companion/health`：循环心跳 + 每个目标的
//! 卡住投影。为什么要 Host 来做这件事——判定逻辑（`project()` 的四态、排除
//! heartbeat 的 `last_progress_at`）早就写完了，但消费方只有 UI 的一个显示
//! 标签：界面会写「已停滞 15 分钟」，然后什么都不会发生。自己判自己也不成立，
//! 循环卡住时它连「我卡住了」都不会说。
//!
//! 本模块只做两件事，都不写业务状态：
//! 1. 循环还在跑、但某个目标长期不动 → 唤醒一次 tick（`wake`），让它重新调度；
//! 2. 循环本身停摆（心跳过期 / loop_running=false）→ 记录警告并上报事件，
//!    由上层决定是否重启 sidecar。**不在这里杀进程**：那是监督器边界。
//!
//! 恢复动作刻意保持贫穷：唤醒是幂等的，最坏情况只是多算一轮；而重启、改目标
//! 状态都不是这里该做的决定。

use std::time::Duration;

use serde::Serialize;

/// 心跳多久没更新就认为循环停摆。tick 的全局退避上限是 600s，留一倍余量，
/// 避免把「正在长退避」误判成「已经死了」。
const HEARTBEAT_STALE_SECONDS: f64 = 1200.0;
/// 两次针对同一目标的唤醒之间至少隔这么久，防止监督本身变成空转来源。
const WAKE_COOLDOWN_SECONDS: f64 = 900.0;
const PROBE_INTERVAL: Duration = Duration::from_secs(60);
const PROBE_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Verdict {
    /// 循环在跑，没有目标被判定为卡住。
    Healthy,
    /// 循环在跑，但有目标卡住 → 值得唤醒一次。
    StalledGoal { goal_id: String, since_seconds: f64 },
    /// 心跳过期或循环没在跑 → 唤醒无用，需要上层处理。
    LoopDead { since_seconds: Option<f64> },
    /// 探测本身失败（sidecar 未就绪 / 请求错误）。不是故障结论。
    Unreachable { error: String },
}

/// 从 `/internal/companion/health` 的原始 JSON 里得出结论。
///
/// 纯函数：不联网、不读时钟。时间由调用方传入，方便用固定值写测试。
pub fn judge(body: &serde_json::Value, now: f64) -> Verdict {
    let liveness = body.get("liveness");
    let loop_running = liveness
        .and_then(|v| v.get("loop_running"))
        .and_then(|v| v.as_bool())
        .unwrap_or(false);
    let since_tick = liveness
        .and_then(|v| v.get("since_tick_seconds"))
        .and_then(|v| v.as_f64());
    // tick_count 为 0 表示循环刚启动、还没跑过一轮；此时 since_tick 缺席是正常的，
    // 不能立刻判死。
    let tick_count = liveness
        .and_then(|v| v.get("tick_count"))
        .and_then(|v| v.as_u64())
        .unwrap_or(0);

    if !loop_running {
        return Verdict::LoopDead { since_seconds: since_tick };
    }
    if tick_count > 0 && since_tick.is_some_and(|s| s > HEARTBEAT_STALE_SECONDS) {
        return Verdict::LoopDead { since_seconds: since_tick };
    }

    let stalled = body
        .get("goals")
        .and_then(|v| v.as_array())
        .map(|goals| {
            goals
                .iter()
                .filter(|goal| {
                    goal.get("state").and_then(|v| v.as_str()) == Some("stalled")
                })
                .filter_map(|goal| {
                    let goal_id = goal.get("goal_id")?.as_str()?.to_string();
                    let since = goal
                        .get("since_progress_seconds")
                        .and_then(|v| v.as_f64())
                        .unwrap_or(0.0);
                    Some((goal_id, since))
                })
                .max_by(|a, b| a.1.total_cmp(&b.1))
        })
        .flatten();

    match stalled {
        Some((goal_id, since_seconds)) => Verdict::StalledGoal { goal_id, since_seconds },
        None => Verdict::Healthy,
    }
}

/// 该不该为这次判定真的发一次唤醒。
pub fn should_wake(verdict: &Verdict, last_wake_at: Option<f64>, now: f64) -> bool {
    match verdict {
        Verdict::StalledGoal { .. } => last_wake_at
            .map(|at| now - at >= WAKE_COOLDOWN_SECONDS)
            .unwrap_or(true),
        // 循环死了，唤醒也没用：那不解决「定时器没在跑」。
        Verdict::LoopDead { .. } | Verdict::Healthy | Verdict::Unreachable { .. } => false,
    }
}

/// 探测一次并给出判定。网络失败降级为 `Unreachable`，不抛错：监督者不该因为
/// sidecar 正在重启就把自己搞挂。
pub async fn probe(port: u16, token: &str) -> Verdict {
    let client = match reqwest::Client::builder().timeout(PROBE_TIMEOUT).build() {
        Ok(client) => client,
        Err(error) => {
            return Verdict::Unreachable { error: format!("client build failed: {error}") }
        }
    };
    let url = format!("http://127.0.0.1:{port}/internal/companion/health");
    let response = match client
        .get(&url)
        .header("x-tlb-host-token", token)
        .send()
        .await
    {
        Ok(response) => response,
        Err(error) => {
            return Verdict::Unreachable { error: error.without_url().to_string() }
        }
    };
    if !response.status().is_success() {
        return Verdict::Unreachable {
            error: format!("companion health rejected ({})", response.status()),
        };
    }
    match response.json::<serde_json::Value>().await {
        Ok(body) => judge(&body, now_seconds()),
        Err(error) => Verdict::Unreachable { error: format!("invalid health payload: {error}") },
    }
}

/// 请求 sidecar 立刻跑一次 tick。
///
/// 用专门的 `/internal/companion/wake`，不复用 `desire/control`：后者要求
/// action 字段且语义是「启停欲望」，拿它当唤醒会顺带改状态，监督者不该有
/// 这种权力。
pub async fn wake(port: u16, token: &str) -> Result<(), String> {
    let client = reqwest::Client::builder()
        .timeout(PROBE_TIMEOUT)
        .build()
        .map_err(|error| format!("client build failed: {error}"))?;
    let url = format!("http://127.0.0.1:{port}/internal/companion/wake");
    let response = client
        .post(&url)
        .header("x-tlb-host-token", token)
        .send()
        .await
        .map_err(|error| error.without_url().to_string())?;
    if !response.status().is_success() {
        return Err(format!("wake rejected ({})", response.status()));
    }
    Ok(())
}

fn now_seconds() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn body(loop_running: bool, tick_count: u64, since_tick: Option<f64>,
            goals: serde_json::Value) -> serde_json::Value {
        serde_json::json!({
            "liveness": {
                "loop_running": loop_running,
                "tick_count": tick_count,
                "since_tick_seconds": since_tick,
            },
            "goals": goals,
        })
    }

    fn stalled_goal(id: &str, since: f64) -> serde_json::Value {
        serde_json::json!({
            "goal_id": id, "state": "stalled", "since_progress_seconds": since,
        })
    }

    #[test]
    fn healthy_when_no_goal_is_stalled() {
        let payload = body(true, 5, Some(3.0), serde_json::json!([
            {"goal_id": "g1", "state": "legal_wait", "since_progress_seconds": 9999.0},
            {"goal_id": "g2", "state": "progressing", "since_progress_seconds": 1.0},
        ]));
        assert_eq!(judge(&payload, 0.0), Verdict::Healthy);
    }

    #[test]
    fn legal_wait_is_never_reported_as_stalled() {
        // 等用户决定、等排期都属于合法等待，长期不动是正常的——
        // 把它们报成停滞会让这个信号彻底失去意义。
        let payload = body(true, 5, Some(3.0), serde_json::json!([
            {"goal_id": "g1", "state": "legal_wait", "since_progress_seconds": 86400.0},
        ]));
        assert_eq!(judge(&payload, 0.0), Verdict::Healthy);
    }

    #[test]
    fn stalled_goal_is_reported_with_the_longest_wait() {
        let payload = body(true, 5, Some(3.0), serde_json::json!([
            stalled_goal("short", 1000.0),
            stalled_goal("long", 5000.0),
        ]));
        match judge(&payload, 0.0) {
            Verdict::StalledGoal { goal_id, since_seconds } => {
                assert_eq!(goal_id, "long");
                assert_eq!(since_seconds, 5000.0);
            }
            other => panic!("expected stalled goal, got {other:?}"),
        }
    }

    #[test]
    fn dead_loop_wins_over_stalled_goal() {
        // 循环没在跑时，卡住的目标不是「唤醒就能好」的问题，必须优先报死。
        let payload = body(false, 5, Some(5.0), serde_json::json!([stalled_goal("g1", 999.0)]));
        assert!(matches!(judge(&payload, 0.0), Verdict::LoopDead { .. }));
    }

    #[test]
    fn stale_heartbeat_counts_as_dead() {
        let payload = body(true, 9, Some(HEARTBEAT_STALE_SECONDS + 1.0), serde_json::json!([]));
        assert!(matches!(judge(&payload, 0.0), Verdict::LoopDead { .. }));
    }

    #[test]
    fn long_backoff_is_not_mistaken_for_death() {
        // tick 全局退避上限 600s，还在退避中不等于死了。
        let payload = body(true, 9, Some(600.0), serde_json::json!([]));
        assert_eq!(judge(&payload, 0.0), Verdict::Healthy);
    }

    #[test]
    fn fresh_loop_without_first_tick_is_not_dead() {
        let payload = body(true, 0, None, serde_json::json!([]));
        assert_eq!(judge(&payload, 0.0), Verdict::Healthy);
    }

    #[test]
    fn wake_only_for_stalled_goals_and_respects_cooldown() {
        let stalled = Verdict::StalledGoal { goal_id: "g1".into(), since_seconds: 1000.0 };
        assert!(should_wake(&stalled, None, 0.0));
        assert!(!should_wake(&stalled, Some(0.0), 100.0), "冷却期内不重复唤醒");
        assert!(should_wake(&stalled, Some(0.0), WAKE_COOLDOWN_SECONDS + 1.0));

        let dead = Verdict::LoopDead { since_seconds: Some(5000.0) };
        assert!(!should_wake(&dead, None, 0.0), "循环死了，唤醒解决不了");
        assert!(!should_wake(&Verdict::Healthy, None, 0.0));
    }
}
