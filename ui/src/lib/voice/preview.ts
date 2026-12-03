import type { I18nKey } from "../../i18n";

/**
 * 试听台词与语种标签：语言跟「音色能读什么」，不跟界面语言。
 *
 * 豆包按音色决定可读语种。拿中文台词去试听英语音色，后端会把音色换成备用/专用
 * 音色（见 speech_lang.resolve_speech_speaker），于是用户点「试听 David」听到的是
 * Tina老师——试听结论直接失真。所以这里按语种各备一句接近真实播报的台词，由音色
 * 的语种码挑语言；界面语言只决定「用哪个语种码优先」。
 *
 * 台词长度受后端 TtsRequest 的 120 字符约束，改词时别越界。
 */
const SPEECH_SCRIPTS: Record<string, string> = {
  zh: "原来是这样，我再核对一下。详细结果会放在文字里，这里只把结论说清楚。",
  en: "Okay, let me double-check that. I'll keep the details in writing and just read you the conclusion.",
  ja: "なるほど、もう一度確認しますね。詳しい結果は画面にまとめておくので、ここでは結論だけお伝えします。",
  ko: "네, 제가 다시 확인해 볼게요. 자세한 내용은 화면에 정리해 두고 여기서는 결론만 말씀드릴게요.",
  ru: "Так, сейчас перепроверю. Подробности оставлю в тексте, а здесь скажу только вывод.",
  es: "Vale, déjame comprobarlo otra vez. Los detalles quedan por escrito y aquí te digo solo la conclusión.",
  fr: "D'accord, je vérifie encore une fois. Les détails restent à l'écrit, ici je te donne juste la conclusion.",
  de: "Alles klar, ich prüfe das noch einmal. Die Details stehen im Text, hier sage ich nur das Ergebnis.",
  pt: "Certo, deixa eu conferir mais uma vez. Os detalhes ficam no texto, aqui eu digo só a conclusão.",
  it: "Va bene, ricontrollo un attimo. I dettagli restano nel testo, qui ti dico solo la conclusione.",
  id: "Baik, saya periksa sekali lagi. Detailnya saya tulis di teks, di sini saya sampaikan kesimpulannya saja.",
  ms: "Baiklah, saya semak sekali lagi. Butirannya saya tulis dalam teks, di sini saya nyatakan kesimpulannya sahaja.",
  th: "ได้ครับ ขอตรวจสอบอีกครั้งนะครับ รายละเอียดจะอยู่ในข้อความ ที่นี่ผมสรุปให้ฟังสั้น ๆ ครับ",
  vi: "Được rồi, để tôi kiểm tra lại một chút. Chi tiết tôi ghi trong văn bản, ở đây tôi chỉ nói kết luận.",
  fil: "Sige, titingnan ko ulit. Nasa teksto ang mga detalye, dito ang konklusyon lang ang sasabihin ko.",
  ar: "حسناً، سأتحقق من ذلك مرة أخرى. التفاصيل ستكون في النص، وهنا سأذكر الخلاصة فقط.",
};

/** 语种码 → 朗读语种（试听台词按它挑）。 */
const SPEECH_LANGUAGE: Record<string, string> = {
  zh: "zh", en_us: "en", en_gb: "en", ja: "ja", ko: "ko", ru: "ru", es: "es", es_mx: "es",
  fr: "fr", de: "de", pt_br: "pt", it: "it", id: "id", ms: "ms", th: "th", vi: "vi",
  fil: "fil", ar: "ar",
};

/** 界面 locale → 语种码（用于「界面语言能读时优先用它」）。 */
const UI_LOCALE_CODES: Record<string, string> = {
  "zh-CN": "zh", "zh-TW": "zh", "en-US": "en_us", "ja-JP": "ja", "ko-KR": "ko",
  "ru-RU": "ru", "es-ES": "es", "fr-FR": "fr", "de-DE": "de", "pt-BR": "pt_br",
};

/** 音色 ID 前缀 → 语种码：清单外的手填音色只能靠前缀认语种。 */
const PREFIX_CODES: Record<string, string> = {
  zh: "zh", en: "en_us", ja: "ja", ko: "ko", ru: "ru", es: "es", mx: "es_mx",
  fr: "fr", de: "de", pt: "pt_br", it: "it", id: "id", ms: "ms", th: "th",
  vi: "vi", tl: "fil", ar: "ar",
};

/** 语种码 → 界面文案键；show 在音色行与试听提示里共用这一处。 */
export const LANGUAGE_LABEL_KEYS: Record<string, I18nKey> = {
  zh: "settings.voice.speaker_lang_zh",
  en_us: "settings.voice.speaker_lang_en_us",
  en_gb: "settings.voice.speaker_lang_en_gb",
  ja: "settings.voice.speaker_lang_ja",
  ko: "settings.voice.speaker_lang_ko",
  ru: "settings.voice.speaker_lang_ru",
  es: "settings.voice.speaker_lang_es",
  es_mx: "settings.voice.speaker_lang_es_mx",
  fr: "settings.voice.speaker_lang_fr",
  de: "settings.voice.speaker_lang_de",
  pt_br: "settings.voice.speaker_lang_pt_br",
  it: "settings.voice.speaker_lang_it",
  id: "settings.voice.speaker_lang_id",
  ms: "settings.voice.speaker_lang_ms",
  th: "settings.voice.speaker_lang_th",
  vi: "settings.voice.speaker_lang_vi",
  fil: "settings.voice.speaker_lang_fil",
  ar: "settings.voice.speaker_lang_ar",
};

/** 当前音色的语种码：优先用目录给的，清单外的手填值退回按 ID 前缀推。 */
export function speakerLanguages(voiceType: string, catalog: VoiceSpeakerLike[]): string[] {
  const hit = catalog.find((item) => item.voice_type === voiceType);
  if (hit?.languages?.length) return hit.languages;
  const prefix = (voiceType || "").trim().toLowerCase().split("_")[0];
  const code = PREFIX_CODES[prefix];
  return code ? [code] : [];
}

/** 该用哪种语言试听：音色能读的语种里优先界面语言，都不匹配就用它的主语种。 */
export function previewLanguageCode(languages: string[], locale: string): string {
  const usable = languages.filter((code) => SPEECH_LANGUAGE[code] && SPEECH_SCRIPTS[SPEECH_LANGUAGE[code]]);
  const uiCode = UI_LOCALE_CODES[locale] ?? locale;
  const uiSpeech = SPEECH_LANGUAGE[uiCode] ?? locale.split("-")[0].toLowerCase();
  if (!usable.length) {
    // 语种未知（复刻音色等）：后端也不拦，用界面语言试听最不容易误会。
    return SPEECH_SCRIPTS[uiSpeech] ? uiCode : "en_us";
  }
  return usable.find((code) => SPEECH_LANGUAGE[code] === uiSpeech) ?? usable[0];
}

/** 本次试听该说的台词。 */
export function previewScript(languages: string[], locale: string): string {
  const speech = SPEECH_LANGUAGE[previewLanguageCode(languages, locale)] ?? "en";
  return SPEECH_SCRIPTS[speech] ?? SPEECH_SCRIPTS.en;
}

export interface VoiceSpeakerLike {
  voice_type: string;
  languages?: string[];
}
