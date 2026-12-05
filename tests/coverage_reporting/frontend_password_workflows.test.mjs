import assert from 'node:assert/strict';
import test from 'node:test';

import { CampusApp } from '../../frontend/static/app.js';
import { ApiClient } from '../../frontend/static/core.js';

const passwordChange = {
  current_password: 'Temporary!Larch71',
  new_password: 'Wind!Willow87',
  confirm_password: 'Wind!Willow87',
};

function jsonResponse(data) {
  return new Response(JSON.stringify({ data }), { headers: { 'Content-Type': 'application/json' } });
}

test('Password change clears the old CSRF token and the next sign-in obtains a fresh one', async (context) => {
  const requests = [];
  const replies = new Map([
    ['/api/auth/change-password', { password_changed: true, reauthenticate: true }],
    ['/api/auth/csrf', { csrf_token: 'fresh-form-token' }],
    ['/api/auth/login', { user: { user_id: 12, must_change_password: false }, csrf_token: 'new-session-token' }],
  ]);
  const api = new ApiClient({
    fetchImpl: async (path, options) => {
      requests.push({ path, ...options });
      return jsonResponse(replies.get(path));
    },
  });
  api.setSession('old-session-token');
  let dialogClosed = false;
  const previousDocument = globalThis.document;
  context.after(() => {
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  });
  globalThis.document = { querySelectorAll: () => [{ close() { dialogClosed = true; } }] };
  const app = {
    api,
    user: { user_id: 12, must_change_password: true },
    resourceState: { selected: { resource_id: 1 } },
    showLogin(message) { this.signInMessage = message; },
  };

  const result = await api.write('/api/auth/change-password', { body: passwordChange, idempotent: false });
  assert.equal(result.reauthenticate, true);
  CampusApp.prototype.passwordChanged.call(app);
  assert.equal(api.csrf, '');
  assert.equal(app.user, null);
  assert.equal(app.resourceState.selected, null);
  assert.equal(dialogClosed, true);
  assert.match(app.signInMessage, /sign in again/i);

  const session = await api.write('/api/auth/login', {
    body: { identifier: 'u7012486', password: passwordChange.new_password },
    idempotent: false,
  });
  assert.equal(session.user.must_change_password, false);
  assert.equal(api.csrf, 'new-session-token');
  assert.deepEqual(requests.map(({ path, method }) => [path, method]), [
    ['/api/auth/change-password', 'POST'], ['/api/auth/csrf', 'GET'], ['/api/auth/login', 'POST'],
  ]);
  assert.equal(requests[0].headers['X-CSRF-Token'], 'old-session-token');
  assert.equal(requests[2].headers['X-CSRF-Token'], 'fresh-form-token');
});

test('A lost password-change response leaves the result uncertain without resubmitting the password', async () => {
  const requests = [];
  const api = new ApiClient({
    sleep: async () => {},
    fetchImpl: async (path, options) => {
      requests.push({ path, ...options });
      throw new TypeError('Connection closed');
    },
  });
  api.setSession('session-token');

  await assert.rejects(api.write('/api/auth/change-password', { body: passwordChange, idempotent: false }), {
    code: 'CONNECTION_ERROR', uncertain: true,
  });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, '/api/auth/change-password');
  assert.equal(requests[0].headers['Idempotency-Key'], undefined);
  assert.deepEqual(JSON.parse(requests[0].body), passwordChange);
  assert.equal(api.pending.size, 0);
});

test('A late catalogue response cannot replace the required password-change view after sign-in', async () => {
  let finishRequest;
  const lateCatalogue = new Promise(resolve => { finishRequest = resolve; });
  const calls = [];
  const app = Object.assign(Object.create(CampusApp.prototype), {
    user: { user_id: 12, must_change_password: false },
    generation: 1,
    api: { get(path) { calls.push(path); return lateCatalogue; } },
    buildShell() { calls.push('build shell'); },
    async renderRoute() { calls.push('render route'); },
  });

  const oldSession = app.enter();
  app.generation++;
  app.user = { user_id: 12, must_change_password: true };
  await app.enter();
  finishRequest({ programmes: [{ programme_id: 1 }], resource_types: ['STUDY_ROOM'] });
  await oldSession;

  assert.deepEqual(app.catalog, { departments: [], programmes: [], resource_types: [] });
  assert.deepEqual(calls, ['/api/catalog', 'build shell', 'render route']);
});
