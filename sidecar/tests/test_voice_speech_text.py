import pytest

from tlb_agent.voice.speech_text import spoken_text


@pytest.mark.parametrize('source,expected', [
    ('**这很重要**，请注意。', '这很重要，请注意。'),
    ('***你好*** ⭐⭐⭐', '你好'),
    ('# 标题\n- 第一项\n* 第二项', '标题 第一项 第二项'),
    ('**先检查，**再继续。', '先检查，再继续。'),
    ('**结论', '结论'), ('完成**。', '完成。'),
    ('✅ 已完成 🎉👩🏽‍💻🇨🇳', '已完成'),
    ('⭐⭐⭐', ''), ('***', ''), ('———', ''),
    ('[官方说明](https://example.com/a)', '官方说明'),
    ('`file_name.py` 和 C++、C#。', 'file_name.py 和 C++、C#。'),
    ('2*3=6，20℃，3.5%，10μg。', '2乘以3=6，20℃，3.5%，10μg。'),
    ('2**3=8，3~5天。', '2的3次方=8，3到5天。'),
    ('符号叫星号。', '符号叫星号。'),
    ('_重点_ 与 **强调**', '重点 与 强调'),
    ('普通的一句话，不加装饰。', '普通的一句话，不加装饰。'),
])
def test_presentation_markup_removed_without_losing_common_prose_or_math(source, expected):
    assert spoken_text(source) == expected
    assert spoken_text(expected) == expected
