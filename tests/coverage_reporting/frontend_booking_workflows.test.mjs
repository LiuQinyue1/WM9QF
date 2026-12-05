import assert from 'node:assert/strict';
import test from 'node:test';

import { openBooking } from '../../frontend/static/bookings.js';
import { ApiError } from '../../frontend/static/core.js';
import { administrator, fieldControl, findButton, flushEvents, mountCampus, student } from './frontend_dom_fixture.mjs';

const at = time => Date.parse(`2030-01-15T${time}:00Z`) / 1000;
const room = { resource_id: 3, resource_name: 'Quiet Study', type_code: 'STUDY_ROOM', can_book: true };
const booking = {
  booking_id: 21, user_id: student.user_id, resource_id: room.resource_id, resource_name: room.resource_name,
  type_code: room.type_code, start_at: at('10:00'), end_at: at('11:00'), booking_status: 'CONFIRMED',
  version: 6, booking_reason: 'Prepare presentation', actions: ['check-in'],
};
const page = (items = [], next_offset = null) => ({ items, next_offset });

test('Special booking validates evidence and reuses the uploaded file after a definitive booking conflict', async context => {
  context.mock.method(Date, 'now', () => at('09:10') * 1000);
  const { app, document, toasts } = mountCampus(context, { user: student });
  const reads = [];
  const writes = [];
  let refreshes = 0;
  app.refresh = async () => { refreshes++; };
  app.api.get = async (path, { offset }) => {
    assert.equal(path, '/api/courses');
    reads.push(offset);
    return offset === 0 ? page([{ course_id: 1, course_code: 'PHY1', course_name: 'Retired course', is_active: false }], 1) :
      page([{ course_id: 2, course_code: 'PHY2', course_name: 'Current course', is_active: true }]);
  };
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    if (path === '/api/evidence') return { evidence_id: 84 };
    if (writes.length === 2) throw new ApiError('The slot is taken.', { code: 'RESOURCE_CONFLICT', status: 409 });
    return { booking_status: 'PENDING' };
  };
  const saved = openBooking(app, room, { start_at: at('10:00'), end_at: at('11:00') });
  await flushEvents();
  const form = document.querySelector('dialog[open]').querySelector('form');
  const option = name => fieldControl(form, name);
  const error = form.querySelector('[role="alert"]');
  assert.deepEqual(reads, [0, 1]);
  assert.deepEqual(option('course_id').children.map(item => item.value), ['', '2']);
  option('course_id').value = '2';
  option('booking_reason').value = '  Review equipment  ';
  assert.equal(option('evidence_file').disabled, true);
  option('is_special').checked = true;
  await option('is_special').emit('change');
  assert.equal(option('evidence_file').disabled, false);

  await form.requestSubmit();
  assert.match(error.textContent, /Add supporting text/);
  option('evidence_url').value = 'ftp://example.test/evidence';
  await form.requestSubmit();
  assert.match(error.textContent, /must use HTTP or HTTPS/);
  assert.deepEqual(writes, []);

  const evidence = '%PDF-1.4\nBooking evidence';
  option('evidence_url').value = 'https://example.test/evidence';
  option('evidence_file').files = [new File([evidence], 'workshop.pdf', { type: 'application/pdf' })];
  await form.requestSubmit();
  assert.match(error.textContent, /slot is taken/);
  option('start').value = '11:00';
  option('end').value = '12:00';
  await form.requestSubmit();
  assert.equal(await saved, true);
  assert.deepEqual(writes.map(write => write.path), ['/api/evidence', '/api/bookings', '/api/bookings']);
  assert.deepEqual(writes[0].body, { filename: 'workshop.pdf', content_base64: Buffer.from(evidence).toString('base64') });
  assert.deepEqual(writes[2], {
    path: '/api/bookings', method: 'POST', body: { resource_id: 3, start_at: at('11:00'), end_at: at('12:00'),
      booking_reason: 'Review equipment', is_special: true, course_id: 2, evidence_url: 'https://example.test/evidence', evidence_id: 84 },
  });
  assert.equal(refreshes, 1);
  assert.deepEqual(toasts, [{ message: 'Request submitted for approval.', type: 'success' }]);
});

test('An uncertain booking result freezes the original inputs and retries the same payload after the slot starts', async context => {
  let now = at('09:10');
  context.mock.method(Date, 'now', () => now * 1000);
  const { app, document } = mountCampus(context, { user: student });
  app.api.get = async () => page();
  app.refresh = async () => {};
  const writes = [];
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    if (writes.length === 1) throw new ApiError('Result is uncertain.', { uncertain: true });
    return { booking_status: 'CONFIRMED' };
  };
  const save = openBooking(app, room, { start_at: at('10:00'), end_at: at('11:00') });
  await flushEvents();
  const form = document.querySelector('dialog[open]').querySelector('form');
  fieldControl(form, 'booking_reason').value = 'Prepare presentation';
  const notice = form.querySelector('[role="status"]');
  await form.requestSubmit();
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /previous result is unconfirmed/);
  assert.equal(fieldControl(form, 'booking_reason').disabled, true);
  assert.equal(findButton(form, 'Submit booking').disabled, false);

  now = at('10:01');
  await form.requestSubmit();
  assert.equal(await save, true);
  assert.equal(writes.length, 2);
  assert.deepEqual(writes[1], writes[0]);
});

test('A takeover fixes the released interval and sends the original reservation ID with required evidence', async context => {
  context.mock.method(Date, 'now', () => at('09:10') * 1000);
  const { app, document } = mountCampus(context, { user: student });
  app.api.get = async () => page();
  app.refresh = async () => {};
  const writes = [];
  app.api.write = async (path, options) => { writes.push({ path, ...options }); return { booking_status: 'PENDING' }; };
  const offer = { takeover_of: 53, start_at: at('10:00'), end_at: at('10:45'), requires_special: true };
  const saved = openBooking(app, room, { offer });
  await flushEvents();
  const dialog = document.querySelector('dialog[open]');
  const form = dialog.querySelector('form');
  assert.match(dialog.textContent, /Take over this slot/);
  for (const name of ['date', 'start', 'end', 'is_special']) assert.equal(fieldControl(form, name).disabled, true);
  assert.equal(fieldControl(form, 'is_special').checked, true);
  fieldControl(form, 'booking_reason').value = 'Shared assignment';
  fieldControl(form, 'evidence_text').value = 'Qualified for this session';
  await form.requestSubmit();
  assert.equal(await saved, true);
  assert.deepEqual(writes, [{ path: '/api/bookings', method: 'POST', body: {
    resource_id: 3, start_at: offer.start_at, end_at: offer.end_at, is_special: true, takeover_of: 53,
    booking_reason: 'Shared assignment', evidence_text: 'Qualified for this session',
  } }]);
});

test('A notification read failure allows retry with the same version and later pages remain available', async context => {
  const { app, root, toasts } = mountCampus(context, { user: student, hash: '#notifications' });
  app.buildShell();
  const reads = [];
  const writes = [];
  app.api.get = async (path, params) => {
    reads.push({ path, ...params });
    const first = { notification_id: 11, version: 3, kind: 'BOOKING_DECISION', message: 'Approved', created_at: at('09:00') };
    return params.offset ? page([{ ...first, notification_id: 12, message: 'Earlier decision', read_at: at('09:05') }]) :
      page([first], 1);
  };
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    if (writes.length === 1) throw new ApiError('Try later', { status: 503 });
  };
  await app.renderRoute();
  await flushEvents();
  const row = root.querySelector('.notification-card');
  const mark = findButton(row, 'Mark as read');
  await mark.emit('click');
  assert.match(row.textContent, /Unread/);
  assert.equal(mark.disabled, false);
  assert.deepEqual(toasts[0], { message: 'Try later', type: 'error' });
  await mark.emit('click');
  assert.equal(row.querySelector('.badge').textContent, 'Read');
  assert.equal(findButton(row, 'Mark as read'), undefined);
  assert.deepEqual(writes, Array.from({ length: 2 }, () => ({ path: '/api/notifications/11/read', body: { version: 3 } })));
  await findButton(root, 'Load more').emit('click');
  assert.deepEqual(reads.map(read => read.offset), [0, 1]);
  assert.equal(root.querySelectorAll('.notification-card').length, 2);
  assert.equal(findButton(root, 'Load more').hidden, true);
});

test('Switching to all-user history discards a late personal-history result and sends the selected status', async context => {
  const { app, root } = mountCampus(context, { user: administrator, hash: '#history' });
  const oldPage = Promise.withResolvers();
  const reads = [];
  app.api.get = async (path, params) => {
    assert.equal(path, '/api/bookings');
    reads.push(params);
    if (reads.length === 1) return oldPage.promise;
    return page([{ ...booking, user_id: 56, resource_name: 'Archived lab', booking_status: 'COMPLETED', actions: [] }]);
  };
  app.buildShell();
  await app.renderRoute();
  const scope = fieldControl(root, 'scope');
  const status = fieldControl(root, 'status');
  scope.value = 'all';
  status.value = 'COMPLETED';
  await scope.emit('change');
  await flushEvents();
  oldPage.resolve(page([{ ...booking, resource_name: 'Stale personal booking' }]));
  await flushEvents();
  assert.deepEqual(reads, [
    { history: 1, scope: 'mine', limit: 20, offset: 0 },
    { history: 1, scope: 'all', status: 'COMPLETED', limit: 20, offset: 0 },
  ]);
  assert.match(root.textContent, /Archived lab.*Account #56/);
  assert.doesNotMatch(root.textContent, /Stale personal booking/);
});

test('Check-in validates the card identifier and sends it with the displayed booking version', async context => {
  context.mock.method(Date, 'now', () => at('09:50') * 1000);
  const { app, root, document, toasts } = mountCampus(context, { user: student, hash: '#bookings' });
  let item = booking;
  const writes = [];
  app.api.get = async path => { assert.equal(path, '/api/bookings'); return page([item]); };
  app.api.write = async (path, options) => {
    writes.push({ path, ...options });
    item = { ...booking, booking_status: 'CHECKED_IN', checkin_at: at('09:50'), checkout_available_at: at('10:30'), actions: [] };
  };
  app.buildShell();
  await app.renderRoute();
  await flushEvents();
  const checkin = findButton(root, 'Check in').emit('click');
  await flushEvents();
  const form = document.querySelector('dialog[open]').querySelector('form');
  await form.requestSubmit();
  assert.match(form.querySelector('[role="alert"]').textContent, /Enter your ID card identifier/);
  assert.deepEqual(writes, []);
  fieldControl(form, 'card_id').value = '  Example-Card-12  ';
  await form.requestSubmit();
  await checkin;
  await flushEvents();
  assert.deepEqual(writes, [{ path: '/api/bookings/21/check-in', body: { version: 6, card_id: 'Example-Card-12' } }]);
  assert.match(root.textContent, /Check-out opens at/);
  assert.deepEqual(toasts, [{ message: 'You are checked in.', type: 'success' }]);
});
