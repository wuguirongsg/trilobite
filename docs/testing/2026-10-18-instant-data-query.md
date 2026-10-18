# 即时数据查询通道与三档沉淀（REQ-107 / REQ-108）

日期：2026-10-18
范围：`sidecar/tlb_agent/tools/datasource.py`（新增）、`tools/registry.py`、`agents/research_agent.py`、`sidecar/skills/instant-data-query/SKILL.md`（新增）、`sidecar/tests/test_datasource_tool.py`（新增）

## 要解决的问题

A2UI 卡片能显示和提交，但"卡上的数字从哪来"没有确定性通道：要么模型翻网页摘正文（旧数据、夹杂噪音、不可核对），要么凭印象填。REQ-107 要求的不是"再加个天气工具"，而是**一条品类无关的取数通道**，并且同一问题重复问不能给出三套数字。

## 关键设计判据

**不登记任何业务品类工具。** 天气、汇率、车票、商品都走同一个 `fetch_json`，品类知识留在技能提示词里。否则每加一个需求都要改 sidecar 核心，REQ-107 的 AC3 立刻被破坏——这也是当初否掉 `plugins/` 空壳的同一条理由。

工具只提供三件模型靠自觉做不到的事：

1. **TTL 缓存**：同一 URL 在 TTL 内返回同一份 `data`，落盘在数据根，sidecar 重启后仍有效。
2. **来源与时刻回填**：返回 `source.host` 与 `fetched_at`；`cached=true` 时 `fetched_at` 是**原始**抓取时刻，不是本次调用时刻（否则卡片会谎报"刚查的"）。
3. **SSRF 边界**：拒绝回环、链路本地（云 metadata）、RFC1918、CGNAT、IPv6 ULA。

## 实现中挖到的真实缺陷（重要）

初版用 `ip.is_private / is_reserved` 判定内网。实测直接失败：

```
不允许访问内网地址（api.open-meteo.com 解析到 198.18.2.200）
```

本机走 TUN 模式代理（Clash 类），**所有公网域名**都被解析到 `198.18.0.0/15` fake-IP 网段，而该段在 Python 里 `is_private=True`。用 `is_private` 判断等于把所有正常联网查询一起禁掉——**防护变成了功能缺失**，而且这种错在无代理的机器上测不出来。

改为显式网段黑名单（`_BLOCKED_NETWORKS`），fake-IP 网段放行，RFC1918 仍拒。两条单测分别钉住这两侧：`test_fake_ip_proxy_resolution_is_allowed`、`test_private_lan_resolution_still_blocked`。

## 证据

### 程序化

```
$ PYTHONPATH=.:sidecar sidecar/.venv/bin/python -m pytest sidecar/tests/test_datasource_tool.py -q
14 passed in 0.37s
```

覆盖：首次调用打网络并回填来源、TTL 内不重打且 data 一致、`fetched_at` 不随调用时刻变化、`ttl=0` 禁用缓存、过期后重新抓取、六类不安全 URL 被拒且不发网络、非 JSON 明确报错、TTL 上限钳制、fake-IP 放行、私网仍拒。

相关面回归（含 a2ui / skill / tool）：

```
392 passed, 2 skipped, 1 failed
```

唯一失败是 `.harness` 已记录的既有陈旧用例 `test_vision_tool::test_read_file_redirects_image_to_read_image`（期望输出含 `read_image`，实际文案已改），与本轮改动无关。

### 真实网络（非夹具）

```
first : False 2026-10-18T20:57:18+08:00 api.open-meteo.com
second: True  age= 0  same_data= True
current: {"time": "2026-10-18T20:45", "temperature_2m": 25.6, "relative_humidity_2m": 83,
          "apparent_temperature": 29.7, "weather_code": 0, "wind_speed_10m": 8.1}
```

第一次 `cached=false`，第二次 `cached=true` 且 `data` 逐字段相同 —— AC1 成立。

### 端到端渲染

用上述真实返回值生成 A2UI 卡片（surface `rt_weather_sz`）：`Stat`(气温/湿度/体感/风速) + `Chip`(天气现象 / `api.open-meteo.com` / 观测 20:45 · 查询 20:57)，带图标。首版触发 design-lint L2（用了 3 种彩色语义角色），按建议收敛为仅气温 primary，revision 2 通过。AC4 的"查询 → 结构化结果 → 表格/数值渲染"链路成立。

## 三档沉淀的落点

| 档位 | 承载 | 状态 |
|---|---|---|
| L1 缓存 | `fetch_json` 的 TTL（数据根 `cache/datasource/`） | 已实现并有真实网络证据 |
| L2 留存 | `write_file` 写工作区文件 | 机制既有；**本文档即是演示**（写入 `docs/testing/`，`search_files` 可读回） |
| L3 记忆 | `remember` | 机制既有 |

边界写进了技能：缓存是可丢弃的临时副本，**不能**在后续对话里当结论依据引用；留存文件才是权威记录；记忆只存偏好不存具体数值。

## 未验证（如实标注）

1. **重启后模型自主选用 `fetch_json`**。工具已注册进 `ALWAYS_ON_EXTRA` 并加了编排提示，但需要重启 sidecar 才生效，重启后尚无"真实模型收到天气类问题并主动选中它"的观测。
2. **L2 / L3 的真机闭环**：用户说"把这个存下来"时是否落到文件、下轮能否检索读回，未做真实对话验证。
3. **多品类**：只跑通天气一个品类；汇率接口（frankfurter）写在技能里但未实测；航班/车票/商品没有公共免 key 接口，预期需要凭据或第三方生态（REQ-109 的范围）。
4. **DNS rebinding**：预检挡不住解析后连接落到别的 IP，完整防护需自定义 resolver/连接层，本工具不做。
