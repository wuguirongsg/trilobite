import { describe, expect, it } from "vitest";
import { previewLanguageCode, previewScript, speakerLanguages } from "./preview";

const catalog = [
  { voice_type: "zh_female_vv_uranus_bigtts", languages: ["zh"] },
  { voice_type: "en_male_david_uranus_bigtts", languages: ["en_us"] },
  { voice_type: "zh_female_yingyujiaoxue_uranus_bigtts", languages: ["zh", "en_us"] },
];

const ALL_CODES = ["zh", "en_us", "en_gb", "ja", "ko", "ru", "es", "es_mx", "fr", "de",
  "pt_br", "it", "id", "ms", "th", "vi", "fil", "ar"];
const LOCALES = ["zh-CN", "zh-TW", "en-US", "ja-JP", "ru-RU", "es-ES", "fr-FR", "de-DE", "pt-BR"];

describe("试听语种", () => {
  it("音色读不了界面语言时用音色母语", () => {
    // 中文界面试听 David：台词必须是英文——用中文会被后端换成备用音色，听到的就不是 David。
    expect(previewLanguageCode(speakerLanguages("en_male_david_uranus_bigtts", catalog), "zh-CN")).toBe("en_us");
    expect(previewScript(speakerLanguages("en_male_david_uranus_bigtts", catalog), "zh-CN"))
      .toContain("let me double-check");
  });

  it("双语音色优先界面语言", () => {
    const bilingual = speakerLanguages("zh_female_yingyujiaoxue_uranus_bigtts", catalog);
    expect(previewLanguageCode(bilingual, "en-US")).toBe("en_us");
    expect(previewLanguageCode(bilingual, "zh-CN")).toBe("zh");
  });

  it("清单外的手填音色按 ID 前缀认语种", () => {
    expect(speakerLanguages("ja_female_bv024_uranus_bigtts", [])).toEqual(["ja"]);
    expect(speakerLanguages("ICL_custom_voice", [])).toEqual([]);
  });

  it("语种未知的复刻音色退回界面语言", () => {
    expect(previewLanguageCode([], "ru-RU")).toBe("ru");
    expect(previewScript([], "ru-RU")).toMatch(/[а-я]/i);
  });

  it("每种语言组合的台词都在后端 120 字符上限内", () => {
    for (const locale of LOCALES) {
      for (const code of ALL_CODES) {
        const script = previewScript([code], locale);
        expect(script.length, `${code}@${locale}`).toBeLessThanOrEqual(120);
        expect(script.trim().length, `${code}@${locale}`).toBeGreaterThan(0);
      }
    }
  });
});
