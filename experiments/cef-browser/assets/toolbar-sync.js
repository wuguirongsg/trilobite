function syncToolbar(addressEncoded, back, forward, tabsEncoded, tabsFull) {
  const decode = value => new TextDecoder().decode(Uint8Array.from(atob(value), c => c.charCodeAt(0)));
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
  const strip = document.getElementById('tabs');
  if (!strip) return;
  const payload = decode(tabsEncoded);
  if (strip.dataset.sig === payload) return;
  const row = document.createElement('div');
  row.className = 'row';
  let active;
  for (const tab of JSON.parse(payload)) {
    const box = document.createElement('div');
    box.className = 'tab' + (tab.active ? ' active' : '');
    box.dataset.tabId = String(tab.id);
    const label = document.createElement('form');
    label.method = 'get';
    label.action = 'https://trilobite-chrome.invalid/tab/activate/' + tab.id;
    const button = document.createElement('button');
    button.type = 'submit';
    button.className = 'label';
    button.textContent = tab.title || (tab.url.startsWith('data:') ? '新标签' : tab.url) || '新标签';
    button.title = tab.url.startsWith('data:') ? button.textContent : tab.url;
    if (tab.active) button.setAttribute('aria-current', 'page');
    label.appendChild(button);
    box.appendChild(label);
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
    box.appendChild(close);
    row.appendChild(box);
    if (tab.active) active = box;
  }
  strip.replaceChildren(row);
  strip.dataset.sig = payload;
  active?.scrollIntoView({block: 'nearest', inline: 'nearest'});
}
