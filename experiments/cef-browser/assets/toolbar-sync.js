function syncToolbar(addressEncoded, back, forward, tabsEncoded, tabsFull, bookmarksEncoded, panelOpen, saved) {
  const decode = value => new TextDecoder().decode(Uint8Array.from(atob(value), c => c.charCodeAt(0)));
  // Site marks. A tab may announce its own icon; otherwise the origin's
  // conventional /favicon.ico is asked for. Only displayable image schemes are
  // accepted — the URL comes from page markup — and an empty answer means the
  // lettered placeholder is drawn instead, so a tile is never blank.
  const isImageUrl = value => {
    try {
      const parsed = new URL(value);
      if (parsed.protocol === 'https:' || parsed.protocol === 'http:') return true;
      return parsed.protocol === 'data:' && value.slice(0, 11).toLowerCase() === 'data:image/';
    } catch { return false; }
  };
  const iconFor = (url, icon) => {
    if (icon && isImageUrl(icon)) return icon;
    try {
      const parsed = new URL(url);
      if (parsed.protocol === 'https:' || parsed.protocol === 'http:') return parsed.origin + '/favicon.ico';
    } catch {}
    return '';
  };
  const initialOf = url => {
    let host = '';
    try { host = new URL(url).host; } catch { return 'T'; }
    if (!host) return 'T';
    const match = host.replace(/^www\./, '').match(/[a-z0-9\u4e00-\u9fff]/i);
    return match ? match[0].toUpperCase() : 'T';
  };
  const badgeNode = (url, badgeClass) => {
    const mark = document.createElement('span');
    mark.className = badgeClass;
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = initialOf(url);
    return mark;
  };
  // A favicon that already failed stays failed for the life of this document.
  // Without this, every re-render asked again and the letter only appeared a
  // beat after the empty frame — which reads as flicker when switching tabs.
  const deadIcons = () => {
    if (!window.__tbDeadIcons) window.__tbDeadIcons = Object.create(null);
    return window.__tbDeadIcons;
  };
  const iconKey = (url, icon) => {
    const src = iconFor(url, icon);
    return src ? src + (deadIcons()[src] ? '|letter' : '|image') : '|none';
  };
  const iconNode = (url, icon, iconClass, badgeClass) => {
    const src = iconFor(url, icon);
    if (!src || deadIcons()[src]) return badgeNode(url, badgeClass);
    const image = document.createElement('img');
    image.className = iconClass;
    image.alt = '';
    image.setAttribute('referrerpolicy', 'no-referrer');
    image.src = src;
    // A missing or blocked icon falls back in place; the strip keeps its shape.
    image.addEventListener('error', () => {
      deadIcons()[src] = true;
      image.replaceWith(badgeNode(url, badgeClass));
    });
    return image;
  };
  // The strip still shows at 40px while the address row is collapsed, so this is
  // where a refused "new tab" has to be explained.
  const newTab = document.querySelector('.newtab');
  if (newTab) {
    const full = Boolean(tabsFull);
    newTab.classList.toggle('full', full);
    newTab.title = full ? '标签已达上限，请先关闭一个' : '新建标签';
  }
  const address = document.getElementById('address');
  if (address) {
    address.dataset.current = decode(addressEncoded);
    if (document.activeElement !== address) address.value = address.dataset.current;
    const go = document.getElementById('go');
    if (go) {
      const refresh = () => { go.hidden = !address.value.trim() || address.value === address.dataset.current; };
      if (!address.dataset.bound) {
        address.addEventListener('input', refresh);
        address.addEventListener('keydown', event => {
          if (event.key === 'Escape') { address.value = address.dataset.current; refresh(); }
        });
        address.dataset.bound = 'true';
      }
      refresh();
    }
  }
  document.getElementById('back').disabled = !back;
  document.getElementById('forward').disabled = !forward;

  // Star: filled means "this page is already saved". The click is a plain form
  // submit, so no page-reachable bridge is introduced.
  const star = document.getElementById('bookmark-star');
  if (star) {
    const on = Boolean(saved);
    star.textContent = on ? '★' : '☆';
    star.classList.toggle('on', on);
    star.setAttribute('aria-pressed', on ? 'true' : 'false');
    star.setAttribute('aria-label', on ? '移出收藏夹' : '加入收藏夹');
    star.title = on ? '已收藏，点击移出' : '加入收藏夹';
  }
  const library = document.getElementById('bookmark-library');
  if (library) library.setAttribute('aria-expanded', panelOpen ? 'true' : 'false');

  const panel = document.getElementById('bookmark-panel');
  if (panel) {
    panel.hidden = !panelOpen;
    if (panelOpen) {
      const raw = decode(bookmarksEncoded) || '[]';
      const list = document.getElementById('bookmark-items');
      const empty = document.getElementById('bookmark-empty');
      if (list && list.dataset.sig !== raw) {
        let marks = [];
        try { marks = JSON.parse(raw); } catch { marks = []; }
        list.replaceChildren(...marks.map(mark => {
          const tile = document.createElement('div');
          tile.className = 'panel-item';
          const open = document.createElement('form');
          open.method = 'get';
          open.action = 'https://trilobite-chrome.invalid/bookmark/open/' + mark.id;
          const button = document.createElement('button');
          button.type = 'submit';
          button.className = 'panel-tile';
          button.title = mark.url;
          const top = document.createElement('span');
          top.className = 'tile-top';
          const title = document.createElement('span');
          title.className = 'tile-title';
          title.textContent = mark.title || mark.url;
          top.append(iconNode(mark.url, mark.icon, 'tile-icon', 'tile-badge'), title);
          const host = document.createElement('span');
          host.className = 'tile-host';
          try { host.textContent = new URL(mark.url).host; } catch { host.textContent = ''; }
          button.append(top, host);
          open.appendChild(button);
          tile.appendChild(open);
          return tile;
        }));
        list.dataset.sig = raw;
        if (empty) empty.hidden = marks.length > 0;
      }
    }
  }

  const strip = document.getElementById('tabs');
  if (!strip) return;
  const payload = decode(tabsEncoded);
  if (strip.dataset.sig === payload) return;
  strip.dataset.sig = payload;

  // Tabs are patched, never re-created wholesale: a title arriving, an icon
  // being resolved or a switch used to rebuild every label, which re-requested
  // every favicon and made the lettered fallback blink one frame later.
  const tabTitle = tab => tab.title || (tab.url.startsWith('data:') ? '新标签' : tab.url) || '新标签';
  const createTab = tab => {
    const box = document.createElement('div');
    box.className = 'tab' + (tab.active ? ' active' : '');
    box.dataset.tabId = String(tab.id);
    const label = document.createElement('form');
    label.method = 'get';
    label.action = 'https://trilobite-chrome.invalid/tab/activate/' + tab.id;
    label.dataset.icon = iconKey(tab.url, tab.icon);
    const button = document.createElement('button');
    button.type = 'submit';
    button.className = 'label';
    button.textContent = tabTitle(tab);
    button.title = tab.url.startsWith('data:') ? button.textContent : tab.url;
    if (tab.active) button.setAttribute('aria-current', 'page');
    label.append(iconNode(tab.url, tab.icon, 'icon', 'badge'), button);
    const close = document.createElement('form');
    close.method = 'get';
    close.action = 'https://trilobite-chrome.invalid/tab/close/' + tab.id;
    const cross = document.createElement('button');
    cross.type = 'submit';
    cross.className = 'close';
    cross.setAttribute('aria-label', '关闭标签：' + button.textContent);
    // Same 18px stroke icon family as the static toolbar controls.
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'm6 6 12 12M18 6 6 18');
    svg.appendChild(path);
    cross.appendChild(svg);
    close.appendChild(cross);
    box.append(label, close);
    return box;
  };
  const patchTab = (box, tab) => {
    const label = box.children[0];
    const button = label.children[1];
    const title = tabTitle(tab);
    if (button.textContent !== title) {
      button.textContent = title;
      box.children[1].children[0].setAttribute('aria-label', '关闭标签：' + title);
    }
    const hint = tab.url.startsWith('data:') ? title : tab.url;
    if (button.title !== hint) button.title = hint;
    const className = 'tab' + (tab.active ? ' active' : '');
    if (box.className !== className) box.className = className;
    if (tab.active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
    // Only a changed icon source swaps the mark; a switch or a re-title keeps
    // the existing image, so nothing is fetched or repainted again.
    const key = iconKey(tab.url, tab.icon);
    if (label.dataset.icon !== key) {
      label.dataset.icon = key;
      label.children[0].replaceWith(iconNode(tab.url, tab.icon, 'icon', 'badge'));
    }
  };
  let row = strip.children[0] && strip.children[0].className === 'row' ? strip.children[0] : null;
  if (!row) {
    row = document.createElement('div');
    row.className = 'row';
    strip.replaceChildren(row);
  }
  const live = new Map();
  for (const node of [...row.children]) live.set(node.dataset.tabId, node);
  const ordered = [];
  let active;
  for (const tab of JSON.parse(payload)) {
    const id = String(tab.id);
    const node = live.get(id) || createTab(tab);
    live.delete(id);
    patchTab(node, tab);
    ordered.push(node);
    if (tab.active) active = node;
  }
  const unchanged = ordered.length === row.children.length &&
    ordered.every((node, index) => row.children[index] === node);
  if (!unchanged) row.replaceChildren(...ordered);
  active?.scrollIntoView({block: 'nearest', inline: 'nearest'});
}
