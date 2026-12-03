// node --test tests/frontend_core.test.mjs；无需安装 npm 依赖。
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(new URL('../frontend/static/core.js', import.meta.url), 'utf8');
const { ApiClient, ApiError, formatDate, formatTime, formatDateTime } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const reply = (data, status = 200, headers = {}) => new Response(JSON.stringify(status < 400 ? { data } : { error: data }), { status, headers });
const client = (fetchImpl, options = {}) => Object.assign(new ApiClient({ fetchImpl, sleep: async () => {}, ...options }), { csrf: 'initial-token' });

test('网络丢失及 503 重试使用完全相同的幂等键、版本和载荷', async () => {
  const calls = [];
  const api = client(async (path, options) => {
    calls.push({ path, ...options });
    if (calls.length === 1) throw new TypeError('offline');
    if (calls.length === 2) return reply({ code: 'DATABASE_BUSY', message: 'busy' }, 503);
    return reply({ booking_id: 12, version: 2 });
  });
  const body = { version: 1, booking_reason: 'Study' };
  const operation = api.write('/api/bookings/12', { method: 'PATCH', body });
  body.version = 99;
  assert.deepEqual(await operation, { booking_id: 12, version: 2 });
  assert.equal(calls.length, 3);
  assert.equal(new Set(calls.map((call) => call.headers['Idempotency-Key'])).size, 1);
  assert.ok(calls[0].headers['Idempotency-Key'].length >= 8);
  assert.equal(new Set(calls.map((call) => call.body)).size, 1);
  assert.equal(JSON.parse(calls[0].body).version, 1);
  assert.equal(calls[0].credentials, 'same-origin');
  assert.equal(api.pending.size, 0);
});

test('重试耗尽后手动重试保留键；更改载荷使用独立键', async () => {
  const keys = [];
  let connected = false;
  const api = client(async (_path, options) => {
    keys.push(options.headers['Idempotency-Key']);
    if (!connected) throw new TypeError('offline');
    return reply({ saved: true });
  }, { retries: 0 });
  await assert.rejects(api.write('/api/bookings', { body: { version: 1, text: 'Study' } }), (error) => error instanceof ApiError && error.uncertain);
  connected = true;
  await api.write('/api/bookings', { body: { text: 'Study', version: 1 } });
  assert.equal(keys[0], keys[1]);
  await api.write('/api/bookings', { body: { version: 2, text: 'Study' } });
  assert.notEqual(keys[1], keys[2]);
});

test('并行重复提交合并为一次 HTTP 写入', async () => {
  let release;
  let count = 0;
  const gate = new Promise((resolve) => { release = resolve; });
  const api = client(async () => { count++; await gate; return reply({ ok: true }); });
  const a = api.write('/api/bookings', { body: { resource_id: 3 } });
  const b = api.write('/api/bookings', { body: { resource_id: 3 } });
  assert.equal(a, b);
  release();
  await Promise.all([a, b]);
  assert.equal(count, 1);
});

test('CSRF 拒绝后刷新 token，同时保持原幂等键', async () => {
  const writes = [];
  const api = client(async (path, options) => {
    if (path === '/api/auth/csrf') return reply({ csrf_token: 'new-token' });
    writes.push(options);
    return writes.length === 1 ? reply({ code: 'CSRF_FAILED', message: 'csrf' }, 403) : reply({ ok: true });
  });
  await api.write('/api/bookings/1/cancel', { body: { version: 4 } });
  assert.equal(writes[0].headers['X-CSRF-Token'], 'initial-token');
  assert.equal(writes[1].headers['X-CSRF-Token'], 'new-token');
  assert.equal(writes[0].headers['Idempotency-Key'], writes[1].headers['Idempotency-Key']);
});

test('版本冲突不得自动重试或覆盖，错误触发新的用户复核', async () => {
  let requests = 0;
  const api = client(async () => { requests++; return reply({ code: 'STALE_VERSION', message: 'stale' }, 409); });
  await assert.rejects(api.write('/api/bookings/5', { method: 'PATCH', body: { version: 1 } }), (error) => error.code === 'STALE_VERSION' && !error.uncertain && error.message.includes('review'));
  assert.equal(requests, 1);
  assert.equal(api.pending.size, 0);
});

test('登录不发送幂等键，登录返回的 CSRF 自动替换', async () => {
  let options;
  const api = client(async (_path, request) => { options = request; return reply({ csrf_token: 'rotated-token', user: { user_id: 1 } }); });
  await api.write('/api/auth/login', { body: { identifier: 'student-cs', password: 'example' } });
  assert.equal(options.headers['Idempotency-Key'], undefined);
  assert.equal(api.csrf, 'rotated-token');
});

test('会话失效触发回调，但错误登录凭据不触发', async () => {
  let unauthorized = 0;
  const api = client(async (path) => reply({ code: path.endsWith('login') ? 'INVALID_CREDENTIALS' : 'AUTH_REQUIRED', message: 'Sign in' }, 401));
  api.onUnauthorized = () => unauthorized++;
  await assert.rejects(api.write('/api/auth/login', { body: {} }));
  assert.equal(unauthorized, 0);
  await assert.rejects(api.get('/api/auth/me'));
  assert.equal(unauthorized, 1);
});

test('旧会话的延迟 401 不会清空刚登录的新会话', async () => {
  let release;
  let unauthorized = 0;
  const api = client(() => new Promise((resolve) => { release = resolve; }));
  api.onUnauthorized = () => unauthorized++;
  const oldRequest = api.get('/api/bookings');
  api.setSession('new-session-token');
  release(reply({ code: 'AUTH_REQUIRED', message: 'Expired' }, 401));
  await assert.rejects(oldRequest, (error) => error.code === 'SESSION_CHANGED');
  assert.equal(unauthorized, 0);
  assert.equal(api.csrf, 'new-session-token');
});

test('旧账号的写入不得在新会话下自动重试', async () => {
  let requests = 0;
  const api = client(async () => { requests++; throw new TypeError('offline'); });
  api.sleep = async () => api.setSession('another-user-token');
  await assert.rejects(api.write('/api/bookings', { body: { resource_id: 1 } }), (error) => error.code === 'SESSION_CHANGED');
  assert.equal(requests, 1);
  assert.equal(api.pending.size, 0);
});

test('GET 筛选编码与跨站地址限制', async () => {
  let path;
  const api = client(async (url) => { path = url; return reply({ items: [] }); });
  await api.get('/api/resources', { q: 'Room & Lab', offset: 0, empty: '', ignored: null });
  assert.equal(path, '/api/resources?q=Room+%26+Lab&offset=0');
  await assert.rejects(api.get('https://example.com/api/users'), /Invalid API address/);
});

test('时间显示固定 UTC，不随系统所在时区改变', () => {
  const seconds = Date.parse('2027-07-01T00:15:00Z') / 1000;
  assert.equal(formatDate(seconds), '1 Jul 2027');
  assert.equal(formatTime(seconds), '00:15');
  assert.equal(formatDateTime(seconds), '1 Jul 2027, 00:15 UTC');
  assert.equal(formatDateTime(null), '—');
  assert.equal(formatTime(Number.NaN), '—');
});
