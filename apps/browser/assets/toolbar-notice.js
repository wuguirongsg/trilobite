function (encoded) {
  const decode = value => new TextDecoder().decode(Uint8Array.from(atob(value), c => c.charCodeAt(0)));
  const bar = document.querySelector('.tabsbar');
  if (!bar) return;
  let notice = bar.querySelector('.notice');
  if (!notice) {
    notice = document.createElement('div');
    notice.className = 'notice';
    notice.setAttribute('role', 'status');
    bar.appendChild(notice);
  }
  notice.textContent = decode(encoded);
  notice.hidden = false;
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => { notice.hidden = true; }, 4000);
}
