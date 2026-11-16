"""每日归纳：一天的材料 → 日记 + core 沉淀（REQ-167）。

为什么按天而不是逐条：逐条判断时手里只有一条消息，信息最少、误判最多，
所以旧设计只能在入口层层设卡（价值门、兜底禁令）。按天归纳时手里有一天的
上下文，识别重点的质量天然高一档；写进 core 前还有第二道关——只有被判为
「重要」的条目才沉淀。两道关比一道关稳。

工程约束：

- **惰性补跑**：桌面应用不保证常驻，没有 cron 也能在打开应用/开始对话时
  把落后的日期补齐。
- **幂等**：同一天重跑覆盖同一个文件；水位只在成功后推进，失败不跳天。
- **单次最多补 3 天**：连开一周机补一周，既贵又差；更早的日期不追。
- **空内容合法**：允许「今日无值得记录的内容」，不给模型硬凑的压力。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from .core_store import CORE_BUDGETS, CORE_KINDS, CoreMemoryOverBudget, CoreMemoryStore

logger = logging.getLogger(__name__)

DIGEST_MAX_DAYS = 3
MAX_SESSION_CHARS = 6000
MAX_TOTAL_CHARS = 24000
MAX_RECORD_ROWS = 20

EMPTY_DAY_TEXT = "今日无值得记录的内容"

_DIGEST_PROMPT = (
    "你在整理一天的工作记录，产出一篇简短日记。只记以后会被读到的东西。\n"
    "\n"
    "按下面六类组织，没有内容的类别直接省略该标题：\n"
    "\n"
    "## 用户需求\n"
    "用户提出了什么要求、要什么结果、否决了什么。写清「要什么」和「为什么」。\n"
    "例：用户要求记忆按「需求 / 完成 / 经验」三类组织，理由是现在记的都是技术细节，\n"
    "看不到他要过什么、做到哪了。\n"
    "\n"
    "## 完成与结论\n"
    "做成了什么、得出什么结论、否决了哪个方案以及为什么。\n"
    "例：记忆检索改为按小节分块，因为整天嵌入只覆盖前 2000 字符，后半段搜不到。\n"
    "这不是流水账：写结果与判断依据，不写先后步骤。\n"
    "\n"
    "## 经验\n"
    "做对了什么、以后可以复用的做法。\n"
    "\n"
    "## 踩过的坑\n"
    "采购上的坑、技术上的坑：现象 + 根因 + 怎么避开。\n"
    "\n"
    "## 客观事实\n"
    "可核对的事实：环境、数据口径、规则、外部约束。\n"
    "\n"
    "## 用户偏好\n"
    "用户表达的风格偏好、沟通方式。\n"
    "\n"
    "规则：\n"
    "- 每条一句话，必须带具体事实（结论、数字、文件名、口径），不要空话。\n"
    "- 「完成与结论」只写结果，不写过程：写「X 已实现并通过 136 项测试」，\n"
    "  不写「先读了 A，又改了 B，最后跑了测试」。\n"
    "- 不记过程状态：谁在等谁、任务派给谁、临时进度、执行到第几步。\n"
    "  运行时长、重试次数、被哪次重启打断，都算过程状态，不写。\n"
    "- 不复述对话，不做会议记录。\n"
    "- 同一天没有值得记的内容时，正文只写：今日无值得记录的内容\n"
    "\n"
    "正文之后另起一个代码块，列出需要长期记住、以后每次对话都该知道的条目：\n"
    "```json\n"
    '{"promote": [{"kind": "memory", "text": "用户要：一句话"}]}\n'
    "```\n"
    "kind 取 memory（需求/完成/经验/坑/客观事实）或 user（用户偏好）。\n"
    "text 以「用户要：」「已完成：」「经验：」「坑：」「事实：」之一开头，"
    "标出它属于哪一类，方便以后一眼分辨。\n"
    "通常 0~3 条，没有就给空数组。不要为了凑数把过程细节塞进来。"
)


class DailyDigestService:
    def __init__(
        self,
        root: Path | None = None,
        *,
        core: CoreMemoryStore | None = None,
        llm_factory=None,
        timeout: float = 90.0,
    ) -> None:
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        self.root = Path(root).resolve()
        self.core = core or CoreMemoryStore(self.root)
        self.timeout = float(timeout)
        self._llm_factory = llm_factory
        self.state_path = self.core.dir / "digest_state.json"

    # ---------------- 状态 ----------------

    def _state(self) -> dict:
        if not self.state_path.exists():
            return {}
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def watermark(self) -> str | None:
        return self._state().get("last_digest_day")

    def _advance(self, day: str) -> None:
        state = self._state()
        last = state.get("last_digest_day")
        if last and day <= last:
            return
        state["last_digest_day"] = day
        state["updated_at"] = time.time()
        try:
            self.core.dir.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:  # 水位写不进去不该丢掉已写好的日记
            logger.warning("memory digest watermark write failed: %s", exc)

    def pending_days(self, now: datetime | None = None) -> list[str]:
        """需要补的日期：昨天往前最多 3 天，已归纳的跳过。"""
        today = (now or datetime.now()).date()
        yesterday = today - timedelta(days=1)
        start = yesterday - timedelta(days=DIGEST_MAX_DAYS - 1)
        last = self.watermark()
        if last:
            try:
                start = max(start, date.fromisoformat(last) + timedelta(days=1))
            except ValueError:
                pass
        days: list[str] = []
        cursor = start
        while cursor <= yesterday:
            days.append(cursor.isoformat())
            cursor += timedelta(days=1)
        return days[-DIGEST_MAX_DAYS:]

    # ---------------- 材料聚合 ----------------

    @staticmethod
    def _in_day(value, day: str) -> bool:
        if value is None:
            return False
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 1e11 else value
            try:
                return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d") == day
            except (OSError, OverflowError, ValueError):
                return False
        if isinstance(value, str):
            return value[:10] == day
        return False

    def _collect_conversations(self, day: str) -> list[dict]:
        index = self.root / "conversations" / "_index.json"
        if not index.is_file():
            return []
        try:
            metas = json.loads(index.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(metas, list):
            return []
        sessions: list[dict] = []
        for meta in metas:
            if not isinstance(meta, dict):
                continue
            cid = meta.get("id")
            if not isinstance(cid, str) or not cid or "/" in cid or ".." in cid:
                continue
            path = self.root / "conversations" / f"{cid}.json"
            if not path.is_file():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            messages = raw.get("messages") if isinstance(raw, dict) else raw
            if not isinstance(messages, list):
                continue
            lines: list[str] = []
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                if msg.get("role") not in {"user", "assistant"}:
                    continue
                if not self._in_day(msg.get("createdAt"), day):
                    continue
                text = msg.get("content")
                if not isinstance(text, str) or not text.strip():
                    continue
                lines.append(f"{'用户' if msg['role'] == 'user' else '助手'}：{text.strip()}")
            if lines:
                sessions.append({
                    "id": cid,
                    "title": str(meta.get("title") or cid),
                    "text": "\n".join(lines)[:MAX_SESSION_CHARS],
                })
        return sessions

    def _collect_projects(self, day: str) -> list[dict]:
        db = self.root / "trilobite.db"
        if not db.is_file():
            return []
        try:
            conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            return []
        records: list[dict] = []
        try:
            for table, label, column in (
                ("requirements", "需求", "title"),
                ("tasks", "任务", "title"),
                ("project_dev_log", "开发日志", "summary"),
            ):
                try:
                    cursor = conn.execute(
                        f"SELECT {column} AS t FROM {table} "
                        "WHERE substr(updated_at,1,10)=? LIMIT ?",
                        (day, MAX_RECORD_ROWS),
                    )
                except sqlite3.Error:
                    continue  # 缺表不该让整次归纳失败
                for row in cursor.fetchall():
                    text = str(row["t"] or "").strip()
                    if text:
                        records.append({"label": label, "text": text[:400]})
        finally:
            conn.close()
        return records

    def _collect(self, day: str) -> dict:
        return {
            "day": day,
            "conversations": self._collect_conversations(day),
            "projects": self._collect_projects(day),
        }

    def _render_material(self, day: str, material: dict) -> str:
        parts = [f"日期：{day}"]
        sessions = material.get("conversations") or []
        if sessions:
            parts.append("## 当天的对话")
            budget = MAX_TOTAL_CHARS
            for session in sessions:
                block = f"### {session['title']}\n{session['text']}"
                if len(block) > budget:
                    break
                parts.append(block)
                budget -= len(block)
        records = material.get("projects") or []
        if records:
            parts.append("## 项目账本上当天有更新的记录")
            parts.extend(f"- [{r['label']}] {r['text']}" for r in records)
        if len(parts) <= 1:
            return ""
        return "\n\n".join(parts)

    # ---------------- 归纳 ----------------

    def _factory(self):
        if self._llm_factory is not None:
            return self._llm_factory
        from tlb_agent.core.llm import get_llm

        return get_llm

    @staticmethod
    def _parse(raw: str) -> tuple[str, list[dict]]:
        text = (raw or "").strip()
        promote: list[dict] = []
        if "```json" in text:
            head, _, tail = text.partition("```json")
            body, _, _rest = tail.partition("```")
            text = head.strip()
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                for item in payload.get("promote") or []:
                    if not isinstance(item, dict):
                        continue
                    value = str(item.get("text") or "").strip()
                    if not value:
                        continue
                    kind = item.get("kind") if item.get("kind") in {"memory", "user"} else "memory"
                    promote.append({"kind": kind, "text": value})
        return text.strip(), promote

    async def _digest_day(self, day: str, material: dict) -> tuple[str, list[dict], str]:
        payload = self._render_material(day, material)
        empty = f"# {day}\n\n{EMPTY_DAY_TEXT}\n"
        if not payload.strip():
            return empty, [], "empty"
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = self._factory()()
        message = await asyncio.wait_for(
            llm.ainvoke([
                SystemMessage(content=_DIGEST_PROMPT),
                HumanMessage(content=payload),
            ]),
            timeout=self.timeout,
        )
        markdown, promote = self._parse(getattr(message, "content", "") or "")
        if not markdown:
            return empty, promote, "empty"
        return f"# {day}\n\n{markdown}\n", promote, "llm"

    def _promote(self, items: list[dict], *, day: str | None = None) -> tuple[int, int]:
        """把重要项合并进 core；超预算时转入待整合队列，绝不静默丢弃。

        返回值 ``(applied, queued)``：``queued`` 是进了 ``pending_promote.jsonl``
        的条数——它们会在 core 腾出余量后由 ``_drain_pending`` 自动回灌。
        """
        if not items:
            return 0, 0
        applied = queued = 0
        for kind in CORE_KINDS:
            additions = [i["text"] for i in items if i.get("kind") == kind and i.get("text")]
            if not additions:
                continue
            current = self.core.read(kind)["text"].rstrip()
            block = "\n".join(f"- {text.strip()}" for text in additions)
            merged = f"{current}\n\n{block}".strip() if current else block
            try:
                self.core.write(kind, merged)
                applied += len(additions)
            except CoreMemoryOverBudget as exc:
                queued += self.core.append_pending(
                    [{"kind": kind, "text": text, "day": day} for text in additions]
                )
                logger.warning("memory promote queued, core over budget: %s", exc)
        return applied, queued

    def _drain_pending(self) -> int:
        """把待整合队列里放得下的条目回灌进 core；放不下的留在队列里等下次。"""
        items = self.core.read_pending()
        if not items:
            return 0
        remaining = list(items)
        for kind in CORE_KINDS:
            queue = [item for item in remaining if item["kind"] == kind]
            if not queue:
                continue
            budget = CORE_BUDGETS[kind]
            current = self.core.read(kind)["text"].rstrip()
            accepted: list[str] = []
            for item in queue:
                candidate = f"{current}\n- {item['text']}".strip() if current else f"- {item['text']}"
                if len(candidate) > budget:
                    break  # 队列有序，后面只会更长
                current = candidate
                accepted.append(item["text"])
            if not accepted:
                continue
            try:
                self.core.write(kind, current)
            except CoreMemoryOverBudget as exc:  # 兜底：表达式与落盘口径不一致时不丢内容
                logger.warning("memory pending drain skipped: %s", exc)
                continue
            remaining = [
                item for item in remaining
                if not (item["kind"] == kind and item["text"] in accepted)
            ]
        drained = len(items) - len(remaining)
        if drained:
            self.core.write_pending(remaining)
        return drained

    async def run(self, *, days: list[str] | None = None, now: datetime | None = None) -> dict:
        targets = list(days) if days else self.pending_days(now)
        drained = self._drain_pending()  # 先腾出的余量立刻回灌，不留旧账
        results: list[dict] = []
        for day in targets:
            try:
                material = self._collect(day)
                markdown, promote, mode = await self._digest_day(day, material)
            except Exception as exc:  # noqa: BLE001 - 单天失败不该拖垮整批，也不推进水位
                logger.warning("memory digest failed for %s: %s", day, exc)
                results.append({"day": day, "written": False, "mode": "failed", "error": str(exc)})
                continue
            written = self.core.write_day(day, markdown)
            applied, queued = self._promote(promote, day=day)
            self._advance(day)
            results.append({
                "day": day,
                "written": True,
                "mode": mode,
                "chars": written["chars"],
                "promoted": applied,
                "promote_queued": queued,
            })
        return {"days": results, "watermark": self.watermark(), "drained": drained}

    def run_if_due(self, *, now: datetime | None = None) -> dict:
        """同步入口：给应用启动/对话开始时调用。无可补日期时立即返回。"""
        pending = self.pending_days(now)
        if not pending:
            return {"days": [], "watermark": self.watermark()}
        return asyncio.run(self.run(days=pending))


# 进程级互斥：并发触发时只有一份归纳在跑，其余立即让路。
_KICK_LOCK = threading.Lock()


def kick_if_due(*, now: datetime | None = None, root: Path | None = None, llm_factory=None) -> dict:
    """对话入口的低成本触发。

    ``pending`` 为空时只做一次日期计算，不发起任何 LLM 调用、不写文件；
    有落后日期时在后台线程执行，调用方（请求线程）立即返回。
    """
    try:
        service = DailyDigestService(root, llm_factory=llm_factory)
        pending = service.pending_days(now)
        if not pending:
            return {"kicked": False, "reason": "nothing_due", "days": []}
        if not _KICK_LOCK.acquire(blocking=False):
            return {"kicked": False, "reason": "already_running", "days": pending}
    except Exception as exc:  # noqa: BLE001 - 触发出错不得影响对话
        logger.warning("memory digest kick skipped: %s", exc)
        return {"kicked": False, "reason": "error"}

    def _run() -> None:
        try:
            service.run_if_due(now=now)
        except Exception:  # noqa: BLE001 - 后台失败只记录
            logger.exception("memory digest kick failed")
        finally:
            _KICK_LOCK.release()

    threading.Thread(target=_run, name="memory-digest-kick", daemon=True).start()
    return {"kicked": True, "days": pending}
