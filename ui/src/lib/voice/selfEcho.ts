/**
 * 判一段识别文本是不是「机器人自己刚说过的话」。
 *
 * 外放时播报声会被麦克风采回来，ASR 转写后与原文只差音近字（little pause → Little port）。
 * 这里不用编辑距离：音近改写会把它压到 0.6 以下，和「用户随口插话」拉不开差距。
 * 改用「识别文本有多大比例能被原文按顺序覆盖」——自拾取是原文的近似片段，覆盖率天然很高；
 * 用户真实插话与原文几乎不共享字符，覆盖率很低。
 */

/**
 * @param heard 机器人这一轮播报过的原文（可以是一整段）
 * @param recognized ASR 回来的识别文本
 */
export function looksLikeOwnSpeech(heard: string, recognized: string): boolean {
  const pattern = normalize(heard);
  const probe = normalize(recognized);
  if (pattern.length < 2 || probe.length < 2) return false;
  // 识别文本明显长过播报原文时，大概率是用户说了更多内容，不该按自拾取丢掉。
  if (probe.length > pattern.length * 1.5) return false;
  return lcsLength(probe, pattern) / probe.length >= SELF_ECHO_COVERAGE;
}

/** 覆盖率门限：实测 little pause → Little port 约 0.9，用户插话通常低于 0.5。 */
const SELF_ECHO_COVERAGE = 0.72;

/** 只留字母、数字和汉字，抹掉标点、空格与大小写差异。 */
function normalize(text: string): string {
  return text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}

/** 最长公共子序列长度；识别文本很短，滚动数组足够，不必开二维表。 */
function lcsLength(a: string, b: string): number {
  const previous = new Array<number>(b.length + 1).fill(0);
  const current = new Array<number>(b.length + 1).fill(0);
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      current[j] = a[i - 1] === b[j - 1]
        ? previous[j - 1] + 1
        : Math.max(previous[j], current[j - 1]);
    }
    for (let j = 0; j <= b.length; j += 1) previous[j] = current[j];
  }
  return previous[b.length];
}
