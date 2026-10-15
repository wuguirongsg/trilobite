// Fixed renderer program: hand back a bounded excerpt of the page's visible
// text. `A` is injected (base64 JSON) by the browser process and carries
// { selector?: string, max_chars: number } — never a script. The cap is applied
// again here so a hostile page cannot inflate the reply, and blank runs are
// collapsed so a sparse order page does not spend the budget on whitespace.
(() => {
  const a = A || {};
  const cap = Math.min(Math.max((a.max_chars | 0) || 4000, 1), 20000);
  let root = document.body;
  if (a.selector) {
    root = document.querySelector(a.selector);
    if (!root) return JSON.stringify({ ok: false, message: '没有匹配该选择器的元素。' });
  }
  if (!root) return JSON.stringify({ ok: false, message: '当前页面没有可读取的内容。' });
  const raw = String(root.innerText || '')
    .replace(/\u00a0/g, ' ')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  const text = raw.slice(0, cap);
  return JSON.stringify({
    ok: true,
    text: text,
    chars: raw.length,
    truncated: raw.length > text.length,
  });
})()
