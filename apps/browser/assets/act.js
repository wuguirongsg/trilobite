// Fixed renderer program: execute exactly one whitelisted action against an
// element reference produced by inventory.js. `A` is injected (base64 JSON) by
// the host; only click/type/scroll reach this code.
(() => {
  const a = A;
  const els = window.__tlbEls;
  if (!Array.isArray(els)) return JSON.stringify({ ok: false, message: '页面元素已失效，请重新感知。' });
  if (a.type === 'scroll') {
    scrollBy(0, a.dy | 0);
    return JSON.stringify({ ok: true, note: '已滚动 ' + (a.dy | 0) + 'px' });
  }
  const el = els[(a.ref | 0) - 1];
  if (!el || !el.isConnected) return JSON.stringify({ ok: false, message: '元素已失效，请重新感知。' });
  if (a.type === 'click') {
    el.scrollIntoView({ block: 'center' });
    el.click();
    return JSON.stringify({ ok: true, note: '已点击' });
  }
  if (a.type === 'type') {
    if (!/^(INPUT|TEXTAREA)$/.test(el.tagName)) return JSON.stringify({ ok: false, message: '该元素不可输入。' });
    const raw = String(a.text || '');
    const submit = raw.endsWith('\n');
    const value = submit ? raw.slice(0, -1) : raw;
    el.scrollIntoView({ block: 'center' });
    el.focus();
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(el, value); else el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    if (submit) {
      for (const type of ['keydown', 'keypress', 'keyup']) {
        el.dispatchEvent(new KeyboardEvent(type, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
      }
    }
    return JSON.stringify({ ok: true, note: submit ? '已输入并回车' : '已输入' });
  }
  return JSON.stringify({ ok: false, message: '不支持的动作。' });
})()
