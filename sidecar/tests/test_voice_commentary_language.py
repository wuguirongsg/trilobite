"""REQ-299 旁白语言锁定：按本轮用户提问的语种写死，不被英文工具输出带跑。

b60dc589 把旁白规则从「简短中文进展」改成「跟随用户提问的语言」后，代码类任务里
工具输出、报错、测试结果全是英文，模型把这条读成「跟随最近一条上下文语言」，
同一个回合内从中文漂到英文。这些用例锁住修复后的确定性行为。
"""
from tlb_agent.voice.commentary import commentary_language_directive


def test_chinese_turn_locks_chinese_commentary():
    text = commentary_language_directive("检查语音 app 包工具与 schema 是否齐全")
    assert "中文" in text
    # 必须点明「英文工具输出不改变旁白语言」，否则模型仍会跟着测试输出漂。
    assert "工具输出" in text and "英文" in text


def test_english_turn_locks_english_commentary():
    assert "英语" in commentary_language_directive("What's the weather like today?")


def test_japanese_turn_locks_japanese_commentary():
    assert "日语" in commentary_language_directive("今日の天気を教えてください")


def test_unjudgeable_turn_adds_nothing():
    # 判不出语种时不加锁：维持「跟随用户语言」的原有行为，不硬猜一个语言。
    assert commentary_language_directive("") == ""
    assert commentary_language_directive("OK") == ""
