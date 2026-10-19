import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const source = readFileSync(new URL('../assets/toolbar-sync.js', import.meta.url), 'utf8');
class Element {
  constructor(tag = 'div') {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.dataset = {};
    this.attrs = {};
    this.events = {};
    this.className = '';
    this.parent = null;
    this.classList = { toggle: (name, on) => { this.classList.toggles = [...(this.classList.toggles || []), [name, Boolean(on)]]; } };
  }
  addEventListener(name, callback) { this.events[name] = callback; }
  appendChild(child) { child.parent = this; this.children.push(child); return child; }
  append(...nodes) { for (const node of nodes) this.appendChild(node); }
  replaceChildren(...nodes) { this.children = []; for (const node of nodes) this.appendChild(node); }
  replaceWith(node) {
    const parent = this.parent;
    if (!parent) { this.replacedWith = node; return; }
    const index = parent.children.indexOf(this);
    if (index >= 0) { node.parent = parent; parent.children[index] = node; }
    this.parent = null;
  }
  setAttribute(key, value) { this.attrs[key] = value; }
  removeAttribute(key) { delete this.attrs[key]; }
  scrollIntoView() { this.scrolled = true; }
}
function render() {
  const ids = Object.fromEntries(['address','back','forward','tabs','go','controls','control-state','bookmark-star','bookmark-library','bookmark-panel','bookmark-items','bookmark-empty','newtab'].map(id => [id, new Element()]));
  const document = {
    getElementById: id => ids[id] ?? null,
    querySelector: selector => (selector === '.newtab' ? ids.newtab : null),
    createElement: tag => new Element(tag),
    createElementNS: () => new Element('svg'),
  };
  const sync = vm.runInNewContext('(' + source + ')', {document, window: {}, TextDecoder, Uint8Array, atob, URL});
  const encode = value => Buffer.from(value).toString('base64');
  return {
    ids, document,
    update: (address, tabs, options = {}) => sync(
      encode(address), false, true, encode(JSON.stringify(tabs)), false,
      encode(JSON.stringify(options.bookmarks ?? [])), options.panel ?? false, false,
    ),
  };
}
const tabForm = (r, index = 0) => r.ids.tabs.children[0].children[index].children[0];
test('tabs render safe Unicode titles, active state and distinct switch/close forms', () => {
  const r = render();
  const title = '<img src=x onerror=alert(1)> 中文';
  r.update('https://example.com/中文', [{id:1,title,url:'https://example.com/',active:true,icon:'https://cdn.example.com/mark.png'}]);
  const box = r.ids.tabs.children[0].children[0];
  assert.equal(box.dataset.tabId,'1');
  const form = tabForm(r);
  assert.equal(form.action,'https://trilobite-chrome.invalid/tab/activate/1');
  const [icon, button] = form.children;
  assert.equal(button.textContent,title);
  assert.equal(button.attrs['aria-current'],'page');
  assert.equal(box.children[1].action,'https://trilobite-chrome.invalid/tab/close/1');
  assert.equal(r.ids.address.value,'https://example.com/中文');
  assert.equal(r.ids.back.disabled,true);
  assert.equal(r.ids.forward.disabled,false);
  assert.equal(box.scrolled,true);
  // A page-announced icon wins, and is rendered as an image, never as markup.
  assert.equal(icon.tagName,'IMG');
  assert.equal(icon.src,'https://cdn.example.com/mark.png');
  assert.equal(icon.attrs.referrerpolicy,'no-referrer');
});
test('tabs fall back from a declared icon to the origin favicon and then to a letter', () => {
  const r = render();
  r.update('https://shop.example.com/a', [{id:3,title:'商品',url:'https://shop.example.com/a',active:true,icon:''}]);
  assert.equal(tabForm(r).children[0].src,'https://shop.example.com/favicon.ico');
  r.update('https://shop.example.com/a', [{id:3,title:'商品',url:'https://shop.example.com/a',active:true,icon:'javascript:alert(1)'}]);
  // A refused icon scheme never becomes a source; the origin favicon stands in.
  const refused = tabForm(r).children[0];
  assert.equal(refused.tagName,'IMG');
  assert.equal(refused.src,'https://shop.example.com/favicon.ico');
  r.update('https://www.taobao.com/', [{id:4,title:'淘宝',url:'https://www.taobao.com/',active:true,icon:'data:text/html;base64,AAAA'}]);
  assert.equal(tabForm(r).children[0].src,'https://www.taobao.com/favicon.ico');
});
test('a missing icon image is replaced in place by the lettered badge', () => {
  const r = render();
  r.update('https://www.jd.com/', [{id:5,title:'京东',url:'https://www.jd.com/',active:true,icon:''}]);
  const form = tabForm(r);
  const image = form.children[0];
  assert.equal(image.tagName,'IMG');
  image.events.error();
  assert.equal(form.children[0].className,'badge');
  assert.equal(form.children[0].textContent,'J');
  assert.equal(form.children[1].textContent,'京东');
});
test('adding, switching and removing tabs updates visible strip without duplicate rows', () => {
  const r = render();
  const a={id:1,title:'原页面',url:'https://example.com/a',active:true};
  const b={id:2,title:'新页面',url:'https://example.com/b',active:false};
  r.update(a.url,[a]); r.update(a.url,[a,b]);
  assert.equal(r.ids.tabs.children[0].children.length,2);
  r.update(b.url,[{...a,active:false},{...b,active:true}]);
  assert.equal(r.ids.tabs.children[0].children[1].className,'tab active');
  r.update(a.url,[a]);
  assert.equal(r.ids.tabs.children[0].children.length,1);
  const row=r.ids.tabs.children[0]; r.update(a.url,[a]);
  assert.equal(r.ids.tabs.children[0],row);
});
test('bookmark panel tiles saved pages with icon, title and host', () => {
  const r = render();
  r.update('https://www.taobao.com/', [], {panel:true, bookmarks:[
    {id:1,title:'淘宝',url:'https://www.taobao.com/'},
    {id:2,title:'',url:'https://item.jd.com/100.html'},
  ]});
  assert.equal(r.ids['bookmark-panel'].hidden,false);
  const list = r.ids['bookmark-items'];
  assert.equal(list.children.length,2);
  const [tile, second] = list.children;
  assert.equal(tile.className,'panel-item');
  const form = tile.children[0];
  assert.equal(form.action,'https://trilobite-chrome.invalid/bookmark/open/1');
  const button = form.children[0];
  assert.equal(button.className,'panel-tile');
  assert.equal(button.title,'https://www.taobao.com/');
  const [top, host] = button.children;
  assert.equal(top.className,'tile-top');
  assert.equal(top.children[0].tagName,'IMG');
  assert.equal(top.children[0].src,'https://www.taobao.com/favicon.ico');
  assert.equal(top.children[1].textContent,'淘宝');
  assert.equal(host.className,'tile-host');
  assert.equal(host.textContent,'www.taobao.com');
  // An untitled bookmark keeps its URL as the label.
  assert.equal(second.children[0].children[0].children[0].children[1].textContent,'https://item.jd.com/100.html');
  assert.equal(second.children[0].children[0].children[1].textContent,'item.jd.com');
  // Closing the panel leaves the tiles alone and re-opening reuses the same DOM.
  r.update('https://www.taobao.com/', [], {panel:false, bookmarks:[]});
  assert.equal(r.ids['bookmark-panel'].hidden,true);
  assert.equal(r.ids['bookmark-items'],list);
});
test('sync preserves an address being edited and hides data URL payload in untitled tabs', () => {
  const r = render(); r.document.activeElement=r.ids.address; r.ids.address.value='正在输入';
  r.update('https://example.com/',[{id:1,title:'',url:'data:text/html;base64,AAAA',active:true,icon:''}]);
  assert.equal(r.ids.address.value,'正在输入');
  const form = tabForm(r);
  assert.equal(form.children[1].textContent,'新标签');
  // A local page has no site mark to fetch, so the lettered placeholder stands in.
  assert.equal(form.children[0].className,'badge');
  assert.equal(form.children[0].textContent,'T');
});
test('in-field go arrow follows changed input and Escape restores the current URL', () => {
  const r=render(); r.update('https://example.com/a',[]);
  assert.equal(r.ids.go.hidden,true);
  r.ids.address.value='example.com/b';r.ids.address.events.input();
  assert.equal(r.ids.go.hidden,false);
  r.ids.address.events.keydown({key:'Escape'});
  assert.equal(r.ids.address.value,'https://example.com/a');
  assert.equal(r.ids.go.hidden,true);
  r.ids.address.value=' ';r.ids.address.events.input();assert.equal(r.ids.go.hidden,true);
});
test('control button state is projected from native connection, privacy and ownership', () => {
  const r=render();
  const script=readFileSync(new URL('../assets/toolbar-state.js',import.meta.url),'utf8');
  const sync=vm.runInNewContext('('+script+')',{document:r.document});
  for (const [state,label] of [[{},'未连接'],[{connected:true},'手动浏览'],[{connected:true,operating:true},'Agent 操作中'],[{connected:true,handover:true},'你来操作'],[{privacy:true},'隐私模式']]) {
    sync({...state,open:true});assert.equal(r.ids['control-state'].textContent,label);assert.equal(r.ids.controls.attrs['aria-expanded'],'true');
  }
});

test('switching tabs patches labels in place instead of rebuilding the strip', () => {
  const r = render();
  const a = {id:1,title:'淘宝',url:'https://www.taobao.com/',active:true,icon:''};
  const b = {id:2,title:'京东',url:'https://www.jd.com/',active:false,icon:''};
  r.update('https://www.taobao.com/', [a, b]);
  const row = r.ids.tabs.children[0];
  const boxA = row.children[0];
  const boxB = row.children[1];
  const iconA = boxA.children[0].children[0];
  const iconB = boxB.children[0].children[0];
  r.update('https://www.jd.com/', [{...a, active:false}, {...b, active:true}]);
  assert.equal(r.ids.tabs.children[0], row);
  assert.equal(row.children[0], boxA);
  assert.equal(row.children[1], boxB);
  // The icon elements survive the switch, so no favicon is fetched or repainted again.
  assert.equal(row.children[0].children[0].children[0], iconA);
  assert.equal(row.children[1].children[0].children[0], iconB);
  assert.equal(boxA.className, 'tab');
  assert.equal(boxB.className, 'tab active');
  assert.equal(boxB.children[0].children[1].attrs['aria-current'], 'page');
  assert.equal(boxA.children[0].children[1].attrs['aria-current'], undefined);
});
test('a failed favicon is remembered so a re-render goes straight to the letter', () => {
  const r = render();
  const tab = {id:9,title:'德生',url:'https://www.tecsun.com.cn/',active:true,icon:''};
  r.update('https://www.tecsun.com.cn/', [tab]);
  const image = tabForm(r).children[0];
  assert.equal(image.tagName, 'IMG');
  image.events.error();
  assert.equal(tabForm(r).children[0].className, 'badge');
  // Same URL after a title change: the letter is drawn immediately, no empty frame.
  r.update('https://www.tecsun.com.cn/', [{...tab, title:'德生收音机'}]);
  const after = tabForm(r).children[0];
  assert.equal(after.tagName, 'SPAN');
  assert.equal(after.className, 'badge');
  assert.equal(tabForm(r).children[1].textContent, '德生收音机');
});
