/**
 * 新建条目时的默认名（REQ-131）：与目标目录已有条目重名时按 `name 2.ext` 递增。
 *
 * 逐字面量比较即可 —— 文件树拿到的就是目录里的真实名字；后端 `exists`
 * 校验作为兜底，两者都拒绝静默覆盖。
 */
export function nextEntryName(existing: Iterable<string>, base: string): string {
  const taken = new Set(existing);
  if (!taken.has(base)) return base;
  const dot = base.lastIndexOf(".");
  const stem = dot > 0 ? base.slice(0, dot) : base;
  const ext = dot > 0 ? base.slice(dot) : "";
  for (let n = 2; n < 100; n += 1) {
    const candidate = `${stem} ${n}${ext}`;
    if (!taken.has(candidate)) return candidate;
  }
  return base;
}
