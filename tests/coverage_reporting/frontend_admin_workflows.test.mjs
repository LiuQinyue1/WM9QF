import assert from 'node:assert/strict';
import test from 'node:test';

import { ApiError } from '../../frontend/static/core.js';
import { administrator, fieldControl, findButton, flushEvents, mountCampus } from './frontend_dom_fixture.mjs';

const start = Date.parse('2030-01-15T10:00:00Z') / 1000;
const request = {
  booking_id: 17, user_id: 12, resource_name: 'Optics Lab', start_at: start, end_at: start + 3600,
  booking_status: 'PENDING', version: 4, booking_reason: 'Instrument induction',
  evidence_text: 'Workshop schedule', evidence_url: 'https://example.test/evidence', evidence_id: 19,
};
const equipment = {
  resource_id: 7, resource_code: 'LAB-7', resource_name: 'Optics Lab', type_code: 'SPECIALIST_EQUIPMENT',
  department_id: 7, department_name: 'Physics', resource_status: 'ACTIVE', capacity: 2, location: 'Science Park', version: 3,
};
const page = (items = [], next_offset = null) => ({ items, next_offset });

function adminPage(context, hash) {
  const fixture = mountCampus(context, { user: administrator, hash });
  fixture.app.buildShell();
  return fixture;
}

test('Approving a special request validates the decision reason and reloads the queue on success', async context => {
  const { app, root, document, toasts } = adminPage(context, '#approvals');
  let queue = [request];
  const writes = [];
  app.api.get = async path => { assert.equal(path, '/api/approvals'); return page(queue); };
  app.api.write = async (path, options) => { writes.push({ path, ...options }); queue = []; };
  await app.renderRoute();
  await findButton(root, 'Review request').emit('click');
  const dialog = document.querySelector('dialog[open]');
  const form = dialog.querySelector('form');
  assert.match(dialog.textContent, /Review special request.*Workshop schedule/);
  assert.equal(dialog.querySelector('[href="https://example.test/evidence"]').getAttribute('rel'), 'noopener noreferrer');
  assert.equal(dialog.querySelector('[href="/api/evidence/19"]').textContent, 'Download evidence attachment');

  await form.requestSubmit();
  assert.deepEqual(writes, []);
  assert.match(form.querySelector('[role="alert"]').textContent, /complete all required fields/i);
  fieldControl(form, 'reason').value = '  Evidence verified  ';
  await form.requestSubmit();
  await flushEvents();
  assert.deepEqual(writes, [{
    path: '/api/bookings/17/decision', body: { version: 4, decision: 'APPROVE', reason: 'Evidence verified' },
  }]);
  assert.equal(document.querySelector('dialog[open]'), null);
  assert.match(root.textContent, /All caught up/);
  assert.deepEqual(toasts, [{ message: 'Decision recorded.', type: 'success' }]);
});

test('A stale cancellation decision keeps the dialog open and sends the current version after refresh', async context => {
  const { app, root, document } = adminPage(context, '#approvals');
  const cancellation = { ...request, booking_status: 'CANCEL_PENDING', evidence_url: null, evidence_id: null };
  let queue = [cancellation];
  const writes = [];
  app.api.get = async () => page(queue);
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    if (writes.length === 1) {
      queue = [{ ...cancellation, version: 5 }];
      throw new ApiError('This request was updated.', { code: 'STALE_VERSION', status: 409 });
    }
    queue = [];
  };
  await app.renderRoute();
  await findButton(root, 'Review request').emit('click');
  const oldDialog = document.querySelector('dialog[open]');
  const oldForm = oldDialog.querySelector('form');
  assert.match(oldDialog.textContent, /Review cancellation.*Rejecting restores the booking/);
  fieldControl(oldForm, 'decision').value = 'REJECT';
  fieldControl(oldForm, 'reason').value = 'Check the original booking';
  await oldForm.requestSubmit();
  assert.equal(oldDialog.open, true);
  assert.match(oldForm.querySelector('[role="alert"]').textContent, /Close this dialog and refresh/);
  assert.equal(findButton(oldForm, 'Submit decision').disabled, false);
  oldDialog.close();
  await flushEvents();

  await findButton(root, 'Refresh').emit('click');
  await findButton(root, 'Review request').emit('click');
  const freshForm = document.querySelector('dialog[open]').querySelector('form');
  fieldControl(freshForm, 'decision').value = 'REJECT';
  fieldControl(freshForm, 'reason').value = 'Updated request reviewed';
  await freshForm.requestSubmit();
  assert.deepEqual(writes.map(write => write.body), [
    { version: 4, decision: 'REJECT', reason: 'Check the original booking' },
    { version: 5, decision: 'REJECT', reason: 'Updated request reviewed' },
  ]);
});

test('The resource editor requires a specialist department and sends only changed fields on edit', async context => {
  const { app, root, document } = adminPage(context, '#manage-resources');
  const writes = [];
  let records = [];
  app.api.get = async path => { assert.equal(path, '/api/resources'); return page(records); };
  app.api.write = async (path, options) => { writes.push({ path, ...options }); records = [equipment]; };
  await app.renderRoute();
  await findButton(root, 'Create resource').emit('click');
  const create = document.querySelector('dialog[open]').querySelector('form');
  fieldControl(create, 'resource_code').value = 'LAB-7';
  fieldControl(create, 'resource_name').value = 'Optics Lab';
  fieldControl(create, 'capacity').value = '2';
  fieldControl(create, 'location').value = 'Science Park';
  const type = fieldControl(create, 'type_code');
  type.value = 'SPECIALIST_EQUIPMENT';
  await type.emit('change');
  const department = fieldControl(create, 'department_id');
  assert.equal(department.required, true);
  await create.requestSubmit();
  assert.deepEqual(writes, []);
  assert.match(create.querySelector('[role="alert"]').textContent, /Choose the department/);
  department.value = '7';
  await create.requestSubmit();
  await flushEvents();
  assert.deepEqual(writes[0], {
    path: '/api/resources', method: 'POST', body: { resource_code: 'LAB-7', resource_name: 'Optics Lab',
      type_code: 'SPECIALIST_EQUIPMENT', resource_status: 'ACTIVE', department_id: 7, capacity: 2, location: 'Science Park' },
  });

  await findButton(root, 'Edit').emit('click');
  const edit = document.querySelector('dialog[open]').querySelector('form');
  fieldControl(edit, 'resource_name').value = 'Advanced Optics Lab';
  await edit.requestSubmit();
  assert.deepEqual(writes[1], {
    path: '/api/resources/7', method: 'PATCH', body: { resource_name: 'Advanced Optics Lab', version: 3 },
  });
});

test('A resource deletion conflict leaves the record and shows the server reason in the dialog', async context => {
  const { app, root, document, toasts } = adminPage(context, '#manage-resources');
  const writes = [];
  app.api.get = async () => page([equipment]);
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    throw new ApiError('This resource has protected bookings.', { status: 409, code: 'RESOURCE_IN_USE' });
  };
  await app.renderRoute();
  await findButton(root, 'Delete').emit('click');
  const dialog = document.querySelector('dialog[open]');
  const form = dialog.querySelector('form');
  assert.match(dialog.textContent, /Delete “Optics Lab”/);
  await form.requestSubmit();
  assert.deepEqual(writes, [{ path: '/api/resources/7', method: 'DELETE', body: { version: 3 } }]);
  assert.match(form.querySelector('[role="alert"]').textContent, /protected bookings/);
  assert.equal(dialog.open, true);
  assert.deepEqual(toasts, []);
  assert.match(root.textContent, /Optics Lab/);
});

test('Report validation stops invalid requests and queries an inclusive UTC range with correctly sorted demand', async context => {
  const { app, root } = adminPage(context, '#analytics');
  const reads = [];
  app.api.get = async (path, params) => {
    reads.push({ path, ...params });
    return {
      summary: { total_users: 4, total_resources: 2, total_bookings: 3, completed: 2, cancelled: 0, no_shows: 1 },
      metrics: { booking_count: 'Unique reservations' },
      by_hour: [{ hour: 9, booking_count: 3 }], by_day: [{ date: '2030-01-15', booking_count: 3 }],
      by_resource: [{ ...equipment, booking_count: 3 }, { ...equipment, resource_id: 8, resource_name: 'Microscope', booking_count: 0 }],
    };
  };
  await app.renderRoute();
  const form = root.querySelector('.analytics-filter');
  const from = fieldControl(form, 'start_date');
  const through = fieldControl(form, 'end_date');
  from.value = '2030-01-16';
  through.value = '2030-01-15';
  await form.requestSubmit();
  await flushEvents();
  assert.equal(reads.length, 1);
  assert.match(root.textContent, /Choose a valid range/);

  from.value = '2030-01-15';
  await form.requestSubmit();
  await flushEvents();
  assert.deepEqual(reads[1], {
    path: '/api/analytics', start_at: Date.parse('2030-01-15T00:00:00Z') / 1000,
    end_at: Date.parse('2030-01-16T00:00:00Z') / 1000,
  });
  assert.match(root.textContent, /2030-01-15 to 2030-01-15, inclusive/);
  assert.equal(root.querySelector('[aria-label="09:00: 3 bookings"]').value, '3');
  const cells = root.querySelector('tbody').querySelectorAll('tr').map(row => row.children[0].textContent);
  assert.deepEqual(cells, ['Microscope', 'Optics Lab']);
});

test('The administrator can revoke a no-show with a reason and see the recorded correction', async context => {
  const { app, root, document } = adminPage(context, '#no-shows');
  let absence = { no_show_id: 32, booking_id: 17, user_id: 12, occurred_at: start, revoked_at: null };
  const writes = [];
  app.api.get = async path => { assert.equal(path, '/api/no-shows'); return page([absence]); };
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    absence = { ...absence, revoked_at: start + 3600, revocation_reason: options.body.reason };
  };
  await app.renderRoute();
  const revoke = findButton(root, 'Revoke').emit('click');
  await flushEvents();
  const form = document.querySelector('dialog[open]').querySelector('form');
  fieldControl(form, 'reason').value = 'Attendance confirmed';
  await form.requestSubmit();
  await revoke;
  await flushEvents();
  assert.deepEqual(writes, [{ path: '/api/no-shows/32/revoke', body: { reason: 'Attendance confirmed' } }]);
  assert.match(root.textContent, /Revoked.*Attendance confirmed/);
  assert.equal(findButton(root, 'Revoke'), undefined);
});
