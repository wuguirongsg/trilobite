"""豆包 2.0 音色目录：设置页「音色」下拉的候选清单（REQ-313）。

数据来源：火山引擎「豆包语音合成模型 2.0 音色列表」
https://www.volcengine.com/docs/6561/1257544 —— voice_type 与「语种/方言」列逐条对照抄录。

收录范围只限 ``*_uranus_bigtts``，即当前 ``tts_resource_id = seed-tts-2.0`` 直接支持的
系列。下面这些系列需要别的 resource id，不进候选，但用户仍可手填（后端与 Host 都不做
白名单校验）：

- ``ICL_*_tob``：声音复刻 / 客服与角色音色
- ``*_jupiter_bigtts``：S2S-Omni；``saturn_*_tob``：SC 2.0
- ``*_moon_bigtts`` / ``*_mars_bigtts``：1.0 音色

清单是精选而非全量：中文取通用 / 客服 / 有声阅读 / 角色里适合长对话的，外语按语种各取
数个。官方表里还有一百多个客服与短视频配音音色，对陪伴型语音助手的意义有限，列出来
只会把「未开通」的失败前移到选择这一步。
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_SPEAKER = "zh_female_vv_uranus_bigtts"

# 本项目用真实凭据实测过「能出声」的音色。依据是 speech_lang 里的实测结论
# （_SPEAKER_LANGUAGES / _LANGUAGE_SPEAKERS 的注释记录了各音色的验证情况）。
# 官方表的「语种」列只是声明，不等于该资源下可用：Vivi 声明含日文，实测在
# seed-tts-2.0 下返回 200 却无音频帧。所以这里只认实测过的，其余一律标未验证。
_VERIFIED = frozenset({
    "zh_female_vv_uranus_bigtts",
    "zh_female_yingyujiaoxue_uranus_bigtts",
    "ja_female_bv522_uranus_bigtts",
    "ru_female_sophie_uranus_bigtts",
    "ko_female_bv546_uranus_bigtts",
})


@dataclass(frozen=True)
class Speaker:
    voice_type: str
    name: str
    language: str

# 语种码：前端按界面语言翻译显示，也是「试听句该说哪种语言」的判据。码集合封闭在
# 这里，加新语种时前端要同步加一条 settings.voice.speaker_lang_<code>。
LANGUAGE_CODES: dict[str, tuple[str, ...]] = {
    "中文": ("zh",),
    "英语": ("en_us",),
    "美式英语": ("en_us",),
    "英式英语": ("en_gb",),
    "日语": ("ja",),
    "韩语": ("ko",),
    "俄语": ("ru",),
    "西班牙语": ("es",),
    "墨西哥西语": ("es_mx",),
    "法语": ("fr",),
    "德语": ("de",),
    "巴西葡萄牙语": ("pt_br",),
    "意大利语": ("it",),
    "印尼语": ("id",),
    "马来语": ("ms",),
    "泰语": ("th",),
    "越南语": ("vi",),
    "菲律宾语": ("fil",),
    "阿拉伯语": ("ar",),
}


def language_codes(language: str) -> tuple[str, ...]:
    """把音色的中文标签翻成语种码；「中文·英语」这类双语标签返回多个码。"""
    codes: list[str] = []
    for part in (language or "").split("·"):
        codes.extend(LANGUAGE_CODES.get(part.strip(), ()))
    return tuple(dict.fromkeys(codes))


# 分组顺序即界面顺序：已实测的排最前（用户先看到「选了就能出声」的那批）。
_ZH: tuple[Speaker, ...] = (
    Speaker("zh_female_vv_uranus_bigtts", "Vivi 2.0", "中文"),
    Speaker("zh_female_yingyujiaoxue_uranus_bigtts", "Tina老师 2.0", "中文·英语"),
    Speaker("zh_female_xiaohe_uranus_bigtts", "小何 2.0", "中文"),
    Speaker("zh_female_tuanzi_uranus_bigtts", "团子 2.0", "中文"),
    Speaker("zh_female_sophie_uranus_bigtts", "魅力苏菲 2.0", "中文"),
    Speaker("zh_female_qingxinnvsheng_uranus_bigtts", "清新女声 2.0", "中文"),
    Speaker("zh_female_zhixingnv_uranus_bigtts", "知性女声 2.0", "中文"),
    Speaker("zh_female_wenroushunv_uranus_bigtts", "温柔淑女 2.0", "中文"),
    Speaker("zh_female_wenrouxiaoya_uranus_bigtts", "温柔小雅 2.0", "中文"),
    Speaker("zh_female_kefunvsheng_uranus_bigtts", "暖阳女声 2.0", "中文"),
    Speaker("zh_female_tiexinnvsheng_uranus_bigtts", "贴心女声 2.0", "中文"),
    Speaker("zh_female_kailangjiejie_uranus_bigtts", "开朗姐姐 2.0", "中文"),
    Speaker("zh_female_cancan_uranus_bigtts", "知性灿灿 2.0", "中文"),
    Speaker("zh_female_shuangkuaisisi_uranus_bigtts", "爽快思思 2.0", "中文"),
    Speaker("zh_female_tianmeitaozi_uranus_bigtts", "甜美桃子 2.0", "中文"),
    Speaker("zh_female_gaolengyujie_uranus_bigtts", "高冷御姐 2.0", "中文"),
    Speaker("zh_male_m191_uranus_bigtts", "云舟 2.0", "中文"),
    Speaker("zh_male_taocheng_uranus_bigtts", "小天 2.0", "中文"),
    Speaker("zh_male_ruyaqingnian_uranus_bigtts", "儒雅青年 2.0", "中文"),
    Speaker("zh_male_yangguangqingnian_uranus_bigtts", "阳光青年 2.0", "中文"),
    Speaker("zh_male_qingshuangnanda_uranus_bigtts", "清爽男大 2.0", "中文"),
    Speaker("zh_male_wennuanahu_uranus_bigtts", "温暖阿虎 2.0", "中文"),
    Speaker("zh_male_youyoujunzi_uranus_bigtts", "悠悠君子 2.0", "中文"),
    Speaker("zh_male_shenyeboke_uranus_bigtts", "深夜播客 2.0", "中文"),
    Speaker("zh_male_qingcang_uranus_bigtts", "擎苍 2.0", "中文"),
    Speaker("zh_male_naiqimengwa_uranus_bigtts", "奶气萌娃 2.0", "中文"),
)

_FOREIGN: tuple[Speaker, ...] = (
    # 英语
    Speaker("en_male_tim_uranus_bigtts", "Tim", "美式英语"),
    Speaker("en_female_dacey_uranus_bigtts", "Dacey", "美式英语"),
    Speaker("en_female_stokie_uranus_bigtts", "Stokie", "美式英语"),
    Speaker("en_female_jenny_uranus_bigtts", "Jenny", "美式英语"),
    Speaker("en_male_david_uranus_bigtts", "David", "美式英语"),
    Speaker("en_female_hayley_uranus_bigtts", "Hayley", "美式英语"),
    Speaker("en_male_marcus_uranus_bigtts", "Marcus", "美式英语"),
    Speaker("en_male_russell_uranus_bigtts", "Russell", "英式英语"),
    Speaker("en_female_authoritative-british_uranus_bigtts", "Charlotte", "英式英语"),
    # 日语（Hana 已实测，见 _VERIFIED）
    Speaker("ja_female_bv522_uranus_bigtts", "Hana", "日语"),
    Speaker("ja_female_bv024_uranus_bigtts", "Bonnie", "日语"),
    Speaker("ja_female_bv520_uranus_bigtts", "Poppy", "日语"),
    Speaker("ja_female_shirou_uranus_bigtts", "Shirou", "日语"),
    Speaker("ja_male_bv524_uranus_bigtts", "Ken", "日语"),
    # 韩语（Momo 已实测）
    Speaker("ko_female_bv546_uranus_bigtts", "Momo", "韩语"),
    Speaker("ko_male_bv545_uranus_bigtts", "Jay", "韩语"),
    Speaker("ko_male_m03_uranus_bigtts", "Minho", "韩语"),
    # 俄语（Ksenia 已实测）
    Speaker("ru_female_sophie_uranus_bigtts", "Ksenia", "俄语"),
    Speaker("ru_female_af07_uranus_bigtts", "Amelia", "俄语"),
    Speaker("ru_male_pavel_uranus_bigtts", "Pavel", "俄语"),
    Speaker("ru_male_vlad_uranus_bigtts", "Silas", "俄语"),
    # 西班牙语 / 墨西哥西语
    Speaker("es_female_bv084_uranus_bigtts", "Gracie", "西班牙语"),
    Speaker("es_female_romina_uranus_bigtts", "Romina", "西班牙语"),
    Speaker("es_male_dani_uranus_bigtts", "Dani", "西班牙语"),
    Speaker("mx_female_bv065_uranus_bigtts", "Irene", "墨西哥西语"),
    Speaker("mx_male_bv165dialogue_uranus_bigtts", "Diego", "墨西哥西语"),
    # 法语
    Speaker("fr_female_fr_bv078_uranus_bigtts", "Simone", "法语"),
    Speaker("fr_female_fr_f47_uranus_bigtts", "Camille", "法语"),
    Speaker("fr_male_fr_m29_uranus_bigtts", "Maurice", "法语"),
    # 德语
    Speaker("de_female_bv081_uranus_bigtts", "Stella", "德语"),
    Speaker("de_male_sven_uranus_bigtts", "Sven", "德语"),
    # 葡萄牙语
    Speaker("pt_female_bv173_uranus_bigtts", "Diana", "巴西葡萄牙语"),
    Speaker("pt_male_bv172_uranus_bigtts", "Sam", "巴西葡萄牙语"),
    # 意大利语
    Speaker("it_male_enzo_uranus_bigtts", "Enzo", "意大利语"),
    Speaker("it_male_luca_uranus_bigtts", "Luca", "意大利语"),
    # 印尼语 / 马来语 / 泰语 / 越南语 / 菲律宾语 / 阿拉伯语
    Speaker("id_female_cesna_uranus_bigtts", "Cesna", "印尼语"),
    Speaker("id_male_ikbal_uranus_bigtts", "Ikbal", "印尼语"),
    Speaker("ms_male_hazeem_uranus_bigtts", "Hazeem", "马来语"),
    Speaker("ms_female_qis_uranus_bigtts", "Qis", "马来语"),
    Speaker("th_male_angpao_uranus_bigtts", "Angpao", "泰语"),
    Speaker("th_female_elle_uranus_bigtts", "Elle", "泰语"),
    Speaker("vi_female_hong_uranus_bigtts", "Hong", "越南语"),
    Speaker("vi_female_ling_uranus_bigtts", "Ling", "越南语"),
    Speaker("tl_female_annika_uranus_bigtts", "Annika", "菲律宾语"),
    Speaker("ar_female_dina_uranus_bigtts", "Dina", "阿拉伯语"),
    Speaker("ar_male_youssef_uranus_bigtts", "Youssef", "阿拉伯语"),
)

CATALOG: tuple[Speaker, ...] = _ZH + _FOREIGN


def speaker_catalog() -> list[dict]:
    """给设置页的候选清单：已实测 / 中文 / 外语三段，段内保持上面的人工排序。

    已实测的条目从语种段里提出来单独成组，避免它们在下拉里出现两次。
    """
    sections = (
        ("verified", [item for item in CATALOG if item.voice_type in _VERIFIED]),
        ("zh", [item for item in _ZH if item.voice_type not in _VERIFIED]),
        ("foreign", [item for item in _FOREIGN if item.voice_type not in _VERIFIED]),
    )
    return [
        {
            "voice_type": item.voice_type,
            "name": item.name,
            "language": item.language,
            "languages": list(language_codes(item.language)),
            "group": group,
            "verified": item.voice_type in _VERIFIED,
        }
        for group, items in sections
        for item in items
    ]
