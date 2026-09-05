export interface FontEntry {
  family: string;
  label?: string;
}

export const CANDIDATE_FONTS: FontEntry[] = [
  // ── 系统默认 ──────────────────────────────────────────
  { family: "system-ui", label: "系统字体" },

  // ── 手写 / 创意（含前端打包的内置字体）────────────────
  { family: "Ma Shan Zheng", label: "马善政" },
  { family: "Caveat" },
  { family: "ZCOOL KuaiLe", label: "站酷快乐体（内置）" },
  { family: "ZCOOL XiaoWei", label: "站酷小薇体（内置）" },
  { family: "Bradley Hand" },
  { family: "Chalkboard SE" },
  { family: "Comic Sans MS" },
  { family: "Marker Felt" },
  { family: "Ink Free" },
  { family: "Segoe Print" },
  { family: "Segoe Script" },
  { family: "Papyrus" },

  // ── 西文 衬线 ──────────────────────────────────────────
  { family: "Georgia" },
  { family: "Times New Roman" },
  { family: "Palatino" },
  { family: "Didot" },
  { family: "Baskerville" },
  { family: "Garamond" },

  // ── 西文 无衬线 ────────────────────────────────────────
  { family: "Helvetica Neue" },
  { family: "Arial" },
  { family: "Futura" },
  { family: "Gill Sans" },
  { family: "Optima" },
  { family: "Trebuchet MS" },
  { family: "Verdana" },

  // ── 等宽 ──────────────────────────────────────────────
  { family: "Menlo" },
  { family: "Monaco" },
  { family: "Courier New" },
  { family: "SF Mono" },

  // ── 苹方（PingFang）──────────────────────────────────
  { family: "PingFang SC", label: "苹方-简" },
  { family: "PingFang TC", label: "苹方-繁" },
  { family: "PingFang HK", label: "苹方-港" },

  // ── 黑体（Heiti）────────────────────────────────────
  { family: "Heiti SC", label: "黑体-简" },
  { family: "Heiti TC", label: "黑体-繁" },

  // ── 宋体（Songti）────────────────────────────────────
  { family: "Songti SC", label: "宋体-简" },
  { family: "Songti TC", label: "宋体-繁" },

  // ── 楷体（Kaiti）────────────────────────────────────
  { family: "Kaiti SC", label: "楷体-简" },
  { family: "Kaiti TC", label: "楷体-繁" },

  // ── 华文系列（ST Fonts）──────────────────────────────
  { family: "STHeiti", label: "华文黑体" },
  { family: "STFangsong", label: "华文仿宋" },
  { family: "STSong", label: "华文宋体" },
  { family: "STKaiti", label: "华文楷体" },
  { family: "STXihei", label: "华文细黑" },
  { family: "STXing", label: "华文行楷" },
  { family: "STXingkai", label: "华文行楷" },
  { family: "STLiti", label: "华文隶书" },
  { family: "STCaiyun", label: "华文彩云" },
  { family: "STHupo", label: "华文琥珀" },
  { family: "STZhongsong", label: "华文中宋" },

  // ── 冬青黑体 ──────────────────────────────────────────
  { family: "Hiragino Sans GB", label: "冬青黑体简体中文" },
  { family: "Hiragino Mincho ProN" },

  // ── Apple LiGothic / LiSung ──────────────────────────
  { family: "Apple LiGothic", label: "蘋果儷中黑" },
  { family: "Apple LiSung Light", label: "蘋果儷細宋" },
  { family: "LiHei Pro", label: "儷黑 Pro" },
  { family: "LiSong Pro", label: "儷宋 Pro" },

  // ── 標楷體 ────────────────────────────────────────────
  { family: "BiauKai", label: "標楷體" },
  { family: "DFKai-SB", label: "標楷體-繁" },

  // ── macOS 中文手写/创意字体 ───────────────────────────
  { family: "HanziPen SC", label: "翩翩体-简" },
  { family: "HanziPen TC", label: "翩翩体-繁" },
  { family: "Hannotate SC", label: "手札体-简" },
  { family: "Hannotate TC", label: "手札体-繁" },
  { family: "Xingkai SC", label: "行楷-简" },
  { family: "Xingkai TC", label: "行楷-繁" },
  { family: "Wawati SC", label: "娃娃体-简" },
  { family: "Wawati TC", label: "娃娃体-繁" },
  { family: "Weibei SC", label: "魏碑-简" },
  { family: "Weibei TC", label: "魏碑-繁" },
  { family: "Libian SC", label: "隶变-简" },
  { family: "Libian TC", label: "隶变-繁" },
  { family: "Baoli SC", label: "报隶-简" },
  { family: "Yuanti SC", label: "圆体-简" },

  // ── DynaMo / DynaFont 系列（macOS 常见第三方字体包）──
  // 兰亭黑
  { family: "蘭亭黑-简", label: "兰亭黑-简" },
  { family: "蘭亭黑-繁", label: "兰亭黑-繁" },
  { family: "LantingheiBo-ExtraLight", label: "兰亭黑 ExtraLight" },
  // 娃娃体
  { family: "娃娃体-简" },
  { family: "娃娃体-繁" },
  // 魏碑
  { family: "魏碑-简" },
  { family: "魏碑-繁" },
  // 隶变
  { family: "隶变-简" },
  { family: "隶变-繁" },
  // 手札体
  { family: "手札体-简" },
  { family: "手札体-繁" },
  // 翔翎体
  { family: "翔翎体-简" },
  { family: "翔翎体-繁" },
  // 报宋
  { family: "報宋-简", label: "报宋-简" },
  { family: "報宋-繁", label: "报宋-繁" },
  // 凌慧体
  { family: "凌慧体-简" },
  { family: "凌慧体-繁" },
  // 庆慧体
  { family: "庆慧体-简" },
  { family: "庆慧体-繁" },
  // 简宋
  { family: "简宋" },

  // ── 思源（Source Han / Noto）────────────────────────
  { family: "Source Han Sans SC", label: "思源黑体-简" },
  { family: "Source Han Sans TC", label: "思源黑体-繁" },
  { family: "Source Han Serif SC", label: "思源宋体-简" },
  { family: "Source Han Serif TC", label: "思源宋体-繁" },
  { family: "Noto Sans SC" },
  { family: "Noto Serif SC" },
  { family: "Noto Sans CJK SC" },

  // ── 方正系列 ──────────────────────────────────────────
  { family: "FZShuTi", label: "方正舒体" },
  { family: "FZYaoTi", label: "方正姚体" },
  { family: "KaiTi", label: "楷体" },
  { family: "YouYuan", label: "幼圆" },

  // ── 站酷 / 更纱 ───────────────────────────────────────
  { family: "ZCOOL QingKe HuangYou" },
  { family: "ZCOOL XiaoWei" },
  { family: "ZCOOL KuaiLe" },
  { family: "Sarasa Mono SC" },
  { family: "Sarasa Gothic SC" },
];

/** Canvas-based fallback: checks which candidates from the curated list are installed. */
export function detectInstalledFonts(candidates: FontEntry[]): string[] {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx) return candidates.map((f) => f.family);

  const TESTS = ["中文字体测试AbcXyz", "mmmmmmmmlli", "中文ABC123"];
  const BASELINE = "monospace";

  const safeCtx = ctx;
  function isInstalled(family: string): boolean {
    for (const text of TESTS) {
      safeCtx.font = `72px ${BASELINE}`;
      const base = safeCtx.measureText(text).width;
      safeCtx.font = `72px "${family}", ${BASELINE}`;
      if (safeCtx.measureText(text).width !== base) return true;
    }
    return false;
  }

  return candidates.map((f) => f.family).filter((f) => f === "system-ui" || isInstalled(f));
}

/**
 * Async: try Tauri `list_system_fonts` first (gets all installed fonts from OS).
 * Falls back to canvas detection against the curated CANDIDATE_FONTS list.
 */
const BUNDLED_FONTS = ["Ma Shan Zheng", "Caveat", "ZCOOL KuaiLe", "ZCOOL XiaoWei"] as const;

export async function loadInstalledFonts(): Promise<string[]> {
  const merge = (fonts: string[]): string[] => {
    const rest = fonts.filter((f) => f !== "system-ui" && !BUNDLED_FONTS.includes(f as typeof BUNDLED_FONTS[number]));
    return ["system-ui", ...BUNDLED_FONTS, ...rest];
  };
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const fonts = await invoke<string[]>("list_system_fonts");
    if (fonts.length > 0) {
      const sorted = [...fonts].sort((a, b) => a.localeCompare(b, "zh-Hans"));
      return merge(sorted);
    }
  } catch {
    // Not in Tauri context (web preview) or command failed — fall through to canvas
  }
  return merge(detectInstalledFonts(CANDIDATE_FONTS));
}

export function getFontLabel(family: string, candidates: FontEntry[] = CANDIDATE_FONTS): string {
  return candidates.find((f) => f.family === family)?.label ?? family;
}

/**
 * English font family name → Chinese display name mapping.
 * Covers system fonts from macOS / Windows / Linux that have well-known Chinese names.
 */
const ZH_NAME_MAP: Record<string, string> = {
  // ── 内置手写 ──────────────────────────────────────────
  "Ma Shan Zheng": "马善政",
  // ── 苹方 ──────────────────────────────────────────────
  "PingFang SC": "苹方-简",
  "PingFang TC": "苹方-繁",
  "PingFang HK": "苹方-港",
  // ── 黑体 ──────────────────────────────────────────────
  "Heiti SC": "黑体-简",
  "Heiti TC": "黑体-繁",
  // ── 宋体 ──────────────────────────────────────────────
  "Songti SC": "宋体-简",
  "Songti TC": "宋体-繁",
  // ── 楷体 ──────────────────────────────────────────────
  "Kaiti SC": "楷体-简",
  "Kaiti TC": "楷体-繁",
  // ── 华文 ──────────────────────────────────────────────
  "STHeiti": "华文黑体",
  "STFangsong": "华文仿宋",
  "STSong": "华文宋体",
  "STKaiti": "华文楷体",
  "STXihei": "华文细黑",
  "STXing": "华文行楷",
  "STLiti": "华文隶书",
  "STCaiyun": "华文彩云",
  "STHupo": "华文琥珀",
  "STZhongsong": "华文中宋",
  // ── 冬青 / Apple 系 ───────────────────────────────────
  "Hiragino Sans GB": "冬青黑体-简",
  "Hiragino Mincho ProN": "冬青明朝 ProN",
  "Apple LiGothic": "苹果儷中黑",
  "Apple LiSung Light": "苹果儷细宋",
  "LiHei Pro": "儷黑 Pro",
  "LiSong Pro": "儷宋 Pro",
  "BiauKai": "標楷體",
  "DFKai-SB": "標楷體-繁",
  // ── 凌慧体 / LingWai ──────────────────────────────────
  "LingWai SC": "凌慧体-简",
  "LingWai TC": "凌慧体-繁",
  // ── 思源 ──────────────────────────────────────────────
  "Source Han Sans SC": "思源黑体-简",
  "Source Han Sans TC": "思源黑体-繁",
  "Source Han Sans HK": "思源黑体-港",
  "Source Han Serif SC": "思源宋体-简",
  "Source Han Serif TC": "思源宋体-繁",
  "Noto Sans SC": "Noto 黑体-简",
  "Noto Serif SC": "Noto 宋体-简",
  "Noto Sans CJK SC": "Noto Sans CJK 简",
  "Noto Sans CJK TC": "Noto Sans CJK 繁",
  // ── 方正 ──────────────────────────────────────────────
  "FZShuTi": "方正舒体",
  "FZYaoTi": "方正姚体",
  // ── 站酷 ──────────────────────────────────────────────
  "ZCOOL QingKe HuangYou": "站酷庆科黄油体",
  "ZCOOL XiaoWei": "站酷小薇体",
  "ZCOOL KuaiLe": "站酷快乐体",
  // ── 更纱 ──────────────────────────────────────────────
  "Sarasa Mono SC": "更纱等宽-简",
  "Sarasa Gothic SC": "更纱黑体-简",
  // ── 兰亭黑 ────────────────────────────────────────────
  "Lantinghei SC": "兰亭黑-简",
  "Lantinghei TC": "兰亭黑-繁",
  // ── 微软雅黑 / 宋体（Windows）────────────────────────
  "Microsoft YaHei": "微软雅黑",
  "Microsoft YaHei UI": "微软雅黑 UI",
  "Microsoft JhengHei": "微软正黑体",
  "Microsoft JhengHei UI": "微软正黑体 UI",
  "SimSun": "中易宋体",
  "NSimSun": "新宋体",
  "SimHei": "中易黑体",
  "FangSong": "仿宋",
  "KaiTi": "楷体",
  "DengXian": "等线",
  // ── 文泉驿（Linux）────────────────────────────────────
  "WenQuanYi Micro Hei": "文泉驿微米黑",
  "WenQuanYi Zen Hei": "文泉驿正黑",
};

/**
 * Returns the best display name for a font family:
 * - Chinese name from ZH_NAME_MAP if available
 * - label from CANDIDATE_FONTS curated list if available
 * - falls back to the English family name
 */
export function getDisplayName(family: string): string {
  if (family === "system-ui") return "系统默认字体";
  return ZH_NAME_MAP[family] ?? getFontLabel(family);
}
