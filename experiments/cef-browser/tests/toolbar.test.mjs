import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const source = readFileSync(new URL('../assets/toolbar-sync.js', import.meta.url), 'utf8');
class Element {
  constructor() { this.children = []; this.dataset = {}; this.attrs = {}; this.events = {}; }
  addEventListener(name, callback) { this.events[name] = callback; }
  appendChild(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(key, value) { this.attrs[key] = value; }
  scrollIntoView() { this.scrolled = true; }
}
function render() {
  const ids = Object.fromEntries(['address','back','forward','tabs','go','controls','control-state'].map(id => [id, new Element()]));
  const document = { getElementById: id => ids[id], createElement: () => new Element(), createElementNS: () => new Element() };
  const sync = vm.runInNewContext('(' + source + ')', {document, TextDecoder, Uint8Array, atob});
  const encode = value => Buffer.from(value).toString('base64');
  return {ids, document, update: (address, tabs) => sync(encode(address), false, true, encode(JSON.stringify(tabs)))};
}
test('tabs render safe Unicode titles, active state and distinct switch/close forms', () => {
  const r = render();
  const title = '<img src=x onerror=alert(1)> 中文';
  r.update('https://example.com/中文', [{id:1,title,url:'https://example.com/',active:true}]);
  const box = r.ids.tabs.children[0].children[0];
  assert.equal(box.dataset.tabId,'1');
  assert.equal(box.children[0].children[0].textContent,title);
  assert.equal(box.children[0].action,'https://trilobite-chrome.invalid/tab/activate/1');
  assert.equal(box.children[1].action,'https://trilobite-chrome.invalid/tab/close/1');
  assert.equal(box.children[0].children[0].attrs['aria-current'],'page');
  assert.equal(r.ids.address.value,'https://example.com/中文');
  assert.equal(r.ids.back.disabled,true);
  assert.equal(r.ids.forward.disabled,false);
  assert.equal(box.scrolled,true);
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
test('sync preserves an address being edited and hides data URL payload in untitled tabs', () => {
  const r = render(); r.document.activeElement=r.ids.address; r.ids.address.value='正在输入';
  r.update('https://example.com/',[{id:1,title:'',url:'data:text/html;base64,AAAA',active:true}]);
  assert.equal(r.ids.address.value,'正在输入');
  assert.equal(r.ids.tabs.children[0].children[0].children[0].children[0].textContent,'新标签');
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
