// 执行实际页面事件，验证提交载荷、权限提示和 Unicode 密码长度；不替代浏览器验收。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const nodes = [];
class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.attributes = {}; this.children = []; this.dataset = {}; this.events = {}; this.disabled = false; nodes.push(this); }
  setAttribute(name, value) { this.attributes[name.toLowerCase()] = String(value); }
  getAttribute(name) { return this.attributes[name.toLowerCase()] ?? null; }
  set id(value) { this.setAttribute('id', value); }
  get id() { return this.getAttribute('id') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get className() { return this.getAttribute('class') || ''; }
  set type(value) { this.setAttribute('type', value); }
  get type() { return this.getAttribute('type') || ''; }
  set value(value) { this.storedValue = String(value); }
  get value() {
    if (this.tagName === 'SELECT' && !this.children.some(option => option.value === this.storedValue)) return '';
    return this.storedValue ?? '';
  }
  get isConnected() { return this.isRoot || Boolean(this.parentNode?.isConnected); }
  get textContent() { return this.children.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren({nodeType: 3, textContent: String(value)}); }
  addEventListener(name, fn) { (this.events[name] ||= []).push(fn); }
  async emit(name) { for (const fn of this.events[name] || []) await fn({preventDefault() {}}); }
  append(...children) { for (const child of children) { child.parentNode = this; this.children.push(child); } }
  prepend(...children) { for (const child of children) child.parentNode = this; this.children.unshift(...children); }
  replaceChildren(...children) { for (const child of this.children) child.parentNode = null; this.children = []; this.append(...children); }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this); this.parentNode = null; }
  matches(selector) {
    return selector.split(',').some(part => {
      const selector = part.trim();
      if (selector.startsWith('input:not(')) return this.tagName === 'INPUT' && this.type !== 'hidden';
      if (selector.startsWith('#')) return this.id === selector.slice(1);
      const match = selector.match(/^([a-z][a-z0-9]*)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/i);
      return Boolean(match && (!match[1] || this.tagName === match[1].toUpperCase()) && (!match[2] || (match[3] == null ? this.getAttribute(match[2]) !== null : this.getAttribute(match[2]) === match[3])));
    });
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => child.nodeType === 1 ? [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)] : []);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  get elements() { return {namedItem: name => this.querySelector(`[name="${name}"]`)}; }
  focus() { document.activeElement = this; }
}
globalThis.document = {
  createElement: tag => new Element(tag),
  createTextNode: text => ({nodeType: 3, textContent: text}),
  getElementById: id => nodes.find(node => node.id === id && node.isConnected) || null,
};
document.body = new Element('body');
document.body.isRoot = true;
globalThis.FormData = class {
  constructor(form) { this.controls = form.querySelectorAll('input, select, textarea').filter(control => !control.disabled && (control.type !== 'checkbox' || control.checked)); }
  get(name) { return this.controls.find(control => control.getAttribute('name') === name)?.value ?? null; }
  getAll(name) { return this.controls.filter(control => control.getAttribute('name') === name).map(control => control.value); }
};
const moduleURL = source => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`;
const coreURL = moduleURL(await readFile(new URL('../frontend/static/core.js', import.meta.url), 'utf8'));
const loadModule = async file => import(moduleURL((await readFile(new URL(`../frontend/static/${file}`, import.meta.url), 'utf8')).replace("from './core.js'", `from '${coreURL}'`)));
const {el} = await import(coreURL);
const {renderAccount, openBooking, renderBookings} = await loadModule('bookings.js');
const {renderAdmin} = await loadModule('admin.js');
const get = (root, name) => root.querySelector(`[name="${name}"]`);
const findButton = (root, text) => root.querySelectorAll('button').find(button => button.textContent === text);
const student = {user_id: 1, school_id: 'u5839963', user_name: 'Example Student', email_address: 'u5839963@warwick.ac.uk', role: 'STUDENT', department_id: 1, programme_id: 11, programme_name: 'Computer Science BSc', is_active: true, must_change_password: true};

function application(user = student, records = {}) {
  const writes = [], reads = [];
  const content = el('main');
  document.body.replaceChildren(content);
  const app = {
    user: {...user}, generation: 1, content, writes, reads,
    catalog: {
      departments: [{id: 1, code: 'CS', name: 'Computer Science'}, {id: 2, code: 'WMG', name: 'WMG'}],
      roles: ['STUDENT', 'TEACHER', 'OTHER', 'ADMIN'],
      programmes: [
        {programme_id: 11, programme_code: 'CS-BSC', programme_name: 'Computer Science BSc', department_id: 1, is_active: true},
        {programme_id: 21, programme_code: 'WMG-AI', programme_name: 'Applied Artificial Intelligence MSc', department_id: 2, is_active: true},
      ],
    },
    api: {
      async get(path) { reads.push(path); return path === '/api/auth/me' ? {user: {...user}} : {items: records[path] || [], next_offset: null}; },
      async write(path, options) { writes.push({path, ...options}); return {password_changed: true, reauthenticate: true}; },
    },
    passwordChanged() { app.passwordChangedCount = (app.passwordChangedCount || 0) + 1; app.user = null; },
    toast() {}, async refresh() {},
    async dialog(options) {
      app.dialogOptions = options;
      app.form = el('form', {}, options.content);
      document.body.append(app.form);
      if (options.className === 'password-dialog') return new Promise(resolve => {
        app.finishDialog = result => { app.form.remove(); resolve(result); };
      });
      return false;
    },
  };
  return app;
}

test('强制改密页显示专业、显式标签和自动填充语义，不请求受限业务接口', async () => {
  const app = application();
  app.catalog = {departments: [], programmes: []};
  await renderAccount(app);
  assert.deepEqual(app.reads, ['/api/auth/me']);
  assert.equal(app.content.querySelector('h1').textContent, 'Change password');
  assert.equal(app.content.querySelectorAll('form').length, 1);
  assert.match(app.content.textContent, /Computer Science BSc/);
  assert.match(app.content.textContent, /Set a new password before accessing bookings/);
  assert.equal(get(app.content, 'current_password').getAttribute('autocomplete'), 'current-password');
  for (const name of ['new_password', 'confirm_password']) {
    const control = get(app.content, name);
    assert.equal(control.getAttribute('autocomplete'), 'new-password');
    assert.equal(control.getAttribute('minlength'), null);
    assert.equal(control.getAttribute('maxlength'), null);
    assert.ok(app.content.querySelectorAll('label').some(label => label.getAttribute('for') === control.id));
  }
  const control = get(app.content, 'new_password');
  const toggle = app.content.querySelectorAll('button').find(button => button.getAttribute('aria-controls') === control.id);
  await toggle.emit('click');
  assert.equal(control.type, 'text');
  assert.equal(toggle.getAttribute('aria-pressed'), 'true');
});

test('Unicode 密码按码点计算，成功后清空密码并本地退出，不发送额外 logout', async () => {
  const app = application();
  await renderAccount(app);
  get(app.content, 'current_password').value = 'Original password';
  const password = '🔐'.repeat(32);
  get(app.content, 'new_password').value = password;
  get(app.content, 'confirm_password').value = password;
  await app.content.querySelector('form').emit('submit');
  assert.equal(app.writes.length, 1);
  assert.equal(app.writes[0].path, '/api/auth/change-password');
  assert.equal(app.writes[0].body.new_password, password);
  assert.equal(app.writes[0].body.confirm_password, password);
  assert.equal(app.passwordChangedCount, 1);
  assert.equal(get(app.content, 'new_password').value, '');
  assert.equal(get(app.content, 'current_password').value, '');
});

test('密码长度、确认密码与当前密码检查阻止无效提交', async () => {
  for (const [password, confirmation, message] of [
    ['short', 'short', /8–32 characters/],
    ['🔐'.repeat(33), '🔐'.repeat(33), /8–32 characters/],
    ['A good new phrase', 'Another phrase', /do not match/],
    ['Original password', 'Original password', /different from your current/],
  ]) {
    const app = application();
    await renderAccount(app);
    get(app.content, 'current_password').value = 'Original password';
    get(app.content, 'new_password').value = password;
    get(app.content, 'confirm_password').value = confirmation;
    await app.content.querySelector('form').emit('submit');
    assert.equal(app.writes.length, 0);
    assert.match(app.content.querySelector('[role="alert"]').textContent, message);
    const invalid = app.content.querySelector('[aria-invalid="true"]');
    assert.ok(invalid);
    assert.equal(document.activeElement, invalid);
    const descriptions = invalid.getAttribute('aria-describedby').split(' ');
    assert.ok(descriptions.every(id => document.getElementById(id)));
  }
});

test('普通个人页只显示安全入口；弹窗无嵌套表单，取消后清空密码', async () => {
  const app = application({...student, must_change_password: false});
  await renderAccount(app);
  assert.equal(app.content.querySelectorAll('form').length, 0);
  assert.equal(get(app.content, 'current_password'), null);
  assert.match(app.content.textContent, /Account security/);
  const trigger = findButton(app.content, 'Change password');
  assert.equal(trigger.getAttribute('aria-haspopup'), 'dialog');
  const opening = trigger.emit('click');
  assert.equal(app.dialogOptions.title, 'Change password');
  assert.equal(app.dialogOptions.className, 'password-dialog');
  assert.equal(app.form.querySelectorAll('form').length, 0);
  assert.equal(app.form.querySelectorAll('input[type="password"]').length, 3);
  const current = get(app.form, 'current_password');
  const next = get(app.form, 'new_password');
  current.value = 'Old private password';
  next.value = 'New private password';
  app.finishDialog(false);
  await opening;
  assert.equal(current.value, '');
  assert.equal(next.value, '');
  assert.equal(app.writes.length, 0);
  assert.equal(app.passwordChangedCount, undefined);
});

test('弹窗将服务端旧密码错误关联到字段；修正成功后关闭并重新登录', async () => {
  const app = application({...student, must_change_password: false});
  await renderAccount(app);
  const opening = findButton(app.content, 'Change password').emit('click');
  const current = get(app.form, 'current_password');
  const next = get(app.form, 'new_password');
  const confirmation = get(app.form, 'confirm_password');
  current.value = 'Incorrect old password';
  next.value = confirmation.value = 'A distinct private password';
  const write = app.api.write;
  app.api.write = async () => { throw Object.assign(new Error('Your current password is incorrect.'), {code: 'CURRENT_PASSWORD_INCORRECT'}); };
  await assert.rejects(app.dialogOptions.onSubmit, error => {
    assert.equal(error.focusTarget, current);
    return true;
  });
  assert.equal(current.getAttribute('aria-invalid'), 'true');
  assert.equal(current.disabled, false);
  assert.match(document.getElementById(`${current.id}-error`).textContent, /incorrect/);
  assert.equal(app.passwordChangedCount, undefined);
  current.value = 'Correct old password';
  await current.emit('input');
  assert.equal(current.getAttribute('aria-invalid'), 'false');
  assert.equal(document.getElementById(`${current.id}-error`).hidden, true);
  app.api.write = write;
  await app.dialogOptions.onSubmit();
  assert.equal(current.value, '');
  assert.equal(next.value, '');
  assert.equal(confirmation.value, '');
  assert.equal(app.passwordChangedCount, undefined, 'Wait for modal close before rendering sign-in.');
  app.finishDialog(true);
  await opening;
  assert.equal(app.passwordChangedCount, 1);
  assert.deepEqual(app.writes.map(item => item.path), ['/api/auth/change-password']);
});

test('账户或页面变化后，旧弹窗不能提交密码也不能注销新账户', async () => {
  const app = application({...student, must_change_password: false});
  await renderAccount(app);
  const opening = findButton(app.content, 'Change password').emit('click');
  get(app.form, 'current_password').value = 'Original password';
  get(app.form, 'new_password').value = get(app.form, 'confirm_password').value = 'A new safe passphrase';
  app.generation += 1;
  await assert.rejects(app.dialogOptions.onSubmit, /Reopen this form/);
  app.finishDialog(false);
  await opening;
  assert.equal(app.writes.length, 0);
  assert.equal(app.passwordChangedCount, undefined);
});

test('强制改密页的原生必填错误有字段状态，输入修正后清除错误', async () => {
  const app = application();
  await renderAccount(app);
  const current = get(app.content, 'current_password');
  assert.equal(current.required, true);
  await current.emit('invalid');
  assert.equal(current.getAttribute('aria-invalid'), 'true');
  assert.match(document.getElementById(`${current.id}-error`).textContent, /Enter current password/);
  current.value = 'Original password';
  await current.emit('input');
  assert.equal(current.getAttribute('aria-invalid'), 'false');
  assert.equal(document.getElementById(`${current.id}-error`).hidden, true);
});

test('新学生按院系选择专业；提交真实 programme_id 并保留字母学号', async () => {
  const app = application({...student, role: 'ADMIN', must_change_password: false});
  await renderAdmin(app, 'users');
  await findButton(app.content, 'Create account').emit('click');
  get(app.form, 'department_id').value = '1';
  await get(app.form, 'department_id').emit('change');
  const programme = get(app.form, 'programme_id');
  assert.equal(programme.required, true);
  assert.deepEqual(programme.children.map(option => option.value), ['', '11']);
  programme.value = '11';
  for (const [name, value] of Object.entries({school_id: 'u5839963', user_name: 'New Student', email_address: 'new@warwick.ac.uk', password: 'Unique passphrase'})) get(app.form, name).value = value;
  await app.dialogOptions.onSubmit(app.form);
  assert.equal(app.writes[0].body.programme_id, 11);
  assert.equal(app.writes[0].body.school_id, 'u5839963');
  get(app.form, 'department_id').value = '2';
  await get(app.form, 'department_id').emit('change');
  assert.equal(programme.value, '');
  assert.deepEqual(programme.children.map(option => option.value), ['', '21']);
});

test('旧学生未分配专业时仍可修改姓名，不发送未变的空专业字段', async () => {
  const legacy = {...student, user_id: 2, programme_id: null, programme_name: null, must_change_password: false, version: 1};
  const app = application({...student, role: 'ADMIN'}, {'/api/users': [legacy]});
  await renderAdmin(app, 'users');
  await findButton(app.content, 'Edit').emit('click');
  assert.equal(get(app.form, 'programme_id').required, false);
  get(app.form, 'user_name').value = 'Updated Name';
  await app.dialogOptions.onSubmit(app.form);
  assert.equal(app.writes[0].body.user_name, 'Updated Name');
  assert.equal(Object.hasOwn(app.writes[0].body, 'programme_id'), false);
});

test('课程可关联多个专业，修改复选框后提交完整专业集合', async () => {
  const course = {course_id: 9, course_code: 'EX101', course_name: 'Shared module', is_active: true, programme_ids: [11, 21], programme_names: ['Computer Science BSc', 'Applied AI MSc'], version: 2};
  const app = application({...student, role: 'ADMIN'}, {'/api/courses': [course]});
  await renderAdmin(app, 'courses');
  assert.match(app.content.textContent, /Computer Science BSc; Applied AI MSc/);
  await findButton(app.content, 'Edit').emit('click');
  const memberships = app.form.querySelectorAll('[name="programme_ids"]');
  assert.deepEqual(memberships.map(control => control.checked), [true, true]);
  memberships[1].checked = false;
  await app.dialogOptions.onSubmit(app.form);
  assert.deepEqual(app.writes[0].body.programme_ids, [11]);
});

test('当天预约编辑仅发送原因与版本，不携带时间或资源字段', async () => {
  const app = application({...student, must_change_password: false});
  const today = new Date().toISOString().slice(0, 10);
  const booking = {booking_id: 7, start_at: Date.parse(`${today}T09:00:00Z`) / 1000, end_at: Date.parse(`${today}T10:00:00Z`) / 1000, booking_reason: 'Original reason', time_editable: false, version: 4};
  await openBooking(app, {resource_id: 3, resource_name: 'Study Room', type_code: 'STUDY_ROOM'}, {booking});
  assert.equal(get(app.form, 'date').disabled, true);
  get(app.form, 'booking_reason').value = 'Updated reason';
  await app.dialogOptions.onSubmit();
  assert.deepEqual(app.writes[0].body, {booking_reason: 'Updated reason', version: 4});
});

test('签到后过早签退显示开放时间，按钮严格遵守服务器 actions', async () => {
  const now = Math.floor(Date.now() / 1000);
  const booking = {booking_id: 7, resource_name: 'Room', type_code: 'STUDY_ROOM', booking_status: 'CHECKED_IN', start_at: now - 60, end_at: now + 3600, checkin_at: now - 30, checkout_available_at: now + 1800, actions: []};
  const app = application({...student, must_change_password: false}, {'/api/bookings': [booking]});
  await renderBookings(app);
  await Promise.resolve();
  assert.match(app.content.textContent, /Check-out opens at/);
  assert.equal(findButton(app.content, 'Check out'), undefined);
});
