// 窄范围 DOM 结构回归测试，不替代浏览器、屏幕阅读器或完整 WCAG 验收。
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';

const source = await readFile(new URL('../frontend/static/core.js', import.meta.url), 'utf8');
const { el, field, input, button } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const elements = [];

// 只模拟帮助函数所依赖的 DOM 接口；断言检查实际生成节点的标签关系和属性值。
class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.attributes = {}; this.children = []; this.dataset = {}; elements.push(this); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  set id(value) { this.setAttribute('id', value); }
  get id() { return this.getAttribute('id') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get className() { return this.getAttribute('class') || ''; }
  addEventListener() {}
  append(...nodes) { this.children.push(...nodes); }
  matches(selector) {
    return selector.split(',').some(part => {
      const trimmed = part.trim();
      if (trimmed.startsWith('input:not(')) return this.tagName === 'INPUT' && this.getAttribute('type') !== 'hidden';
      return this.tagName === trimmed.toUpperCase();
    });
  }
  querySelector(selector) {
    for (const child of this.children) {
      if (child.nodeType !== 1) continue;
      if (child.matches(selector)) return child;
      const nested = child.querySelector(selector);
      if (nested) return nested;
    }
    return null;
  }
}

globalThis.document = {
  createElement: (tag) => new Element(tag),
  createTextNode: (text) => ({ nodeType: 3, textContent: text }),
  getElementById: (id) => elements.find((node) => node.id === id) || null,
};

test('可见标签使用 for 与唯一控件 id 显式关联', () => {
  const first = input('reason');
  const second = input('reason');
  const firstGroup = field('Booking reason', first);
  const secondGroup = field('Booking reason', second);
  assert.equal(firstGroup.tagName, 'DIV');
  assert.equal(firstGroup.children[0].tagName, 'LABEL');
  assert.equal(firstGroup.children[0].getAttribute('for'), first.id);
  assert.equal(secondGroup.children[0].getAttribute('for'), second.id);
  assert.ok(first.id);
  assert.notEqual(first.id, second.id);
});

test('密码组 label 不包含 div 或额外的显示密码 button', () => {
  const password = input('password', '', 'password');
  const toggle = button('Show password', () => {});
  const group = field('Password', el('div', { class: 'password-wrap' }, password, toggle));
  const label = group.children[0];
  assert.equal(label.getAttribute('for'), password.id);
  assert.equal(label.querySelector('div, button, input'), null);
  assert.equal(group.children[1].children[1], toggle);
  assert.equal(toggle.getAttribute('type'), 'button');
});

test('已有 id 保留；隐藏控件不能成为字段的标签目标', () => {
  const named = input('email', '', 'email', { id: 'account-email' });
  assert.equal(field('Email', named).children[0].getAttribute('for'), 'account-email');
  assert.throws(() => field('Internal data', input('token', '', 'hidden')), /labelable control/);
});

test('ARIA 布尔状态保留合法字符串；HTML 布尔属性不混用', () => {
  const node = el('button', { 'aria-expanded': false, 'aria-hidden': true, disabled: false });
  assert.equal(node.getAttribute('aria-expanded'), 'false');
  assert.equal(node.getAttribute('aria-hidden'), 'true');
  assert.equal(node.getAttribute('disabled'), null);
  const hidden = el('section', { hidden: true });
  assert.equal(hidden.hidden, true);
});

test('业务字符串只生成文本节点，不产生嵌套交互内容或脚本', () => {
  const malicious = '<button onclick="alert(1)">unexpected</button>';
  const element = el('p', {}, malicious);
  assert.equal(element.children.length, 1);
  assert.equal(element.children[0].nodeType, 3);
  assert.equal(element.children[0].textContent, malicious);
  assert.throws(() => el('div', { innerHTML: malicious }), /Unsafe/);
});

test('页面入口声明英文、UTF-8、标题与可缩放视口', async () => {
  const html = await readFile(new URL('../frontend/index.html', import.meta.url), 'utf8');
  assert.match(html, /^<!doctype html>/i);
  assert.match(html, /<html\s+lang="en">/i);
  assert.match(html, /<meta\s+charset="utf-8">/i);
  assert.equal((html.match(/<title>/gi) || []).length, 1);
  assert.match(html, /name="viewport"[^>]*width=device-width/);
  assert.doesNotMatch(html, /user-scalable\s*=\s*no|maximum-scale\s*=\s*1/);
  assert.doesNotMatch(html, /\son\w+\s*=|\sstyle\s*=/i);
});

test('学号 pattern 符合 HTML 的 v 模式，允许字母学号与连字符并拒绝非法字符', async () => {
  const admin = await readFile(new URL('../frontend/static/admin.js', import.meta.url), 'utf8');
  // 取源码中的字符串字面量，不复制正则表达式，避免遗漏未来的表单变更。
  const literal = admin.match(/\bpattern:\s*('(?:\\.|[^'\\])*')/)?.[1];
  assert.ok(literal, 'The username input must keep its explicit pattern.');
  const pattern = runInNewContext(literal, Object.create(null), {timeout: 100});
  const expression = new RegExp(`^(?:${pattern})$`, 'v');
  for (const identifier of ['u5839963', 'student-cs', 'a.b_c-7', 'a'.repeat(150)]) {
    assert.equal(expression.test(identifier), true, identifier);
  }
  for (const identifier of ['', '-student', 'student name', 'student@example.test', 'a/b', 'a'.repeat(151)]) {
    assert.equal(expression.test(identifier), false, identifier);
  }
});
