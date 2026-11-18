"""机器人自己的语音会话历史：检索与回读。

为什么单独一层：语音轮次落在 ``memory/events-v1/voice-turns.jsonl``（段边界由
``voice/threads.json`` 维护），与主智能体的 ``conversations/`` 索引是两套账本。
``search_conversation_history`` 原来只查后者，于是用户问「我们昨天聊过啥」时，
命中的全是主智能体（协作对话）的内容，模型就把它说成"我们聊的"——既读不到自己
的历史，又混淆了两类对话。

这里不建向量索引：语音账本是纯追加的小 jsonl（几百行量级），按时间线索 +
字符重叠打分足够定位「哪一段、说了什么」，代价远低于引入第二条嵌入链路。

只读可见文本：voice-turns.jsonl 里本来就只有 user/assistant 正文与工具轨迹，
不含 thought，也从音频转写之外拿不到别的东西。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import time

__all__ = ["scan_threads", "search_threads", "read_thread", "thread_title", "time_window"]

_TURNS_PARTS = ("memory", "events-v1", "voice-turns.jsonl")
#: 账本读取上限：小文件全量扫；异常膨胀时不做无界读取。
_MAX_BYTES = 32 * 1024 * 1024
#: 单次检索最多回看多少段（倒序），避免超长账本拖慢语音轮次。
_MAX_THREADS = 400
_CLIP = 180
_TITLE = 40

#: 时间线索：先匹配更具体的（前天）再匹配泛的（今天），否则「今天」会抢在
#: 「昨天」前面命中，把时间窗推到错误的一天。
_DAY_WORDS = (
    ("前天", 2),
    ("昨天", 1),
    ("昨日", 1),
    ("昨儿", 1),
    ("今天", 0),
    ("今日", 0),
    ("刚才", None),
    ("刚刚", None),
)

#: 提问里的「指示词」。它们不承载话题内容，留在查询里会让所有段都被判定为
#: 相关（"聊过"在每段都出现过），所以先剥掉再取内容片段。
_FILLERS = (
    "你看一下", "你看", "帮我", "回忆", "回顾", "看一下", "找一下", "查一下",
    "我们", "你们", "咱们", "你和我", "我和你", "跟我", "我跟你",
    "聊过什么", "聊了什么", "聊过啥", "聊了啥", "聊过", "聊了", "聊的",
    "说过什么", "说了什么", "说过啥", "说了啥", "说过", "说了", "讲了", "讲过",
    "是什么", "有什么", "哪些", "什么", "啥", "内容", "记录", "对话", "历史",
    "还记得", "记得", "还记不记得", "上次", "之前", "那次", "那会儿", "那会",
    "今天", "昨天", "前天", "这周", "本周", "上周", "最近", "刚才", "刚刚",
    "一下", "关于", "以及", "还有", "这个", "那个", "事情", "东西",
    "吗", "呢", "吧", "啊", "了", "的", "是", "我", "你", "他", "她", "它",
    "和", "与", "在", "有", "说",
)
_PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)


def _tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")
    except Exception:  # noqa: BLE001 - 无 tzdata 时退固定东八区
        return timezone(timedelta(hours=8))


def _local(moment: float) -> datetime:
    return datetime.fromtimestamp(float(moment), _tz())


def _at_text(moment: float) -> str:
    return _local(moment).strftime("%Y-%m-%d %H:%M")


def _day_start(moment: datetime, offset: int = 0) -> datetime:
    start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=offset)


_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _cn_number(text: str) -> int | None:
    """「三天」「两周」这类口语量词：只处理两位数以内，够用且不猜。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if len(text) == 1:
        return _CN_DIGITS.get(text)
    if text == "十":
        return 10
    if text.startswith("十") and len(text) == 2:
        tail = _CN_DIGITS.get(text[1])
        return 10 + tail if tail else None
    if text.endswith("十") and len(text) == 2:
        head = _CN_DIGITS.get(text[0])
        return head * 10 if head else None
    if len(text) == 3 and text[1] == "十":
        head, tail = _CN_DIGITS.get(text[0]), _CN_DIGITS.get(text[2])
        return head * 10 + tail if head and tail else None
    return None


def time_window(query: str, now: float | None = None) -> tuple[float, float] | None:
    """把提问里的时间词解释成一个左闭右开区间；没有时间词返回 None。

    只做「用户话里明说的时间」，猜不出就交给内容匹配——把没说的窗口当成
    「最近七天」会让回答假装看到了完整的一段历史。
    """
    text = str(query or "")
    moment = _local(now if now is not None else time.time())

    # 中文量词先归一成数字：「最近三天」「近两周」也得落成时间窗，否则这句话
    # 会被当成没有时间线索，转而去内容匹配，命中一堆不相干的段。
    def _relative(match: re.Match) -> str:
        number = _cn_number(match.group(2))
        return f"{match.group(1)}{number}{match.group(3)}" if number else match.group(0)

    def _ago(match: re.Match) -> str:
        number = _cn_number(match.group(1))
        return f"{number}{match.group(2)}前" if number else match.group(0)

    text = re.sub(r"(最近|近|过去)\s*([一二三四五六七八九十两\d]{1,3})\s*(天|日)", _relative, text)
    text = re.sub(r"([一二三四五六七八九十两\d]{1,3})\s*(天|日)前", _ago, text)

    match = re.search(r"(?:最近|近|过去)\s*(\d{1,2})\s*天", text)
    if match:
        days = max(1, min(int(match.group(1)), 365))
        end = time.time() if now is None else float(now)
        return end - days * 86400.0, end
    match = re.search(r"(\d{1,2})\s*天前", text)
    if match:
        days = max(1, min(int(match.group(1)), 365))
        end = time.time() if now is None else float(now)
        return end - days * 86400.0, end
    match = re.search(r"(20\d{2})-(\d{1,2})-(\d{1,2})", text)
    if match:
        try:
            start = datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=moment.tzinfo)
        except ValueError:
            start = None
        if start is not None:
            return start.timestamp(), (start + timedelta(days=1)).timestamp()
    if "这周" in text or "本周" in text:
        monday = _day_start(moment) - timedelta(days=moment.weekday())
        return monday.timestamp(), moment.timestamp() + 1.0
    if "上周" in text:
        monday = _day_start(moment) - timedelta(days=moment.weekday())
        return (monday - timedelta(days=7)).timestamp(), monday.timestamp()
    for word, offset in _DAY_WORDS:
        if word not in text:
            continue
        if offset is None:  # 刚才/刚刚
            return moment.timestamp() - 3600.0, moment.timestamp() + 1.0
        start = _day_start(moment, offset)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()
    if "晚上" in text or "早上" in text or "下午" in text:
        # 只说了时段没说哪天：按今天处理，总比当成「没有时间线索」更接近本意。
        start = _day_start(moment)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()
    return None


def _grams(text: str) -> set[str]:
    flat = _PUNCT.sub("", str(text or "").lower())
    if len(flat) < 2:
        return {flat} if flat else set()
    return {flat[i : i + 2] for i in range(len(flat) - 1)}


def _content_grams(query: str) -> set[str]:
    """查询里真正指向话题的部分；只有指示词时返回空集。"""
    text = str(query or "")
    for filler in _FILLERS:
        text = text.replace(filler, " ")
    text = re.sub(r"(?:最近|近|过去)\s*\d{1,2}\s*天|\d{1,2}\s*天前|20\d{2}-\d{1,2}-\d{1,2}", " ", text)
    return _grams(text)


def _clip(text: str, limit: int = _CLIP) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def scan_threads(root: Path | str, limit: int = _MAX_THREADS) -> dict[str, list[dict]]:
    """按段分组读语音账本；没有 thread_id 的旧行跳过（与 threads.py 同口径）。"""
    path = Path(root).joinpath(*_TURNS_PARTS)
    try:
        if path.stat().st_size > _MAX_BYTES:
            return {}
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    grouped: dict[str, list[dict]] = {}
    for line in lines[-20000:]:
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
        role, text = row.get("role"), str(row.get("text") or "")
        if not isinstance(thread_id, str) or not thread_id:
            continue
        if role not in {"user", "assistant"} or not text.strip():
            continue
        try:
            created = float(row.get("created_at") or 0.0)
        except (TypeError, ValueError):
            created = 0.0
        turn_id = str(row.get("turn_id") or "")
        if not turn_id:
            # 极旧的行走不到这里（record_voice_turn 一直写 turn_id），但索引若出现
            # 缺 ID 的行，合成一个确定性 id 才能让「先搜再回读」这一步对上锚点。
            turn_id = f"{thread_id[:12]}:{int(created)}:{role}"
        grouped.setdefault(thread_id, []).append(
            {"role": role, "text": text, "created_at": created, "turn_id": turn_id}
        )
    for turns in grouped.values():
        turns.sort(key=lambda turn: turn["created_at"])
    if len(grouped) <= limit:
        return grouped
    newest = sorted(grouped, key=lambda tid: grouped[tid][-1]["created_at"], reverse=True)[:limit]
    return {tid: grouped[tid] for tid in newest}


def thread_title(turns: list[dict]) -> str:
    opening = next((turn["text"] for turn in turns if turn["role"] == "user"), "")
    if not opening:  # 理论上不会发生；兜底用第一句，别返回空标题
        opening = turns[0]["text"] if turns else ""
    return _clip(opening, _TITLE)


def _snippet(turns: list[dict], grams: set[str], windowed: bool) -> tuple[str, str, str]:
    """挑出最能说明「这段聊了什么」的一到三条，返回 (turn_id, role, text)。"""
    if not turns:
        return "", "mixed", ""
    if grams and not windowed:
        def score(turn: dict) -> float:
            own = _grams(turn["text"])
            return len(grams & own) / len(grams)

        ranked = sorted(enumerate(turns), key=lambda pair: (score(pair[1]), pair[1]["created_at"]), reverse=True)
        picked = [pair[1] for pair in ranked[:2]]
    else:
        # 纯时间提问（「昨天聊过啥」）没有内容词：开头那句交代主题，末尾那句交代进度。
        head = next((turn for turn in turns if turn["role"] == "user"), turns[0])
        picked = [head] + turns[-2:]
    seen: set[str] = set()
    lines: list[str] = []
    for turn in picked:
        key = turn["turn_id"] or f"{turn['role']}:{turn['created_at']}"
        if key in seen:
            continue
        seen.add(key)
        who = "用户" if turn["role"] == "user" else "你"
        lines.append(f"{who}：{_clip(turn['text'])}")
    if not lines:
        return "", "mixed", ""
    anchor = next((turn for turn in picked if turn["turn_id"]), picked[0])
    return anchor["turn_id"], anchor["role"], "\n".join(lines)


def search_threads(
    root: Path | str,
    query: str,
    k: int = 3,
    *,
    current_thread_id: str | None = None,
    now: float | None = None,
) -> list[dict]:
    """在本语音账本里找候选段；返回结构与主智能体历史命中兼容（多 channel 标记）。

    两种依据：提问里明说的时间窗，或查询与轮次正文的字符重叠。两者都没有命中时
    退回到「最近的几段」——用户问「我们聊过啥」时，最近这段就是答案，说"没找到"
    反而不对。
    """
    grouped = scan_threads(root)
    if not grouped:
        return []
    moment = time.time() if now is None else float(now)
    window = time_window(query, moment)
    grams = _content_grams(query)

    def build(thread_id: str, turns: list[dict], match: str) -> dict:
        anchor_id, role, snippet = _snippet(turns, grams, bool(window))
        last = turns[-1]["created_at"]
        return {
            "conversation_id": thread_id,
            "start_message_id": anchor_id,
            "channel": "robot_voice",
            "channel_label": "你（小T）与用户的语音对话",
            "owner": "robot",
            "project_id": None,
            "title": thread_title(turns),
            "created_at": int(turns[0]["created_at"] * 1000),
            "started_at": _at_text(turns[0]["created_at"]),
            "last_at": _at_text(last),
            "speaker": role,
            "turns": len(turns),
            "text": snippet,
            "match": match,
            "is_current": bool(current_thread_id) and thread_id == current_thread_id,
        }

    ranked: list[tuple[float, dict]] = []
    for thread_id, turns in grouped.items():
        if window is not None:
            inside = [turn for turn in turns if window[0] <= turn["created_at"] < window[1]]
            if not inside:
                continue
            # 时间窗命中后，内容词只用于排序（同一天可能聊过好几段）。
            cover = 0.0
            if grams:
                own = _grams(" ".join(turn["text"] for turn in inside))
                cover = len(grams & own) / len(grams)
            ranked.append((cover, build(thread_id, inside, "time")))
            continue
        if not grams:
            continue
        own = _grams(" ".join(turn["text"] for turn in turns))
        cover = len(grams & own) / len(grams)
        if cover <= 0:
            continue
        ranked.append((cover, build(thread_id, turns, "content")))

    ranked.sort(key=lambda pair: (pair[0], pair[1]["created_at"]), reverse=True)
    limit = max(1, int(k))
    if ranked:
        return [hit for _, hit in ranked[:limit]]
    # 没时间词也没内容命中：给出最近的段，并如实标注是「最近」而非「匹配」。
    newest = sorted(grouped.items(), key=lambda pair: pair[1][-1]["created_at"], reverse=True)
    return [build(thread_id, turns, "recent") for thread_id, turns in newest[: min(limit, 3)]]


def read_thread(
    root: Path | str,
    thread_id: str,
    anchor_turn_id: str = "",
    before: int = 2,
    after: int = 3,
) -> dict | None:
    """回读某一段语音对话的窗口；段不存在返回 None。"""
    turns = scan_threads(root).get(thread_id)
    if not turns:
        return None
    before = max(0, min(int(before), 20))
    after = max(0, min(int(after), 40))
    start = None
    missing = False
    if anchor_turn_id:
        for index, turn in enumerate(turns):
            if turn["turn_id"] == anchor_turn_id:
                start = max(0, index - before)
                break
    if start is None:
        # 锚点没对上（模型传错或该轮已被清理）时，退到该段末尾的窗口并把这件事
        # 标出来，而不是让整次回读失败——用户要的是内容，不是错误码。
        missing = bool(anchor_turn_id)
        start = max(0, len(turns) - (before + 1 + after))
    window = turns[start : start + before + 1 + after]
    return {
        "scope": "voice_session",
        "channel": "robot_voice",
        "channel_label": "你（小T）与用户的语音对话",
        "conversation_id": thread_id,
        "title": thread_title(turns),
        "messages": [
            {
                "role": turn["role"],
                "message_id": turn["turn_id"],
                "content": _clip(turn["text"], 600),
                "at": _at_text(turn["created_at"]),
            }
            for turn in window
        ],
        "windowed": True,
        "start": start,
        "total_visible": len(turns),
        "anchor_missing": missing,
    }
