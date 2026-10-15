// Fixed renderer program: bounded inventory of actionable elements. No page
// extension, no arbitrary eval. Values of inputs are never returned.
(() => {
  const visible = e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility === 'visible' && s.display !== 'none' && s.opacity !== '0';
  };
  const sensitive = /login|signin|passport|captcha|verify|challenge/i.test(location.pathname)
    || /安全验证|登录验证|身份验证|验证码/.test(document.title)
    || [...document.querySelectorAll('input[type=password]')].some(visible)
    || [...document.querySelectorAll('iframe')].some(e => visible(e) && /login|captcha|verify|passport/i.test(e.src));
  if (sensitive) return JSON.stringify({ blocked: true });
  const selector = 'a[href],button,input,textarea,select,[role=button],[role=link],[role=tab],[role=checkbox],[role=menuitem],[onclick],[contenteditable=true]';
  const name = e => (e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('placeholder') || e.innerText || e.name || '')
    .replace(/\s+/g, ' ').trim().slice(0, 120);
  const els = [...document.querySelectorAll(selector)].filter(e => {
    if (!visible(e) || e.closest('[hidden],[aria-hidden=true]')) return false;
    if (e.tagName === 'INPUT' && (e.type === 'hidden' || e.type === 'password')) return false;
    const r = e.getBoundingClientRect();
    return !(r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth);
  }).slice(0, 80);
  window.__tlbEls = els;
  const u = new URL(location.href); u.search = ''; u.hash = ''; u.username = ''; u.password = '';
  return JSON.stringify({
    blocked: false,
    url: u.protocol === 'data:' ? '本地测试页' : u.href,
    title: document.title.slice(0, 200),
    viewport: { w: Math.round(innerWidth), h: Math.round(innerHeight) },
    scroll: { y: Math.round(scrollY), height: Math.round(document.documentElement.scrollHeight), view: Math.round(innerHeight) },
    elements: els.map((e, i) => {
      const r = e.getBoundingClientRect();
      return {
        ref: i + 1,
        role: (e.getAttribute('role') || e.tagName.toLowerCase()).slice(0, 32),
        name: name(e),
        type: String(e.type || '').slice(0, 32),
        // Viewport-relative CSS pixels: the host needs these to inject native
        // input at the element's centre instead of synthesising a JS event.
        rect: { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
      };
    }),
  });
})()
