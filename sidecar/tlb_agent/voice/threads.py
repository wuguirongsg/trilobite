"""语音对话线程（REQ-196）：把语音轮次组织成可持久化的「会话段」。

为什么不按天切：人心里一段对话结束于沉默和话题转向，不是零点。按天切会切断
跨零点的连续讲述，又会把一天内不相干的多段压在一起。所以这里只有两个依据——
空闲间隔（主）与段内容量（兜底），日历不参与切分。

轮次正文不在这里复制：仍由 memory/events-v1/voice-turns.jsonl 承载（该文件
本来就在记可见文本），本模块只在索引里维护段边界，读的时候按 thread_id 过滤。
这样同一份对话不会有第二个副本，也不会出现两处不一致。
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# 空闲 30 分钟：短于此继续同一段，长于此认为「这段聊完了」。
IDLE_SECONDS = 1800.0
# 段内容量兜底：再长的连续对话，上下文也必须收口。
MAX_TURNS = 60
# 恢复时带回的最近轮次：够接住话头，又不把首字延迟拖长。
RECENT_TURNS = 6

# 旧版本把「主动开口」的长提示当成用户发言存过（REQ-292 修正前）。那不是用户
# 说过的话：历史列表的标题、恢复的最近几轮、历史详情都不该拿它当内容。
_PROMPT_LEAK_PREFIXES = ("（这是系统提示", "（主动开口）")
# 主动开口的占位轮：用户这轮没说话，用户侧只放一个省略号。它同样不是用户说过的
# 话——留在账本里会变成一串「用户：……」，模型读到后把占位当成用户在连发省略号，
# 甚至在回答里评论「你每条消息前都有省略号，是不是在测试什么」（真实发生过）。
# 判据收在这一处，写账本、读账本、交接摘要与主动开口素材四个下游共用。
_PLACEHOLDER_RE = re.compile(r"[…\.。·\s]{1,16}")


def is_prompt_leak(role: str, text: str) -> bool:
    if role != "user":
        return False
    flat = str(text or "").strip()
    if not flat:
        return False
    return flat.startswith(_PROMPT_LEAK_PREFIXES) or _PLACEHOLDER_RE.fullmatch(flat) is not None
# 交接摘要预算（字符）：core 记忆占 700，语音 prompt 还要放当前轮，
# 400 是「交代清楚在聊什么、说到哪」而不挤占当前问题的量级。
CARRY_OVER_CHARS = 400
# 交接里的末尾原文句数：开头给主题，末尾给进度。
CARRY_OVER_TAIL = 2
_LINE_CHARS = 120

_INDEX_PARTS = ("voice", "threads.json")
_TURNS_PARTS = ("memory", "events-v1", "voice-turns.jsonl")


@dataclass(frozen=True)
class ThreadTurn:
    role: str
    content: str
    created_at: float = 0.0
    # 这一轮执行过的工具调用（REQ-197）。旧行没有这个字段，缺省即空。
    tools: tuple[dict, ...] = ()
    turn_id: str = ""
    results: tuple[dict, ...] = ()


@dataclass(frozen=True)
class ThreadSummary:
    """历史列表里的一行：够看出「这段是什么时候、聊了什么」即可，不带全文。"""

    thread_id: str
    started_at: float
    last_at: float
    turns: int
    preview: str
    has_tools: bool
    # 这一段最近一次用户说话的语言（REQ-299）；旧索引没有这个键，缺省即空。
    lang: str = ""


@dataclass
class ThreadView:
    """「该用哪一段、带什么上下文」的答案。"""

    thread_id: str
    resumed: bool
    recent: list[ThreadTurn] = field(default_factory=list)
    carry_over: str = ""
    has_previous: bool = False


def _clip(text: str, limit: int = _LINE_CHARS) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: max(limit - 1, 0)] + "…"


def carry_over_text(
    turns: list[ThreadTurn], budget: int = CARRY_OVER_CHARS, tail: int = CARRY_OVER_TAIL
) -> str:
    """从一段轮次里抽交接文本：开头那条用户话 + 末尾几条原文。

    确定性抽取，不调用模型——语音首字延迟经不起一次额外推理，而交接需要的只是
    「在聊什么、说到哪」，不需要多漂亮的概括。开头那句通常交代了主题，末尾几句
    交代了进度，中间过程交给事件检索去补。
    """
    said = [turn for turn in turns if str(turn.content or "").strip()]
    if not said:
        return ""
    kept = max(int(tail), 1)
    tail_start = max(len(said) - kept, 0)
    lines: list[str] = []
    opening = next((index for index, turn in enumerate(said) if turn.role == "user"), -1)
    if 0 <= opening < tail_start:
        lines.append(f"这段开头是：{_clip(said[opening].content)}")
    for turn in said[tail_start:]:
        who = "用户" if turn.role == "user" else "你"
        lines.append(f"{who}：{_clip(turn.content)}")
    text = "\n".join(lines)
    return text if len(text) <= budget else text[: max(budget - 1, 0)] + "…"


def render_carry_over(view: ThreadView) -> str:
    """把交接文本包成可直接拼进 system prompt 的段落；没有就返回空串。"""
    if not view.carry_over.strip():
        return ""
    return (
        "【上一段语音对话】以下是上一段对话的交接，用来自然接上话头。"
        "它不是用户本轮说的话，也不要直接复述给用户：\n" + view.carry_over.strip()
    )


class VoiceThreadStore:
    """线程索引 + 轮次引用。

    索引落在 ``voice/threads.json``（小文件、原子替换），轮次正文仍在
    ``memory/events-v1/voice-turns.jsonl``。写入是「每轮一次索引更新」，
    语音链路本身就是单窗口串行，不需要额外加锁。
    """

    def __init__(self, root: Path | str):
        self.root = Path(root)

    # --- 路径 -------------------------------------------------------------
    @property
    def index_path(self) -> Path:
        return self.root.joinpath(*_INDEX_PARTS)

    @property
    def turns_path(self) -> Path:
        return self.root.joinpath(*_TURNS_PARTS)

    # --- 索引读写 ---------------------------------------------------------
    def _read_index(self) -> dict:
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # 索引缺失或损坏都按「还没有任何段」处理：宁可丢边界，不要让语音起不来。
            return {"threads": [], "active": None}
        if not isinstance(data, dict):
            return {"threads": [], "active": None}
        threads = [
            entry
            for entry in (data.get("threads") or [])
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"]
        ]
        active = data.get("active")
        return {"threads": threads, "active": active if isinstance(active, str) else None}

    def _write_index(self, index: dict) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.index_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        # 原子替换：半个索引会让下一次恢复找不到段，还会把进行中的对话判成新段。
        tmp.replace(self.index_path)

    @staticmethod
    def _entry(index: dict, thread_id: str | None) -> dict | None:
        if not thread_id:
            return None
        return next((entry for entry in index["threads"] if entry.get("id") == thread_id), None)

    @staticmethod
    def _latest_other(index: dict, thread_id: str | None) -> dict | None:
        others = [entry for entry in index["threads"] if entry.get("id") != thread_id]
        if not others:
            return None
        return max(others, key=lambda entry: float(entry.get("started_at") or 0.0))

    # --- 轮次读取 ---------------------------------------------------------
    def _scan(self) -> dict[str, list[ThreadTurn]]:
        """一次扫描按段分组。

        列表页要展示很多段，逐段各自重读整个文件是 O(段数 × 行数)；这里扫一遍
        分组，turns() 也从它取。文件本身是纯追加的小 jsonl，扫全量代价可接受。

        旧行没有 thread_id（本需求之前写入的），自然被跳过；半行/坏行跳过而不是
        整段失败——一段历史读不出来，不该让这次语音起不来。
        """
        grouped: dict[str, list[ThreadTurn]] = {}
        try:
            with self.turns_path.open(encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row, dict):
                        continue
                    thread_id = row.get("thread_id")
                    role, text = row.get("role"), row.get("text")
                    if not isinstance(thread_id, str) or not thread_id:
                        continue
                    if role not in {"user", "assistant"} or not str(text or "").strip():
                        continue
                    raw_tools = row.get("tools")
                    tools = (
                        tuple(item for item in raw_tools if isinstance(item, dict))
                        if isinstance(raw_tools, list)
                        else ()
                    )
                    grouped.setdefault(thread_id, []).append(
                        ThreadTurn(role, str(text), float(row.get("created_at") or 0.0), tools,
                                   str(row.get("turn_id") or ""))
                    )
        except OSError:
            pass
        # Results are saved before speech ends. A cancelled/killed reply may
        # have no transcript row yet; its document still belongs in history.
        from dataclasses import replace
        from .results import ResultStore

        store = ResultStore(self.root)
        by_thread: dict[str, dict[str, list[dict]]] = {}
        try:
            for result in store.history():
                by_thread.setdefault(result["thread_id"], {}).setdefault(result["turn_id"], []).append(result)
        except (OSError, sqlite3.Error):
            # A damaged result index must not erase existing spoken history.
            logging.getLogger(__name__).warning("voice result history unavailable")
        for thread_id, by_turn in by_thread.items():
            turns = grouped.setdefault(thread_id, [])
            for index, turn in enumerate(turns):
                if turn.turn_id in by_turn:
                    turns[index] = replace(turn, results=tuple(by_turn.pop(turn.turn_id)))
            for turn_id, results in by_turn.items():
                turns.append(ThreadTurn("assistant", "（本轮已保存文档，语音记录未完整结束。）",
                                        min(r["created_at"] for r in results), (), turn_id, tuple(results)))
            turns.sort(key=lambda turn: turn.created_at)
        return grouped

    def turns(self, thread_id: str) -> list[ThreadTurn]:
        """按 thread_id 取该段全部轮次。"""
        if not thread_id:
            return []
        return self._scan().get(thread_id, [])

    def list_threads(self, limit: int = 60) -> list[ThreadSummary]:
        """按最近活动倒序列出有内容的段（REQ-197 的历史列表）。"""
        grouped = self._scan()
        collected: list[ThreadSummary] = []
        for entry in self._read_index()["threads"]:
            turns = grouped.get(entry["id"]) or []
            if not turns:
                continue  # 没有轮次的段是「打开就关」的残留，不该出现在历史里
            opening = next((turn.content for turn in turns
                            if turn.role == "user" and not is_prompt_leak(turn.role, turn.content)),
                           next((turn.content for turn in turns
                                 if not is_prompt_leak(turn.role, turn.content)), ""))
            collected.append(
                ThreadSummary(
                    thread_id=entry["id"],
                    started_at=float(entry.get("started_at") or turns[0].created_at),
                    last_at=float(entry.get("last_at") or turns[-1].created_at),
                    turns=len(turns),
                    preview=_clip(opening, 60),
                    has_tools=any(turn.tools for turn in turns),
                    lang=str(entry.get("lang") or ""),
                )
            )
        collected.sort(key=lambda item: item.last_at, reverse=True)
        return collected[: max(int(limit), 1)]

    # --- 判定 -------------------------------------------------------------
    @staticmethod
    def _continues(entry: dict, now: float) -> bool:
        last_at = float(entry.get("last_at") or 0.0)
        turns = int(entry.get("turns") or 0)
        if turns >= MAX_TURNS:
            return False  # 容量兜底：这一段该收了
        gap = now - last_at
        # gap < 0 说明时钟被回拨（休眠唤醒/改系统时间）。此时不知道过了多久，
        # 按「继续」处理比凭空开新段更保守——上下文多带一点，好过突然失忆。
        return gap <= IDLE_SECONDS

    def resolve(self, now: float | None = None) -> ThreadView:
        """决定这一轮属于哪一段，以及要带什么上下文。"""
        moment = time.time() if now is None else float(now)
        index = self._read_index()
        entry = self._entry(index, index.get("active"))
        if entry is not None and self._continues(entry, moment):
            return ThreadView(
                thread_id=entry["id"],
                resumed=True,
                recent=self.turns(entry["id"])[-RECENT_TURNS:],
                has_previous=len(index["threads"]) > 1,
            )
        active_id = index.get("active")
        # 打开就关的会话会留下没有轮次的空段：它们既无可恢复内容，也会让
        # 「上一段」指向一片空白，顺手清掉。
        index["threads"] = [entry for entry in index["threads"] if int(entry.get("turns") or 0) > 0]
        # 要交接的「上一段」就是即将结束的这一段；它若是空段（刚被清掉），
        # 才退回到更早的一段。
        previous = self._entry(index, active_id) or self._latest_other(index, active_id)
        thread_id = uuid.uuid4().hex
        carry = carry_over_text(self.turns(previous["id"])) if previous else ""
        entry = {"id": thread_id, "started_at": moment, "last_at": moment, "turns": 0}
        if carry:
            # 交接存进索引而不是只返回给调用方：真正要注入 prompt 的是 /dialogue，
            # 它和 resolve 是两个请求，中间隔着前端一次往返。
            entry["carry_over"] = carry
        index["threads"].append(entry)
        index["active"] = thread_id
        self._write_index(index)
        return ThreadView(
            thread_id=thread_id,
            resumed=False,
            recent=[],
            carry_over=carry,
            has_previous=len(index["threads"]) > 1,
        )

    def pending_carry_over(self, thread_id: str) -> str:
        """取出该段的交接文本并消耗掉（一次性）。

        消耗式：同一段只该在开头注入一次，否则每轮都会把「上一段」重讲一遍。
        """
        if not thread_id:
            return ""
        index = self._read_index()
        entry = self._entry(index, thread_id)
        if entry is None:
            return ""
        carry = entry.pop("carry_over", "")
        if not isinstance(carry, str) or not carry.strip():
            return ""
        self._write_index(index)
        return carry

    def previous(self, now: float | None = None) -> ThreadView | None:
        """强制切回上一条段（「接着上一段说」）。没有更早的段就返回 None。"""
        moment = time.time() if now is None else float(now)
        index = self._read_index()
        entry = self._latest_other(index, index.get("active"))
        if entry is None:
            return None
        entry["last_at"] = moment
        index["active"] = entry["id"]
        self._write_index(index)
        return ThreadView(
            thread_id=entry["id"],
            resumed=True,
            recent=self.turns(entry["id"])[-RECENT_TURNS:],
            has_previous=self._latest_other(index, entry["id"]) is not None,
        )

    def record(
        self, thread_id: str, role: str, text: str, now: float | None = None, lang: str = ""
    ) -> int:
        """把一轮记进段内，返回该段累计轮次。正文由调用方写进 voice-turns.jsonl。"""
        if role not in {"user", "assistant"} or not str(text or "").strip():
            return 0
        if not thread_id:
            return 0
        moment = time.time() if now is None else float(now)
        index = self._read_index()
        entry = self._entry(index, thread_id)
        if entry is None:
            entry = {"id": thread_id, "started_at": moment, "last_at": moment, "turns": 0}
            index["threads"].append(entry)
        entry["last_at"] = moment
        entry["turns"] = int(entry.get("turns") or 0) + 1
        # 只记用户轮的语言（REQ-299）：助理说过的话是结果，不是用户偏好。
        # 主动开口不是用户发言，不会走到这里，所以这段语言不会被自己污染。
        if role == "user" and str(lang or "").strip():
            entry["lang"] = str(lang).strip()[:8]
        # 记一轮就把它设为活跃段：用户主动接着上一段说时，后续轮次自然归到这里。
        index["active"] = thread_id
        self._write_index(index)
        return entry["turns"]

    def thread_language(self, thread_id: str) -> str:
        """这段最近一次用户说话的语言（REQ-299）；没有记录就返回空串。

        主动开口就靠它决定说什么语言：用户这会儿没说话，本轮推不出语言，
        但这段对话里他上一次是用哪种语言开口的，是现成且可靠的依据。
        """
        if not thread_id:
            return ""
        entry = self._entry(self._read_index(), thread_id)
        if entry is None:
            return ""
        return str(entry.get("lang") or "").strip()
