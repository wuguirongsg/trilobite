/**
 * 复数插值：支持 ICU MessageFormat 的 plural 子集，零依赖。
 *
 * 语法：{count, plural, one {...} other {...}}
 *   - 分支键取 Intl.PluralRules 的类别：zero / one / two / few / many / other
 *   - 分支内 `#` 替换为该计数的原始显示值（保留调用方已做好的千分位格式）
 *   - 分支内仍可写 {{var}} 引用其他变量，也可嵌套 plural
 *   - 缺分支时回退 other；连 other 都没有就返回空串（不猜 one，避免给出错误语法）
 *
 * 兼容原有 {{var}} 插值：没有 plural 结构的模板走原路径，行为完全不变。
 * 中文/日文等无复数形态的语言可以继续用 {{count}} 写法，不需要改。
 */

export type Vars = Record<string, string | number>;

const PLURAL_CATEGORIES = ["zero", "one", "two", "few", "many", "other"] as const;
type Category = (typeof PLURAL_CATEGORIES)[number];

/** Intl.PluralRules 构造有开销，按 locale 缓存。 */
const rulesCache = new Map<string, Intl.PluralRules>();

function pluralRules(locale: string): Intl.PluralRules {
  let rules = rulesCache.get(locale);
  if (!rules) {
    rules = new Intl.PluralRules(locale);
    rulesCache.set(locale, rules);
  }
  return rules;
}

/**
 * 把计数解析成数字用于挑分支。
 * 调用方常传已格式化的字符串（如 "1,234"），这里剥掉千分位再解析；
 * 解析不出来返回 null，由调用方回退 other 分支。
 */
function toCount(raw: string | number | undefined): number | null {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  if (raw === undefined) return null;
  const cleaned = String(raw).replace(/[^\d.eE+-]/g, "");
  if (!cleaned) return null;
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function skipWs(src: string, i: number): number {
  while (i < src.length && /\s/.test(src[i])) i++;
  return i;
}

interface PluralNode {
  /** 结构结束处的下标（右花括号之后）。 */
  end: number;
  varName: string;
  branches: Partial<Record<Category, string>>;
}

/**
 * 尝试把 src[at] 起的 "{var, plural, ...}" 解析成节点。
 * 不是 plural 结构、或括号不闭合时返回 null，由调用方按普通字符处理。
 */
function parsePluralAt(src: string, at: number): PluralNode | null {
  if (src[at] !== "{" || src[at + 1] === "{") return null;
  const head = /^\{(\w+),\s*plural\s*,/i.exec(src.slice(at));
  if (!head) return null;
  const varName = head[1];
  let i = at + head[0].length;
  const branches: Partial<Record<Category, string>> = {};
  for (;;) {
    i = skipWs(src, i);
    if (i >= src.length) return null;
    if (src[i] === "}") return { end: i + 1, varName, branches };
    const key = /^(zero|one|two|few|many|other)\s*\{/i.exec(src.slice(i));
    if (!key) return null;
    i += key[0].length;
    // 平衡扫描分支体，兼容分支内的 {{var}} 与嵌套 plural
    const start = i;
    let depth = 1;
    while (i < src.length && depth > 0) {
      if (src[i] === "{") depth++;
      else if (src[i] === "}") depth--;
      i++;
    }
    if (depth !== 0) return null;
    branches[key[1].toLowerCase() as Category] = src.slice(start, i - 1);
  }
}

/** 展开模板里的所有 plural 结构；非 plural 部分原样保留。 */
function expandPlurals(src: string, vars: Vars | undefined, locale: string): string {
  let out = "";
  let i = 0;
  while (i < src.length) {
    if (src[i] === "{" && src[i + 1] !== "{") {
      const node = parsePluralAt(src, i);
      if (node) {
        const raw = vars?.[node.varName];
        const count = toCount(raw);
        const category =
          count === null ? "other" : (pluralRules(locale).select(count) as Category);
        const branch = node.branches[category] ?? node.branches.other ?? "";
        const display = raw === undefined ? "" : String(raw);
        // 先展开分支内可能嵌套的 plural，再替换 #；用函数形式避免 $ 被当成替换模式
        out += expandPlurals(branch, vars, locale).replace(/#/g, () => display);
        i = node.end;
        continue;
      }
    }
    if (src[i] === "{" && src[i + 1] === "{") {
      // 普通 {{var}}，留给后续 applyVars
      out += "{{";
      i += 2;
      continue;
    }
    out += src[i];
    i++;
  }
  return out;
}

/** 替换 {{var}}；未提供的变量保持原样，便于暴露漏传。 */
function applyVars(template: string, vars: Vars | undefined): string {
  if (!vars) return template;
  return template.replace(/\{\{(\w+)\}\}/g, (whole, k: string) =>
    vars[k] !== undefined ? String(vars[k]) : whole
  );
}

/**
 * 渲染一条文案。
 *
 * @param template 语言包里的原始模板
 * @param vars     插值变量
 * @param locale   用于挑复数类别的语言（BCP 47，如 "ru-RU"）
 */
export function interpolate(template: string, vars: Vars | undefined, locale: string): string {
  // 快速路径：绝大多数文案没有 plural，直接走原替换，行为与改造前逐字节一致
  const expanded = template.includes("plural")
    ? expandPlurals(template, vars, locale)
    : template;
  return applyVars(expanded, vars);
}

/** 供测试与 DEV 校验使用：判断模板是否是可解析的 plural 结构。 */
export function isPluralTemplate(template: string): boolean {
  if (!template.includes("plural")) return false;
  for (let i = 0; i < template.length; i++) {
    if (template[i] === "{" && parsePluralAt(template, i)) return true;
  }
  return false;
}
