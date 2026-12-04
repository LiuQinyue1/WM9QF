// node --test tests/frontend_core.test.mjs；无需安装 npm 依赖。
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

// Associate the module's V8 coverage with its original source file.
const moduleUrl = new URL('../frontend/static/core.js', import.meta.url);
const source = await readFile(moduleUrl, 'utf8');
const encoded = Buffer.from(source + '\n//# sourceURL=' + moduleUrl.href).toString('base64');
const { ApiClient, ApiError, formatDate, formatTime, formatDateTime } = await import(`data:text/javascript;base64,${encoded}`);
const reply = (data, status = 200, headers = {}) => new Response(JSON.stringify(status < 400 ? { data } : { error: data }), { status, headers });
const client = (fetchImpl, options = {}) => Object.assign(new ApiClient({ fetchImpl, sleep: async () => {}, ...options }), { csrf: 'initial-token' });

test('Network and 503 retries preserve the idempotency key, version and payload', async () => {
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

test('Manual retries preserve the key and changed payloads use a new one', async () => {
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

test('Concurrent duplicate submissions send one HTTP write', async () => {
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

test('CSRF rejection refreshes the token and preserves the idempotency key', async () => {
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

test('A version conflict requires user review before another submission', async () => {
  let requests = 0;
  const api = client(async () => { requests++; return reply({ code: 'STALE_VERSION', message: 'stale' }, 409); });
  await assert.rejects(api.write('/api/bookings/5', { method: 'PATCH', body: { version: 1 } }), (error) => error.code === 'STALE_VERSION' && !error.uncertain && error.message.includes('review'));
  assert.equal(requests, 1);
  assert.equal(api.pending.size, 0);
});

test('Login replaces the CSRF token and omits the idempotency key', async () => {
  let options;
  const api = client(async (_path, request) => { options = request; return reply({ csrf_token: 'rotated-token', user: { user_id: 1 } }); });
  await api.write('/api/auth/login', { body: { identifier: 'student-cs', password: 'example' } });
  assert.equal(options.headers['Idempotency-Key'], undefined);
  assert.equal(api.csrf, 'rotated-token');
});

test('Session expiry triggers the callback and invalid credentials leave it untouched', async () => {
  let unauthorized = 0;
  const api = client(async (path) => reply({ code: path.endsWith('login') ? 'INVALID_CREDENTIALS' : 'AUTH_REQUIRED', message: 'Sign in' }, 401));
  api.onUnauthorized = () => unauthorized++;
  await assert.rejects(api.write('/api/auth/login', { body: {} }));
  assert.equal(unauthorized, 0);
  await assert.rejects(api.get('/api/auth/me'));
  assert.equal(unauthorized, 1);
});

test('A delayed 401 from the old session preserves the new session', async () => {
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

test('Writes from an old account stop retrying after a session change', async () => {
  let requests = 0;
  const api = client(async () => { requests++; throw new TypeError('offline'); });
  api.sleep = async () => api.setSession('another-user-token');
  await assert.rejects(api.write('/api/bookings', { body: { resource_id: 1 } }), (error) => error.code === 'SESSION_CHANGED');
  assert.equal(requests, 1);
  assert.equal(api.pending.size, 0);
});

test('GET filters are encoded and cross-origin URLs are rejected', async () => {
  let path;
  const api = client(async (url) => { path = url; return reply({ items: [] }); });
  await api.get('/api/resources', { q: 'Room & Lab', offset: 0, empty: '', ignored: null });
  assert.equal(path, '/api/resources?q=Room+%26+Lab&offset=0');
  await assert.rejects(api.get('https://example.com/api/users'), /Invalid API address/);
});

test('Date and time formatting stays in UTC across system time zones', () => {
  const seconds = Date.parse('2027-07-01T00:15:00Z') / 1000;
  assert.equal(formatDate(seconds), '1 Jul 2027');
  assert.equal(formatTime(seconds), '00:15');
  assert.equal(formatDateTime(seconds), '1 Jul 2027, 00:15 UTC');
  assert.equal(formatDateTime(null), '—');
  assert.equal(formatTime(Number.NaN), '—');
});
