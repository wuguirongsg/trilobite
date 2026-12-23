// Fixed renderer program: run the caller's script and hand back its completion
// value. `A` is injected (base64 JSON) by the browser process and carries
// { script: string, max_chars: number }.
//
// The script travels as data all the way to here; the one place it becomes code
// is the `eval` call below, which is the entire point of this action. Everything
// around it is unchanged: the size bounds, the handover gate and privacy mode all
// live in the browser process, so this action rides the same page-op funnel as
// click/read and cannot be reached while the user is operating the page.
//
// It fails loudly rather than silently: a page whose CSP forbids `unsafe-eval`
// (or a script that throws) comes back as ok:false with the reason, never as an
// empty success.
(() => {
  const a = A || {};
  const script = String(a.script || '');
  const cap = Math.min(Math.max((a.max_chars | 0) || 4000, 1), 20000);
  let value;
  try {
    // Indirect eval: the script runs in global scope, the way a console would,
    // so `document` / `location` / page globals are all in reach.
    value = (0, eval)(script);
  } catch (error) {
    // The far end caps a failure message at 200 bytes, so the reason is clipped
    // here: a long, stack-shaped message would otherwise be dropped and the caller
    // would only learn "unrecognised result" without ever seeing why.
    const detail = String(
      (error && (error.name ? error.name + ': ' + error.message : error)) || error
    ).slice(0, 48);
    return JSON.stringify({ ok: false, message: '脚本执行出错：' + detail });
  }
  if (value && typeof value.then === 'function') {
    return JSON.stringify({
      ok: false,
      message: '脚本返回了 Promise；eval 只同步取值，请在脚本里自行等待后再返回。',
    });
  }
  let text;
  try {
    text = typeof value === 'string' ? value : JSON.stringify(value);
  } catch (error) {
    text = String(value);
  }
  if (text === undefined) text = 'undefined';
  const full = String(text);
  const clipped = full.slice(0, cap);
  return JSON.stringify({
    ok: true,
    text: clipped,
    chars: full.length,
    truncated: full.length > clipped.length,
  });
})()
