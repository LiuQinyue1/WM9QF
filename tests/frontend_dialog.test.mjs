// 执行真实 dialog 方法的 DOM 单元测试；不代替浏览器原生焦点圈定或键盘验收。
import test from 'node:test';
import assert from 'node:assert/strict';
import {CampusApp} from '../frontend/static/app.js';
import {el, field, input} from '../frontend/static/core.js';

class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.attributes = {}; this.children = []; this.events = {}; this.dataset = {}; this.disabled = false; this.open = false; }
  setAttribute(name, value) { this.attributes[name.toLowerCase()] = String(value); }
  getAttribute(name) { return this.attributes[name.toLowerCase()] ?? null; }
  removeAttribute(name) { delete this.attributes[name.toLowerCase()]; }
  get id() { return this.getAttribute('id') || ''; }
  set id(value) { this.setAttribute('id', value); }
  get className() { return this.getAttribute('class') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get type() { return this.getAttribute('type') || ''; }
  set type(value) { this.setAttribute('type', value); }
  get isConnected() { return Boolean(this.root || this.parentNode?.isConnected); }
  get textContent() { return this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren({nodeType: 3, textContent: String(value)}); }
  append(...children) { for (const child of children) { child.parentNode = this; this.children.push(child); } }
  replaceChildren(...children) { this.children.forEach(child => { child.parentNode = null; }); this.children = []; this.append(...children); }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this); this.parentNode = null; }
  matches(selector) {
    return selector.split(',').some(part => {
      let rule = part.trim();
      const negatives = [...rule.matchAll(/:not\(([^)]+)\)/g)].map(match => match[1]);
      if (negatives.some(negative => this.matches(negative))) return false;
      rule = rule.replace(/:not\([^)]+\)/g, '');
      if (rule === ':disabled') return this.disabled;
      if (rule.startsWith('#')) return this.id === rule.slice(1);
      if (rule.startsWith('.')) return this.className.split(' ').includes(rule.slice(1));
      const match = rule.match(/^([a-z][a-z0-9]*)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/i);
      return Boolean(match && (!match[1] || this.tagName === match[1].toUpperCase()) && (!match[2] || (match[3] == null ? this.getAttribute(match[2]) !== null : this.getAttribute(match[2]) === match[3])));
    });
  }
  querySelectorAll(selector) { return this.children.flatMap(child => child.nodeType === 1 ? [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)] : []); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  addEventListener(name, callback, options = {}) { (this.events[name] ||= []).push({callback, once: options.once}); }
  async emit(name) {
    const event = {type: name, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
    for (const listener of [...(this.events[name] || [])]) {
      if (listener.once) this.events[name] = this.events[name].filter(item => item !== listener);
      await listener.callback(event);
    }
    if (name === 'cancel' && !event.defaultPrevented) this.close();
    return event;
  }
  focus() { if (this.disabled || !this.isConnected) return; this.onFocus?.(); document.activeElement = this; }
  showModal() { this.open = true; }
  close() { if (!this.open) return; this.open = false; queueMicrotask(() => this.emit('close')); }
}

function fixture(options = {}) {
  globalThis.document = {
    createElement: tag => new Element(tag),
    createTextNode: text => ({nodeType: 3, textContent: String(text)}),
    getElementById: id => document.body.querySelector(`#${id}`),
    querySelector: selector => document.body.querySelector(selector),
  };
  document.body = new Element('body');
  document.body.root = true;
  const main = el('main', {id: 'main-content', tabindex: '-1'});
  const trigger = el('button', {type: 'button'}, 'Account security');
  document.body.append(main);
  main.append(trigger);
  trigger.focus();
  const hidden = input('username', 'example-user', 'hidden', {autocomplete: 'username'});
  const disabled = input('disabled', '', 'password', {disabled: true});
  const current = input('current_password', '', 'password', {autocomplete: 'current-password'});
  const content = options.content || el('div', {}, hidden, disabled, field('Current password', current));
  const result = CampusApp.prototype.dialog.call({}, {
    title: 'Change password', description: 'Update your account password.',
    className: 'password-dialog', submitLabel: 'Change password', busyLabel: 'Changing password…',
    content, onSubmit: async () => {}, ...options,
  });
  const dialog = document.querySelector('dialog');
  const form = dialog.querySelector('form');
  return {main, trigger, hidden, disabled, current, content, result, dialog, form, submit: form.querySelector('button[type="submit"]')};
}

test('弹窗标题和描述关联实际节点，跳过隐藏与禁用输入框并恢复关闭前焦点', async () => {
  const state = fixture();
  assert.equal(document.getElementById(state.dialog.getAttribute('aria-labelledby')).textContent, 'Change password');
  assert.equal(document.getElementById(state.dialog.getAttribute('aria-describedby')).textContent, 'Update your account password.');
  assert.equal(state.dialog.className, 'app-dialog password-dialog');
  assert.equal(document.body.querySelectorAll('form').length, 1);
  assert.equal(state.form.querySelectorAll('form').length, 0);
  assert.equal(document.activeElement, state.current);
  await state.dialog.querySelector('[aria-label="Close dialog"]').emit('click');
  assert.equal(await state.result, false);
  assert.equal(state.dialog.isConnected, false);
  assert.equal(document.activeElement, state.trigger);
});

test('取消事件关闭弹窗；原入口已移除时焦点返回正文', async () => {
  const state = fixture();
  state.trigger.remove();
  const event = await state.dialog.emit('cancel');
  assert.equal(event.defaultPrevented, false);
  assert.equal(await state.result, false);
  assert.equal(document.activeElement, state.main);
});

test('保存期间标记 busy、阻止重复提交及取消；成功后返回 true', async () => {
  let release;
  let submissions = 0;
  const pending = new Promise(resolve => { release = resolve; });
  const state = fixture({onSubmit: async () => { submissions += 1; await pending; }});
  const submitted = state.form.emit('submit');
  assert.equal(state.form.getAttribute('aria-busy'), 'true');
  assert.equal(state.submit.textContent, 'Changing password…');
  assert.ok(state.form.querySelectorAll('button').every(control => control.disabled));
  await state.form.emit('submit');
  assert.equal(submissions, 1);
  assert.equal((await state.dialog.emit('cancel')).defaultPrevented, true);
  assert.equal(state.dialog.open, true);
  release();
  await submitted;
  assert.equal(await state.result, true);
  assert.equal(state.form.getAttribute('aria-busy'), null);
  assert.equal(state.submit.disabled, false);
  assert.equal(document.activeElement, state.trigger);
});

test('错误聚焦发生在按钮恢复后，失败保留弹窗并允许修正重试', async () => {
  let fail = true;
  const state = fixture({onSubmit: async () => {
    if (fail) throw Object.assign(new Error('Your current password is incorrect.'), {focusTarget: state.current});
  }});
  let focusedAfterReset = false;
  state.current.onFocus = () => {
    focusedAfterReset = state.form.getAttribute('aria-busy') === null && state.form.querySelectorAll('button').every(control => !control.disabled);
  };
  await state.form.emit('submit');
  assert.equal(focusedAfterReset, true);
  assert.equal(document.activeElement, state.current);
  assert.equal(state.dialog.open, true);
  assert.equal(state.form.querySelector('[role="alert"]').textContent, 'Your current password is incorrect.');
  fail = false;
  await state.form.emit('submit');
  assert.equal(await state.result, true);
});

test('非字段错误聚焦提示；只读弹窗聚焦标题且没有保存按钮', async () => {
  const state = fixture({onSubmit: async () => { throw new Error('The service is unavailable.'); }});
  await state.form.emit('submit');
  assert.equal(document.activeElement, state.form.querySelector('[role="alert"]'));
  state.dialog.close();
  await state.result;
  const info = fixture({content: el('div', {}, el('p', {}, 'Booking information')), onSubmit: undefined, description: ''});
  assert.equal(info.dialog.getAttribute('aria-describedby'), null);
  assert.equal(info.form.querySelector('button[type="submit"]'), null);
  assert.equal(document.activeElement, info.dialog.querySelector('h2'));
  await info.form.querySelectorAll('button').find(control => control.textContent === 'Close').emit('click');
  assert.equal(await info.result, false);
});
