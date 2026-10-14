// Pure renderer-program tests, not a substitute for the native CEF probe.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const inventory = readFileSync(new URL('../assets/inventory.js', import.meta.url), 'utf8');
const act = readFileSync(new URL('../assets/act.js', import.meta.url), 'utf8');

function element({tag='BUTTON', type='', label='按钮', hidden=false, visible=true}={}) {
  return {
    tagName: tag, type, isConnected: true,
    getAttribute: name => (name === 'aria-label' ? label : null),
    getBoundingClientRect: () => ({ width: visible ? 80 : 0, height: visible ? 20 : 0, top: 5, bottom: 25, left: 5, right: 85 }),
    closest: () => (hidden ? {} : null),
    innerText: label, name: '',
    scrollIntoView() {}, focus() {},
    dispatchEvent() {},
    click() { this.clicked = true; },
    set value(v) { this._value = v; }, get value() { return this._value; },
  };
}

function sandboxFor({ elements=[], path='/', title='页', password=0 }={}) {
  const sandbox = {
    document: {
      title,
      documentElement: { scrollHeight: 2000 },
      activeElement: { matches: () => false },
      querySelectorAll: selector => {
        if (selector.startsWith('input[type=password]')) return Array.from({ length: password }, () => element());
        if (selector === 'iframe') return [];
        return elements;
      },
    },
    location: { pathname: path, href: 'https://example.com' + path + '?token=x#y' },
    innerHeight: 700, innerWidth: 1000, scrollY: 0, scrollBy() {},
    URL, getComputedStyle: () => ({ visibility: 'visible', display: 'block', opacity: '1' }),
    HTMLInputElement: { prototype: {} }, HTMLTextAreaElement: { prototype: {} },
    Event: class { constructor(type) { this.type = type; } },
    KeyboardEvent: class { constructor(type) { this.type = type; } },
  };
  sandbox.window = sandbox;
  return sandbox;
}

test('inventory lists bounded elements and strips URL secrets', () => {
  const els = [element({ label: '搜索' }), element({ tag: 'INPUT', type: 'text', label: '关键词' })];
  const sandbox = sandboxFor({ elements: els });
  const page = JSON.parse(vm.runInNewContext(inventory, sandbox));
  assert.equal(page.blocked, false);
  assert.equal(page.url, 'https://example.com/');
  assert.equal(page.elements.length, 2);
  assert.deepEqual(page.elements[0], { ref: 1, role: 'button', name: '搜索', type: '' });
  assert.equal('value' in page.elements[0], false);
  assert.equal(sandbox.window.__tlbEls.length, 2);
});

test('login, captcha and password pages are blocked', () => {
  for (const options of [{ path: '/login' }, { title: '安全验证' }, { password: 1 }]) {
    const sandbox = sandboxFor({ elements: [element()], ...options });
    assert.deepEqual(JSON.parse(vm.runInNewContext(inventory, sandbox)), { blocked: true });
  }
});

test('act clicks, types and scrolls only known references', () => {
  const button = element({ label: '搜索' });
  const input = element({ tag: 'INPUT', type: 'text', label: '关键词' });
  const sandbox = sandboxFor({ elements: [button, input] });
  vm.runInNewContext(inventory, sandbox);
  const run = action => JSON.parse(vm.runInNewContext('var A=' + JSON.stringify(action) + ';' + act, sandbox));
  assert.deepEqual(run({ type: 'click', ref: 1 }), { ok: true, note: '已点击' });
  assert.equal(button.clicked, true);
  assert.deepEqual(run({ type: 'type', ref: 2, text: '关键词' }), { ok: true, note: '已输入' });
  assert.equal(input.value, '关键词');
  assert.deepEqual(run({ type: 'type', ref: 2, text: '词\n' }), { ok: true, note: '已输入并回车' });
  assert.deepEqual(run({ type: 'scroll', dy: 600 }), { ok: true, note: '已滚动 600px' });
  assert.equal(run({ type: 'click', ref: 9 }).ok, false);
  assert.equal(run({ type: 'type', ref: 1, text: 'x' }).ok, false);
});

test('act refuses when no element reference list exists', () => {
  const sandbox = sandboxFor({ elements: [] });
  const result = JSON.parse(vm.runInNewContext('var A=' + JSON.stringify({ type: 'click', ref: 1 }) + ';' + act, sandbox));
  assert.equal(result.ok, false);
});
