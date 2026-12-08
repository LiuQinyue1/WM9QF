import assert from 'node:assert/strict';
import test from 'node:test';

import { ApiError, formatDate, formatTime } from '../../frontend/static/core.js';
import { administrator, catalog, fieldControl, findButton, flushEvents, mountCampus, student } from './frontend_dom_fixture.mjs';

const at = time => Date.parse(`2030-01-15T${time}:00Z`) / 1000;
const room = {
  resource_id: 3, resource_name: 'Quiet Study', type_code: 'STUDY_ROOM', can_book: true,
  resource_status: 'ACTIVE', capacity: 6, location: 'Main Library',
};
const equipment = {
  resource_id: 7, resource_name: 'Optics Lab', type_code: 'SPECIALIST_EQUIPMENT', can_book: false,
  resource_status: 'ACTIVE', capacity: 2, denial_reason: 'Physics students only.',
};
const page = (items = [], next_offset = null) => ({ items, next_offset });
const reply = (data, status = 200) => new Response(JSON.stringify(status === 200 ? { data } : { error: data }), { status });
const slotAt = (root, seconds) => root.querySelectorAll('.slot').find(node =>
  node.getAttribute('aria-label').includes(`${formatDate(seconds)}, ${formatTime(seconds)} UTC`));

test('The sign-in form exposes password visibility, recovers from invalid credentials, and enters the workspace', async context => {
  const { app, root, document } = mountCampus(context, { hash: '#bookings' });
  const requests = [];
  const firstLogin = Promise.withResolvers();
  let loginCount = 0;
  app.api.fetchImpl = async (url, options) => {
    const path = url.split('?')[0];
    requests.push({ path, ...options });
    switch (path) {
      case '/api/auth/me': return reply({ code: 'AUTH_REQUIRED', message: 'Sign in first.' }, 401);
      case '/api/auth/csrf': return reply({ csrf_token: 'sign-in-token' });
      case '/api/auth/login':
        if (++loginCount === 1) return firstLogin.promise;
        return reply({ user: student, csrf_token: 'session-token' });
      case '/api/catalog': return reply(catalog);
      case '/api/bookings': return reply(page());
      default: throw new Error(`Unexpected request: ${url}`);
    }
  };

  await app.start();
  assert.match(document.title, /^Sign in/);
  const form = root.querySelector('form');
  const password = fieldControl(form, 'password');
  const toggle = findButton(form, 'Show');
  const submit = findButton(form, 'Sign in');
  fieldControl(form, 'identifier').value = student.school_id;
  password.value = 'Example-Pass-1';
  await toggle.emit('click');
  assert.equal(password.type, 'text');
  assert.equal(toggle.getAttribute('aria-controls'), password.id);
  assert.equal(toggle.getAttribute('aria-pressed'), 'true');
  await toggle.emit('click');
  assert.equal(password.type, 'password');

  const failed = form.requestSubmit();
  assert.equal(submit.disabled, true);
  firstLogin.resolve(reply({ code: 'INVALID_CREDENTIALS', message: 'Check your credentials.' }, 401));
  await failed;
  assert.equal(form.querySelector('[role="alert"]').textContent, 'Check your credentials.');
  assert.equal(submit.disabled, false);
  assert.equal(root.querySelector('form'), form);

  await form.requestSubmit();
  assert.equal(password.value, '');
  assert.equal(app.user.user_id, student.user_id);
  assert.equal(app.api.csrf, 'session-token');
  assert.equal(document.activeElement.textContent, 'My bookings');
  assert.deepEqual(requests.map(request => request.path), [
    '/api/auth/me', '/api/auth/csrf', '/api/auth/login', '/api/auth/csrf', '/api/auth/login', '/api/catalog', '/api/bookings',
  ]);
  assert.equal(requests[4].headers['X-CSRF-Token'], 'sign-in-token');
  assert.deepEqual(JSON.parse(requests[4].body), { identifier: student.school_id, password: 'Example-Pass-1' });
});

test('A startup outage is retryable and the shell updates navigation and focus after recovery', async context => {
  const { app, root, document, skipLink, window, location } = mountCampus(context, { hash: '#notifications' });
  let starts = 0;
  app.api.get = async path => {
    if (path === '/api/auth/me' && ++starts === 1) throw new ApiError('Service is temporarily unavailable', { status: 503 });
    if (path === '/api/auth/me') return { user: administrator, csrf_token: 'session-token' };
    if (path === '/api/catalog') return catalog;
    if (path === '/api/notifications' || path === '/api/approvals') return page();
    assert.fail(`Unexpected GET ${path}`);
  };

  await app.start();
  assert.match(root.textContent, /Service is temporarily unavailable/);
  await findButton(root, 'Try again').emit('click');
  assert.equal(document.activeElement.textContent, 'Notifications');
  assert.equal(root.querySelector('[data-route="notifications"]').getAttribute('aria-current'), 'page');
  assert.ok(root.querySelector('[data-route="approvals"]'));

  const menu = root.querySelector('.menu-button');
  await menu.emit('click');
  assert.equal(menu.getAttribute('aria-expanded'), 'true');
  assert.equal(app.sidebar.classList.contains('mobile-open'), true);
  assert.equal((await skipLink.emit('click')).defaultPrevented, true);
  assert.equal(document.activeElement, app.content);
  assert.deepEqual(app.content.scrollOptions, { block: 'start' });

  location.hash = '#approvals';
  await window.emit('hashchange');
  assert.equal(menu.getAttribute('aria-expanded'), 'false');
  assert.equal(root.querySelector('[data-route="notifications"]').getAttribute('aria-current'), null);
  assert.equal(root.querySelector('[data-route="approvals"]').getAttribute('aria-current'), 'page');
  assert.equal(document.activeElement.textContent, 'Approval queue');
});

test('A student opening an admin-only URL sees the safe fallback without a protected API call', async context => {
  const { app, root, location, document } = mountCampus(context, { hash: '#users', user: student });
  app.api.get = async path => assert.fail(`Unexpected GET ${path}`);
  app.buildShell();
  await app.renderRoute();
  assert.equal(document.activeElement.textContent, 'This page is not available');
  assert.equal(root.querySelector('[data-route="users"]'), null);
  await findButton(root, 'Explore spaces').emit('click');
  assert.equal(location.hash, '#resources');
});

test('A required password change redirects a saved admin URL and limits the actual shell navigation', async context => {
  const user = { ...administrator, must_change_password: true };
  const { app, root, location, document } = mountCampus(context, { hash: '#audit', user });
  const reads = [];
  app.api.get = async path => {
    reads.push(path);
    assert.equal(path, '/api/auth/me');
    return { user };
  };
  await app.enter();
  assert.equal(location.hash, '#account');
  assert.equal(document.activeElement.textContent, 'Change password');
  assert.deepEqual(root.querySelectorAll('[data-route]').map(link => link.dataset.route), ['account']);
  assert.deepEqual(reads, ['/api/auth/me']);
});

test('Resource search appends later pages, retains the selected space, and clears the calendar for empty results', async context => {
  context.mock.method(Date, 'now', () => at('09:10') * 1000);
  const { app, root } = mountCampus(context, { user: student });
  app.buildShell();
  const reads = [];
  app.api.get = async (path, params) => {
    reads.push({ path, ...params });
    if (path === '/api/calendar') return { resource: room, events: [] };
    assert.equal(path, '/api/resources');
    if (params.q) return page();
    return params.offset ? page([{ ...room, resource_id: 9, resource_name: 'Group Room' }]) : page([equipment, room], 50);
  };
  await app.renderRoute();
  assert.equal(root.querySelector('[data-resource-id="3"]').getAttribute('aria-pressed'), 'true');
  assert.equal(root.querySelector('[data-resource-id="7"]').getAttribute('aria-pressed'), 'false');
  await findButton(root, 'Load more spaces').emit('click');
  assert.equal(root.querySelectorAll('.resource-card').length, 3);
  assert.equal(app.resourceState.selected.resource_id, 3);
  assert.equal(reads.filter(read => read.path === '/api/resources').at(-1).offset, 50);

  const filters = root.querySelector('.resource-filters');
  fieldControl(filters, 'q').value = '  missing room  ';
  fieldControl(filters, 'department').value = '7';
  fieldControl(filters, 'type').value = 'STUDY_ROOM';
  await fieldControl(filters, 'type').emit('change');
  await flushEvents();
  assert.deepEqual(reads.at(-1), {
    path: '/api/resources', q: 'missing room', type_code: 'STUDY_ROOM', department_id: '7', limit: 50, offset: 0,
  });
  assert.equal(root.querySelectorAll('.resource-card').length, 0);
  assert.match(root.textContent, /No matching spaces.*Choose a campus space/);
});

test('Calendar slots limit a new booking to the next reservation and expose only permitted event details', async context => {
  let now = at('09:10');
  context.mock.method(Date, 'now', () => now * 1000);
  const { app, root, document, intervals } = mountCampus(context, { user: student });
  const released = { takeover_of: 54, start_at: at('12:00'), end_at: at('12:45'), requires_special: true };
  const events = [
    { start_at: at('10:00'), end_at: at('10:30'), colour: 'reserved', status: 'CONFIRMED' },
    { start_at: at('11:00'), end_at: at('11:30'), colour: 'reserved', status: 'CONFIRMED', owned: true,
      booking: { resource_name: room.resource_name, booking_reason: 'My laboratory notes' } },
  ];
  app.api.get = async path => path === '/api/resources' ? page([room]) :
    { resource: room, events, occupied_now: true, takeover_offers: [released] };
  const opens = [];
  app.beginBooking = (resource, options) => opens.push({ resource, options });
  app.buildShell();
  await app.renderRoute();
  assert.equal(root.querySelectorAll('.slot').length, 336);
  assert.equal(root.querySelectorAll('[aria-current="date"]').length, 1);
  assert.match(root.textContent, /current occupant must check out/);
  assert.equal(intervals.size, 1);
  await slotAt(root, at('09:30')).emit('click');
  assert.deepEqual(opens[0], { resource: room, options: { start_at: at('09:30'), end_at: at('10:00') } });

  await slotAt(root, at('10:00')).emit('click');
  const privateDialog = document.querySelector('dialog[open]');
  assert.match(privateDialog.textContent, /Reserved space/);
  assert.doesNotMatch(privateDialog.textContent, /My laboratory notes/);
  privateDialog.close();
  await flushEvents();
  await slotAt(root, at('11:00')).emit('click');
  const ownDialog = document.querySelector('dialog[open]');
  assert.match(ownDialog.textContent, /My laboratory notes/);
  assert.ok(findButton(ownDialog, 'View my bookings'));
  ownDialog.close();
  await flushEvents();

  const offerButton = root.querySelector('.takeover-panel').querySelector('button');
  assert.match(offerButton.textContent, /Special request/);
  await offerButton.emit('click');
  assert.deepEqual(opens[1], { resource: room, options: { offer: released } });
  const oldSlot = slotAt(root, at('09:45'));
  now = at('09:45');
  await oldSlot.emit('click');
  assert.equal(oldSlot.disabled, true);
  assert.equal(opens.length, 2);
});

test('A late calendar response cannot replace the newly selected space and week controls retain focus', async context => {
  context.mock.method(Date, 'now', () => at('09:10') * 1000);
  const { app, root, document, intervals } = mountCampus(context, { user: student });
  const first = Promise.withResolvers();
  const calendarReads = [];
  app.api.get = async (path, params) => {
    if (path === '/api/resources') return page([room, equipment]);
    assert.equal(path, '/api/calendar');
    calendarReads.push(params);
    if (params.resource_id === room.resource_id) return first.promise;
    return { resource: equipment, events: [] };
  };
  app.buildShell();
  const initial = app.renderRoute();
  await flushEvents();
  const equipmentButton = root.querySelector('[data-resource-id="7"]');
  equipmentButton.focus();
  await equipmentButton.emit('click');
  await flushEvents();
  const selected = root.querySelector('[data-resource-id="7"]');
  assert.equal(document.activeElement, selected);
  assert.match(root.querySelector('.calendar-title').textContent, /Optics Lab/);
  assert.equal(findButton(root, '+ New booking').disabled, true);
  first.resolve({ resource: room, events: [] });
  await initial;
  assert.equal(app.resourceState.selected.resource_id, equipment.resource_id);

  const initialWeek = calendarReads[0].start_at;
  const next = root.querySelector('[aria-label="Next week"]');
  next.focus();
  await next.emit('click');
  await flushEvents();
  assert.equal(calendarReads.at(-1).start_at, initialWeek + 7 * 86400);
  assert.equal(document.activeElement.getAttribute('aria-label'), 'Next week');
  await root.querySelector('[data-calendar-control="today"]').emit('click');
  await flushEvents();
  assert.equal(calendarReads.at(-1).start_at, initialWeek);
  assert.equal(intervals.size, 1);
});
